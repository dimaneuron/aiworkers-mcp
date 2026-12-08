"""Фильтр вывода: маскирует секреты в ответах инструментов.

Маскируются токены MCP (awp_/awm_/aws_/awc_ + 20 и более символов) и ключи LLM (sk-...).
Остаётся префикс (первые 8 символов) и пометка masked, чтобы человек мог сверить токен.
"""

from __future__ import annotations

import functools
import inspect
import json
import os
import re
import typing
from typing import Any

_SECRET_RE = re.compile(r"\b(aw[pmsc]_[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9_-]{20,})")


def _mask_match(m: "re.Match[str]") -> str:
    return m.group(1)[:8] + "…[masked]"


def mask_secrets(text: str) -> str:
    """Заменить секреты в строке на префикс + [masked]."""
    if not isinstance(text, str) or not text:
        return text
    return _SECRET_RE.sub(_mask_match, text)


def dump(data: Any) -> str:
    """json.dumps в стиле модулей, с маскированием секретов."""
    return mask_secrets(json.dumps(data, ensure_ascii=False, indent=2))


# --- обёртка групповых инструментов: _context, маскирование, AIWORKERS_STRICT_WRITES ---

# channels_create / channels_rotate_key по замыслу показывают ключ канала один раз.
NO_MASK_TOOLS = frozenset({"channels_create", "channels_rotate_key"})

DESTRUCTIVE_TOOLS = frozenset({
    "survey_agent_delete",
    "survey_agent_archive",
    "telegram_restart",
    "telegram_profile_set",
    "workers_chat_send",
    "channels_revoke",
})


def is_destructive(name: str) -> bool:
    return (
        name in DESTRUCTIVE_TOOLS
        or name.endswith("_confirm")
        or name.startswith("workers_broadcast_")
    )


def strict_writes() -> bool:
    return (os.getenv("AIWORKERS_STRICT_WRITES") or "").strip().lower() in ("1", "true", "yes", "on")


def _context(module: str, group_id: str) -> dict:
    from aiworkers_mcp import groups, http

    gid = (group_id or "").strip() or http.resolve_group_id("", module=module)
    tok = http.resolve_token(module, group_id=gid) if gid else http.resolve_token(module)
    return {
        "group_id": gid or None,
        "group_title": groups.cached_title(gid) or None,
        "token_prefix": http.token_prefix(tok) or None,
    }


def _add_context(out: str, module: str, group_id: str) -> str:
    try:
        data = json.loads(out)
    except (TypeError, ValueError):
        return out
    if not isinstance(data, dict):
        return out
    data["_context"] = _context(module, group_id)
    return json.dumps(data, ensure_ascii=False, indent=2)


def wrap_tool(fn, module: str):
    """Обернуть инструмент: _context (если есть group_id), маскирование секретов, strict-режим."""
    sig = inspect.signature(fn)
    has_group = "group_id" in sig.parameters
    name = fn.__name__
    mask = name not in NO_MASK_TOOLS

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        explicit = ""
        if has_group:
            try:
                explicit = str(sig.bind_partial(*args, **kwargs).arguments.get("group_id") or "").strip()
            except TypeError:
                explicit = ""
            if not explicit and strict_writes() and is_destructive(name):
                return json.dumps({
                    "success": False,
                    "strict_writes": True,
                    "message": (
                        f"AIWORKERS_STRICT_WRITES=1: {name} меняет данные необратимо, "
                        "передай group_id явно (активная группа и умолчания не считаются)."
                    ),
                }, ensure_ascii=False, indent=2)
        try:
            out = fn(*args, **kwargs)
        except Exception as exc:
            text = str(exc)
            if mask and mask_secrets(text) != text:
                raise RuntimeError(mask_secrets(text)) from None
            raise
        if not isinstance(out, str):
            return out
        if has_group:
            out = _add_context(out, module, explicit)
        return mask_secrets(out) if mask else out

    # Модули используют `from __future__ import annotations`: строковые аннотации надо
    # вычислить здесь, иначе FastMCP не разрешит их в глобалах output.py.
    try:
        hints = typing.get_type_hints(fn)
    except Exception:
        hints = {}
    if hints:
        wrapper.__annotations__ = dict(hints)
        wrapper.__signature__ = sig.replace(
            parameters=[p.replace(annotation=hints.get(p.name, p.annotation)) for p in sig.parameters.values()],
            return_annotation=hints.get("return", sig.return_annotation),
        )
    return wrapper


class GuardedMcp:
    """Прокси FastMCP: tool() оборачивает функции через wrap_tool, остальное как есть."""

    def __init__(self, mcp, module: str):
        self._mcp = mcp
        self._module = module

    def tool(self, *args, **kwargs):
        register = self._mcp.tool(*args, **kwargs)

        def deco(fn):
            wrapped = wrap_tool(fn, self._module)
            register(wrapped)
            return wrapped

        return deco

    def __getattr__(self, item):
        return getattr(self._mcp, item)

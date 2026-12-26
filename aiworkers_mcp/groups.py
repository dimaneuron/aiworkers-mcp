"""Несколько групп: активная группа сессии, список групп (кэш whoami), список токенов.

Приоритет группы: аргумент group_id > активная группа сессии (_SESSION, только в памяти
процесса) > AIWORKERS_GROUP_ID > credentials (default_group, keys.<module>.group_id).
Секреты здесь не хранятся и не печатаются: только префиксы.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Optional

from aiworkers_mcp import http as _http

CACHE_TTL = 600.0  # 10 минут

# Активная группа живёт только в памяти этого процесса.
_SESSION: dict[str, str] = {"group_id": ""}
_CACHE: dict[str, Any] = {"ts": 0.0, "groups": []}

_NUM_RE = re.compile(r"^-?\d+$")
MODULES = ("surveys", "tasks", "workers", "telegram", "crm")


def reset_state() -> None:
    _SESSION["group_id"] = ""
    _CACHE["ts"] = 0.0
    _CACHE["groups"] = []


def active_group() -> str:
    return _SESSION.get("group_id", "")


def set_active_group(group_id: str) -> None:
    _SESSION["group_id"] = str(group_id or "").strip()


def _dump(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def _row_id(row: dict) -> str:
    for k in ("group_id", "id", "chat_id", "tg_id"):
        v = row.get(k)
        if v not in (None, ""):
            return str(v).strip()
    return ""


def _row_title(row: dict) -> str:
    for k in ("title", "name", "group_title", "chat_title"):
        v = row.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def _extract_groups(data: Any) -> list[dict]:
    """Достать группы из ответа whoami; только id/title, без остальных полей (секретов)."""
    raw: Any = None
    if isinstance(data, dict):
        for k in ("groups", "workers", "chats"):
            if isinstance(data.get(k), (list, dict)):
                raw = data[k]
                break
        if raw is None and _row_id(data):
            raw = [data]
    elif isinstance(data, list):
        raw = data
    if isinstance(raw, dict):
        raw = [
            (v if isinstance(v, dict) else {"title": str(v)}) | ({"id": k} if not (isinstance(v, dict) and _row_id(v)) else {})
            for k, v in raw.items()
        ]
    out: list[dict] = []
    seen: set[str] = set()
    for row in raw or []:
        if isinstance(row, (int, str)) and str(row).strip():
            row = {"id": row}
        if not isinstance(row, dict):
            continue
        gid = _row_id(row)
        if not gid or gid in seen:
            continue
        seen.add(gid)
        out.append({"group_id": gid, "title": _row_title(row)})
    return out


def known_groups(refresh: bool = False) -> tuple[list[dict], bool]:
    """(группы, из_кэша). Кэш whoami на 10 минут; сетевые ошибки -> RuntimeError наверх."""
    fresh = _CACHE["groups"] and (time.time() - _CACHE["ts"]) < CACHE_TTL
    if fresh and not refresh:
        return list(_CACHE["groups"]), True
    data = _http.request_ai("GET", "/api/mcp/whoami")
    _CACHE["groups"] = _extract_groups(data)
    _CACHE["ts"] = time.time()
    return list(_CACHE["groups"]), False


def remember_whoami(data: Any) -> None:
    """Положить группы из уже полученного whoami в кэш (без секретов)."""
    found = _extract_groups(data)
    if found:
        _CACHE["groups"] = found
        _CACHE["ts"] = time.time()


def cached_title(group_id: str) -> str:
    """Название группы из кэша без сетевых запросов ('' если неизвестно)."""
    gid = str(group_id or "").strip()
    for row in _CACHE["groups"]:
        if row.get("group_id") == gid:
            return row.get("title") or ""
    return ""


def _match(groups: list[dict], query: str) -> list[dict]:
    q = (query or "").strip().lower()
    if not q:
        return list(groups)
    return [g for g in groups if q in (g.get("title") or "").lower() or q == g.get("group_id")]


def effective_snapshot() -> dict:
    """Какая группа и какой токен (только префикс) будут использованы по модулям."""
    per_module = {}
    for mod in MODULES:
        gid = _http.resolve_group_id("", module=mod)
        tok = _http.resolve_token(mod, group_id=gid)
        per_module[mod] = {
            "group_id": gid or None,
            "token_prefix": _http.token_prefix(tok) or None,
        }
    return {"active_group": active_group() or None, "per_module": per_module}


def tokens_overview(module: str = "", group_id: str = "") -> list[dict]:
    """Токены без секретов: префикс и метаданные."""
    from aiworkers_mcp.module_names import canonicalize_module

    want_mod = canonicalize_module(module) if (module or "").strip() else ""
    want_gid = (group_id or "").strip()
    cred = _http.load_credentials()
    rows: list[dict] = []
    seen: set[tuple] = set()

    def add(kind: str, mod: Optional[str], gid: Optional[str], token: str, source: str, created: Any) -> None:
        if want_mod and mod != want_mod:
            return
        if want_gid and (gid or "") != want_gid:
            return
        token_prefix = _http.token_prefix(token)
        key = (kind, mod, gid or None, token_prefix)
        if key in seen or not token_prefix:
            return
        seen.add(key)
        rows.append({
            "kind": kind,
            "module": mod,
            "group_id": gid or None,
            "group_title": cached_title(gid or "") or None,
            "prefix": token_prefix,
            "source": source,
            "created_at": created,
        })

    for r in _http.tokens_list(cred):
        add("child", str(r.get("module") or "") or None, str(r.get("group_id") or "") or None,
            str(r.get("token") or ""), str(r.get("source") or "tokens"), r.get("created_at"))
    keys = cred.get("keys") if isinstance(cred.get("keys"), dict) else {}
    for name, row in keys.items():
        add("child", canonicalize_module(str(name)), _http._group_from_row(row) or None,
            _http._token_from_row(row), "keys", None)
    parent = str(cred.get("parent") or "").strip()
    if parent and not want_mod and not want_gid:
        add("parent", None, None, parent, "credentials", None)
    return rows


def register(mcp) -> None:
    @mcp.tool()
    def aiworkers_use_group(group: str, persist: bool = False) -> str:
        """Choose the active group for this MCP session: later tools without group_id use it (an explicit group_id argument still wins). `group` is a numeric Telegram group ID or a fragment of the group title (from the whoami cache). If the fragment matches several groups it returns {ambiguous:true, candidates:[...]} and changes NOTHING. persist=true also saves it as the default in credentials.json (survives restart); default is memory only."""
        raw = (group or "").strip()
        if not raw:
            return _dump({"success": False, "message": "group required: numeric ID or title fragment"})
        if _NUM_RE.match(raw):
            gid = raw
            title = cached_title(gid)
            if not title and not _CACHE["groups"]:
                try:
                    known_groups()
                    title = cached_title(gid)
                except RuntimeError:
                    pass
        else:
            try:
                groups, _ = known_groups()
            except RuntimeError as e:
                return _dump({"success": False, "message": f"cannot load groups: {str(e)[:300]}"})
            found = _match(groups, raw)
            if not found:
                return _dump({"success": False, "message": f"no group matches {raw!r}; try aiworkers_groups_list(refresh=true)"})
            if len(found) > 1:
                return _dump({"success": False, "ambiguous": True, "candidates": found[:20],
                              "message": "several groups match; call again with the numeric group_id"})
            gid, title = found[0]["group_id"], found[0].get("title", "")
        set_active_group(gid)
        persisted = False
        if persist:
            _http.update_credentials(lambda cred: cred.__setitem__("default_group", gid))
            persisted = True
        return _dump({"success": True, "active_group": gid, "group_title": title or None, "persisted": persisted})

    @mcp.tool()
    def aiworkers_groups_list(query: str = "", refresh: bool = False, limit: int = 50, offset: int = 0) -> str:
        """Groups visible to this key (id + title), filtered by `query` (title fragment or ID). Uses a 10-minute whoami cache; refresh=true reloads. Paged by limit/offset. No secrets."""
        groups, cached = known_groups(refresh=bool(refresh))
        found = _match(groups, query)
        limit = max(1, min(int(limit or 50), 200))
        offset = max(0, int(offset or 0))
        return _dump({
            "success": True,
            "total": len(found),
            "offset": offset,
            "limit": limit,
            "cached": cached,
            "active_group": active_group() or None,
            "groups": found[offset:offset + limit],
        })

    @mcp.tool()
    def aiworkers_token_list(module: str = "", group_id: str = "") -> str:
        """Tokens stored locally: prefix + module + group + source/created_at only (never the secret). Filter by module and/or group_id."""
        rows = tokens_overview(module, group_id)
        return _dump({"success": True, "count": len(rows), "tokens": rows})

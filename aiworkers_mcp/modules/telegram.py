"""Telegram bot status and commands. No message sending."""

from __future__ import annotations

import base64
import json
import os
from aiworkers_mcp.http import request_ai as _request_ai, require_group_id as _require_group_id


def request_ai(method, path, **kwargs):
    kwargs.setdefault("module", "telegram")
    return _request_ai(method, path, **kwargs)


def require_group_id(group_id: str = ""):
    return _require_group_id(group_id, module="telegram")


def _dump(data) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


_MAX_PHOTO = 5 * 1024 * 1024


def _read_photo(path: str) -> str:
    p = os.path.expanduser(path.strip())
    if not os.path.isfile(p):
        raise ValueError(f"photo_path: file not found: {path}")
    size = os.path.getsize(p)
    if size > _MAX_PHOTO:
        raise ValueError(f"photo_path: file is {size} bytes, limit is 5 MB")
    with open(p, "rb") as fh:
        raw = fh.read()
    if not (raw.startswith(b"\xff\xd8\xff") or raw.startswith(b"\x89PNG\r\n\x1a\n")):
        raise ValueError("photo_path: only JPEG or PNG is supported")
    return base64.b64encode(raw).decode("ascii")


def register(mcp) -> None:
    @mcp.tool()
    def telegram_status(group_id: str = "") -> str:
        """Bot connection status (username/id, no token). Does not send messages."""
        gid = require_group_id(group_id)
        return _dump(request_ai("GET", f"/api/mcp/telegram/{gid}/status"))

    @mcp.tool()
    def telegram_commands_get(group_id: str = "") -> str:
        """Read bot command menu (segments + translations). Does not send messages."""
        gid = require_group_id(group_id)
        return _dump(request_ai("GET", f"/api/mcp/telegram/{gid}/commands"))

    @mcp.tool()
    def telegram_commands_save(commands_json: str, group_id: str = "") -> str:
        """Save bot commands. JSON: builtin/custom/segments/translations. Syncs Bot API menu, no chats."""
        try:
            payload = json.loads(commands_json or "{}")
        except json.JSONDecodeError as e:
            raise ValueError(f"invalid commands_json: {e}") from e
        if not isinstance(payload, dict):
            raise ValueError("commands_json must be an object")
        gid = require_group_id(group_id)
        return _dump(request_ai("POST", f"/api/mcp/telegram/{gid}/commands", json=payload))

    @mcp.tool()
    def telegram_restart(group_id: str = "") -> str:
        """Restart this group's Telegram worker process (pm2 aibot-<username>). Same as /telegram_bot «Перезапустить скрипт». Rate-limited (60s per bot); on 429 wait retry_after, do not loop. Use when the user asks to restart the bot — not workers_update. Does not send messages."""
        gid = require_group_id(group_id)
        try:
            return _dump(request_ai("POST", f"/api/mcp/telegram/{gid}/restart"))
        except RuntimeError as exc:
            try:
                payload = json.loads(str(exc))
            except json.JSONDecodeError:
                raise
            if not isinstance(payload, dict):
                raise
            wait = payload.get("retry_after")
            if payload.get("status_code") == 429 or wait:
                return _dump({
                    "success": False,
                    "rate_limited": True,
                    "retry_after": wait,
                    "message": payload.get("message") or f"wait {wait}s before restarting again",
                })
            raise

    @mcp.tool()
    def telegram_profile_get(language_code: str = "", group_id: str = "") -> str:
        """Read the bot's Telegram profile: name, description, short_description (for language_code, empty = default). Профиль бота нейросотрудника. Does not send messages."""
        gid = require_group_id(group_id)
        params = {"language_code": language_code} if language_code else None
        return _dump(request_ai("GET", f"/api/mcp/telegram/{gid}/profile", params=params))

    @mcp.tool()
    def telegram_profile_set(
        language_code: str = "",
        name: str = "",
        description: str = "",
        short_description: str = "",
        photo_url: str = "",
        photo_path: str = "",
        remove_photo: bool = False,
        confirm: bool = False,
        group_id: str = "",
    ) -> str:
        """Change the bot's Telegram profile: name, description, short_description, photo (photo_url or local photo_path JPEG/PNG up to 5 MB, or remove_photo). Только переданные поля меняются; пустое значение (стирание) сервер принимает лишь при confirm=true. language_code: empty = default language. Returns applied{field: ok|error}. Does not send messages."""
        body: dict = {}
        if language_code:
            body["language_code"] = language_code
        for key, val in (("name", name), ("description", description), ("short_description", short_description)):
            if val:
                body[key] = val
        if photo_url:
            body["photo_url"] = photo_url
        if photo_path:
            body["photo_base64"] = _read_photo(photo_path)
        if remove_photo:
            body["remove_photo"] = True
        if confirm:
            body["confirm"] = True
        if not any(k in body for k in ("name", "description", "short_description", "photo_url", "photo_base64", "remove_photo")):
            raise ValueError("nothing to change: pass name, description, short_description, photo_url, photo_path or remove_photo")
        gid = require_group_id(group_id)
        return _dump(request_ai("POST", f"/api/mcp/telegram/{gid}/profile", json=body))

"""Shared HTTP client for AIWorkers private REST APIs."""

from __future__ import annotations

import contextlib
import json
import os
import re
import threading
from pathlib import Path
from typing import Any, Optional

import httpx

from aiworkers_mcp.module_names import (
    credential_module_names,
    expand_enabled_modules,
)

API_BASE = (
    os.getenv("AIWORKERS_API_BASE")
    or os.getenv("SURVEY_API_BASE")
    or "https://ai.knopka.click"
).rstrip("/")

BOOKING_BASE = (
    os.getenv("AIWORKERS_BOOKING_BASE")
    or os.getenv("TASKS_API_BASE")
    or os.getenv("BOOKING_API_BASE")
    or "https://book.knopka.click/booking"
).rstrip("/")

KNOPKA_AI_BASE = (
    os.getenv("AIWORKERS_KNOPKA_AI_BASE") or "https://api.knopka.click"
).rstrip("/")

INTERNAL_SECRET = (
    os.getenv("BOOKING_INTERNAL_SECRET") or os.getenv("AIWORKERS_CRM_SECRET") or ""
).strip()

DEFAULT_GROUP_ID = (
    os.getenv("AIWORKERS_GROUP_ID") or os.getenv("TASKS_GROUP_ID") or ""
).strip()

LOGIN_TELEGRAM_URL = (
    os.getenv("AIWORKERS_LOGIN_URL") or "https://t.me/aiworkersbot?start=mcp"
).strip()

LOGIN_VERIFY_URL_TEMPLATE = os.getenv("AIWORKERS_LOGIN_VERIFY_URL") or "https://t.me/aiworkersbot?start=mcplogin_{user_code}"


def login_verify_url(user_code: str) -> str:
    return LOGIN_VERIFY_URL_TEMPLATE.replace("{user_code}", user_code)


_MODULE_ENV = {
    "surveys": "AIWORKERS_KEY_SURVEYS",
    "tasks": "AIWORKERS_KEY_TASKS",
    "workers": "AIWORKERS_KEY_WORKERS",
    "readyreply": "AIWORKERS_KEY_READYREPLY",
    "monitors": "AIWORKERS_KEY_MONITORS",
    "telegram": "AIWORKERS_KEY_TELEGRAM",
    "crm": "AIWORKERS_KEY_CRM",
    "booking": "AIWORKERS_KEY_BOOKING",
    "book": "AIWORKERS_KEY_BOOK",
    "calendar": "AIWORKERS_KEY_CALENDAR",
    "vibetag": "AIWORKERS_KEY_VIBETAG",
}

DEFAULT_MODULES = "surveys,tasks,workers,telegram,crm,ads,vibetag"


def credentials_path() -> Path:
    raw = (os.getenv("AIWORKERS_CREDENTIALS") or "").strip()
    if raw:
        return Path(raw).expanduser()
    return Path.home() / ".config" / "aiworkers" / "credentials.json"


def load_credentials() -> dict:
    path = credentials_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


try:  # POSIX; on Windows the lock degrades to an in-process one
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]

_CRED_THREAD_LOCK = threading.RLock()


@contextlib.contextmanager
def _credentials_lock(path: Path):
    """Exclusive lock on <credentials>.lock (flock); soft fallback without fcntl."""
    with _CRED_THREAD_LOCK:
        if fcntl is None:
            yield
            return
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock_path = path.with_name(path.name + ".lock")
        fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
            except OSError:
                pass  # network FS etc.: keep going without the file lock
            yield
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
            os.close(fd)


def _read_for_update(path: Path) -> dict:
    """Read current credentials inside the lock. A corrupt file is kept as .corrupt, not lost."""
    if not path.is_file():
        return {}
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        try:
            path.with_name(path.name + ".corrupt").write_text(raw, encoding="utf-8")
            os.chmod(path.with_name(path.name + ".corrupt"), 0o600)
        except OSError:
            pass
        return {}
    return data if isinstance(data, dict) else {}


def _write_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    os.chmod(path, 0o600)


def update_credentials(mutate) -> Path:
    """Read-modify-write under a file lock: mutate(cred: dict) edits it in place."""
    path = credentials_path()
    with _credentials_lock(path):
        cred = _read_for_update(path)
        mutate(cred)
        _write_atomic(path, cred)
    return path


def token_prefix(token: str) -> str:
    return (token or "").strip()[:12]


def tokens_list(cred: Optional[dict] = None) -> list[dict]:
    """Rows of credentials.tokens[] (dicts only)."""
    cred = load_credentials() if cred is None else cred
    rows = cred.get("tokens")
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _merge_tokens(current: list, incoming: list) -> list:
    out = [r for r in current if isinstance(r, dict)]
    for row in incoming:
        if not isinstance(row, dict):
            continue
        pair = (row.get("module"), row.get("group_id"))
        out = [r for r in out if (r.get("module"), r.get("group_id")) != pair]
        out.append(row)
    return out


def save_credentials(data: dict) -> Path:
    """Merge `data` into the file under a lock (top-level keys win; keys/tokens are merged).

    Entries are never dropped by this call; to delete something use update_credentials.
    """
    def _merge(cred: dict) -> None:
        for key, value in data.items():
            if key == "keys" and isinstance(value, dict) and isinstance(cred.get("keys"), dict):
                cred["keys"].update(value)
            elif key == "tokens" and isinstance(value, list):
                cred["tokens"] = _merge_tokens(cred.get("tokens") or [], value)
            else:
                cred[key] = value

    return update_credentials(_merge)


def _token_from_row(row: Any) -> str:
    if isinstance(row, str):
        return row.strip()
    if isinstance(row, dict):
        return str(row.get("token") or row.get("key") or "").strip()
    return ""


def _group_from_row(row: Any) -> str:
    if isinstance(row, dict):
        return str(row.get("group_id") or "").strip()
    return ""


def _generic_or_parent_token() -> str:
    env_key = (
        os.getenv("AIWORKERS_API_KEY")
        or os.getenv("SURVEY_MCP_API_KEY")
        or os.getenv("TASKS_MCP_API_KEY")
        or os.getenv("AIWORKERS_SURVEY_API_KEY")
        or ""
    ).strip()
    if env_key:
        return env_key
    cred = load_credentials()
    parent = str(cred.get("parent") or "").strip()
    if parent:
        return parent
    return ""


def _groups_match(bound: str, wanted: str) -> bool:
    if not wanted:
        return True
    if not bound:
        return False
    return bound.strip() == wanted.strip()


def canonical_row_module(row: dict) -> str:
    return str(row.get("module") or "").strip().lower()


def _iter_module_candidates(module: Optional[str]):
    cred = load_credentials()
    keys = cred.get("keys") if isinstance(cred.get("keys"), dict) else {}
    legacy = {n: _token_from_row(keys.get(n)) for n in credential_module_names(module or "")}
    for name in credential_module_names(module or ""):
        rows = [r for r in tokens_list(cred) if canonical_row_module(r) == name]
        # newest last-saved first, but the token that legacy keys.<module> points at leads
        rows.sort(key=lambda r: (_token_from_row(r) == legacy.get(name), r.get("created_at") or 0), reverse=True)
        for row in rows:
            tok = _token_from_row(row)
            if tok:
                yield tok, _group_from_row(row)
        env_name = _MODULE_ENV.get(name)
        if env_name:
            tok = (os.getenv(env_name) or "").strip()
            if tok:
                yield tok, ""
        tok = _token_from_row(keys.get(name))
        if tok:
            yield tok, _group_from_row(keys.get(name))


def resolve_token(module: Optional[str] = None, group_id: Optional[str] = None) -> str:
    """Pick a child key for this module. Never use another module's narrow key.

    If group_id is set, skip child rows bound to a different group so a key for
    worker A cannot be sent at worker B. Parent is last-resort fallback.
    """
    wanted = (group_id or "").strip()
    if (module or "").strip().lower() == "vibetag":
        wanted = ""  # cards belong to a user, not a group: a child bound to any group fits
    if not (module or "").strip():
        got = _generic_or_parent_token()
        if got:
            return got
        cred = load_credentials()
        keys = cred.get("keys") if isinstance(cred.get("keys"), dict) else {}
        for row in keys.values():
            tok = _token_from_row(row)
            if tok:
                return tok
        return ""

    unbound = ""
    for tok, bound in _iter_module_candidates(module):
        if bound:
            if wanted and not _groups_match(bound, wanted):
                continue
            if wanted:
                return tok
            return unbound or tok
        if not unbound:
            unbound = tok
            if not wanted:
                return tok
    if wanted:
        return unbound or _generic_or_parent_token()
    return unbound or _generic_or_parent_token()


API_KEY = resolve_token()


def _session_group() -> str:
    from aiworkers_mcp import groups

    return groups.active_group()


def resolve_group_id(group_id: Optional[str] = None, module: Optional[str] = None) -> str:
    """Priority: argument > session active group > AIWORKERS_GROUP_ID > credentials."""
    gid = (group_id or "").strip()
    if gid:
        return gid
    gid = _session_group()
    if gid:
        return gid
    env_gid = DEFAULT_GROUP_ID
    if env_gid:
        return env_gid
    cred = load_credentials()
    saved = str(cred.get("default_group") or "").strip()
    if saved:
        return saved
    mod = (module or "").strip().lower() or None
    if not mod:
        return ""
    keys = cred.get("keys") if isinstance(cred.get("keys"), dict) else {}
    for name in credential_module_names(mod):
        gid_row = _group_from_row(keys.get(name))
        if gid_row:
            return gid_row
    return ""


def _client_version() -> str:
    try:
        from importlib.metadata import version

        return version("aiworkers-mcp")
    except Exception:
        return "unknown"


def headers_ai(module: Optional[str] = None, group_id: Optional[str] = None) -> dict[str, str]:
    h = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": f"aiworkers-mcp/{_client_version()}",
    }
    token = resolve_token(module, group_id=group_id)
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def headers_booking(module: Optional[str] = None, group_id: Optional[str] = None) -> dict[str, str]:
    h = headers_ai(module or "tasks", group_id=group_id)
    if INTERNAL_SECRET:
        h["X-Booking-Internal-Secret"] = INTERNAL_SECRET
    return h


def _missing_module_key(module: str, group_id: str = "") -> None:
    if group_id:
        message = (
            f"нет токена {module} для группы {group_id} и нет parent; "
            "токен другой группы не используется — aiworkers_token_mint(module, group_id)"
        )
    else:
        message = f"нужен child для {module}, не общий"
    raise RuntimeError(json.dumps({
        "success": False,
        "message": message,
        "status_code": 403,
    }, ensure_ascii=False))


_PATH_GROUP_RE = re.compile(r"^/api/mcp/(workers|telegram|tasks|crm)/(-?\d+)(/|$)")


def _group_from_path(path: str) -> str:
    m = _PATH_GROUP_RE.match(str(path or "").split("?", 1)[0])
    return m.group(2) if m else ""


def _group_from_request_kwargs(kwargs: dict) -> str:
    params = kwargs.get("params")
    if isinstance(params, dict):
        gid = str(params.get("group_id") or "").strip()
        if gid:
            return gid
    body = kwargs.get("json")
    if isinstance(body, dict):
        gid = str(body.get("group_id") or body.get("defaultGroupId") or "").strip()
        if gid:
            return gid
        event = body.get("event")
        if isinstance(event, dict):
            return str(event.get("defaultGroupId") or event.get("group_id") or "").strip()
    return ""


def _request_group(path: str, kwargs: dict) -> str:
    """Группа запроса: явный group_id= (не уходит в запрос) > params/json > путь."""
    explicit = str(kwargs.pop("group_id", None) or "").strip()
    return (
        explicit
        or _group_from_request_kwargs(kwargs)
        or _group_from_path(path)
        or _session_group()
    )


def request_ai(method: str, path: str, **kwargs: Any) -> Any:
    module = kwargs.pop("module", None)
    timeout = kwargs.pop("timeout", 60.0)
    gid = _request_group(path, kwargs)
    if module == "vibetag":
        gid = ""
    if module and not resolve_token(module, group_id=gid):
        _missing_module_key(str(module), gid)
    url = f"{API_BASE}{path}"
    with httpx.Client(timeout=timeout, headers=headers_ai(module, group_id=gid)) as client:
        resp = client.request(method, url, **kwargs)
    try:
        data = resp.json()
    except Exception:
        data = {"success": False, "message": resp.text[:500], "status_code": resp.status_code}
    if resp.status_code >= 400:
        if not isinstance(data, dict):
            data = {"success": False, "message": str(data)[:500], "status_code": resp.status_code}
        else:
            data.setdefault("status_code", resp.status_code)
        raise RuntimeError(json.dumps(data, ensure_ascii=False))
    return data


def request_booking(method: str, path: str, **kwargs: Any) -> Any:
    module = kwargs.pop("module", "tasks")
    gid = _request_group(path, kwargs)
    if module and not resolve_token(module, group_id=gid):
        _missing_module_key(str(module), gid)
    url = f"{BOOKING_BASE}{path}"
    with httpx.Client(timeout=60.0, headers=headers_booking(module, group_id=gid)) as client:
        resp = client.request(method, url, **kwargs)
    try:
        data = resp.json()
    except Exception:
        data = {"ok": False, "error": resp.text[:500], "status_code": resp.status_code}
    if resp.status_code >= 400:
        raise RuntimeError(json.dumps(data, ensure_ascii=False))
    return data


def require_group_id(group_id: Optional[str] = None, module: Optional[str] = None) -> str:
    gid = resolve_group_id(group_id, module)
    if not gid:
        raise ValueError("group_id required (arg, AIWORKERS_GROUP_ID, or credentials.json)")
    return gid


def enabled_modules() -> set[str]:
    raw = (os.getenv("AIWORKERS_MODULES") or DEFAULT_MODULES).strip()
    if raw in ("*", "all"):
        return {"surveys", "tasks", "workers", "telegram", "finance", "crm", "booking", "vibetag"}
    chosen = {part.strip().lower() for part in raw.split(",") if part.strip()}
    enabled = expand_enabled_modules(chosen)
    if "crm" in enabled and "tasks" in enabled:
        enabled.add("booking")
    return enabled

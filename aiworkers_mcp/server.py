"""
MCP server: AIWorkers / НЕЙРОСОТРУДНИКИ.

Thin stdio client. Business logic stays on private HTTPS APIs.

Environment:
  AIWORKERS_API_KEY       — parent or legacy Bearer (fallback)
  AIWORKERS_KEY_WORKERS   — child token for workers (also surveys/tasks/telegram/crm)
  AIWORKERS_API_BASE      — default https://ai.knopka.click
  AIWORKERS_BOOKING_BASE  — default https://book.knopka.click/booking
  AIWORKERS_GROUP_ID      — default Telegram group for tasks
  AIWORKERS_STRICT_WRITES — 1: destructive group tools require an explicit group_id
  AIWORKERS_MODULES       — comma list, default surveys,tasks,workers,telegram,crm,ads,vibetag
                            finance is stubbed (not in v1)
  AIWORKERS_KNOPKA_AI_KEY — user LLM key for api.knopka.click (or credentials knopka_ai)
  AIWORKERS_KNOPKA_AI_BASE — default https://api.knopka.click
  AIWORKERS_TG_TIMEOUT    — timeout seconds for /tg/ CRM calls (default 180)
  Tokens also from ~/.config/aiworkers/credentials.json (`aiworkers-mcp login`)
"""

from __future__ import annotations

import json
import os
import sys

try:
    from mcp.server.fastmcp import FastMCP
except ImportError as exc:
    print(
        'Missing dependency "mcp". Install: pip install aiworkers-mcp',
        file=sys.stderr,
    )
    raise SystemExit(1) from exc

from aiworkers_mcp.http import (
    enabled_modules,
    load_credentials,
    login_verify_url,
    request_ai,
    resolve_group_id,
    resolve_token,
    save_credentials,
)
from aiworkers_mcp.login import (
    clear_pending_device_code,
    device_poll,
    device_start,
    load_pending_device_code,
    login_help,
    save_child_token,
    save_parent_token,
    save_pending_device_code,
)
from aiworkers_mcp.module_names import CANONICAL_CHILD_MODULES, MINTABLE_MODULES, canonicalize_module
from aiworkers_mcp import groups
from aiworkers_mcp.output import GuardedMcp, mask_secrets
from aiworkers_mcp.modules import ads, ai, crm, developer, finance, flashcards, surveys, tasks, telegram, tg, vibetag, workers
from aiworkers_mcp.skill import fetch_skill, skill_as_json

mcp = FastMCP(
    "aiworkers",
    instructions=(
        "AIWorkers (НЕЙРОСОТРУДНИКИ) MCP. If there is no API key, call "
        "aiworkers_login_link and tell the human to open that Telegram URL "
        "(no token in the link), copy the one-time token from the Mini App, "
        "then run `aiworkers-mcp login` and paste it. Do not invent tokens. "
        "Call aiworkers_skill or aiworkers_skill_update to install SKILL.md. "
        "Call aiworkers_whoami first when a key exists. Live: surveys, tasks, "
        "workers (two-layer balance, salary/tt quote→confirm, partner), "
        "telegram (status+commands+restart, no send), booking CRM, "
        "VibeTag business cards (vibetag_*). "
        "Parent awp_ mints child awm_ via aiworkers_token_mint. "
        "ai_keys_issue mints a tariff LLM key (see ai_keys_catalog), ai_keys_child_issue a key with its own budget (not awp_/awm_); ai_keys_pause/resume toggle a key; "
        "then ai_chat / ai_request / ai_models and tg_* userbot CRM "
        "(/tg/: channels, bots, accounts). telegram_* is the worker bot "
        "process, not /tg/. ai_keys_wallet_key returns the wallet root key "
        "only if the human enabled it in the Mini App; every call is audited. "
        "Finance is not in v1."
    ),
)


@mcp.tool()
def aiworkers_login_link() -> str:
    """Share a Telegram URL to get a one-time MCP token. The link has no secret. After the Mini App shows the token once, run `aiworkers-mcp login` and paste it. Works without an existing key."""
    return json.dumps(login_help(), ensure_ascii=False, indent=2)


@mcp.tool()
def aiworkers_login_start() -> str:
    """Start a device-code login: mints THIS agent its own independent parent awp_ token without needing a human to copy-paste one. Returns a short user_code and a Telegram link — tell the human to open the link and tap Confirm in the Mini App (needs their 12-word wallet, same as any other aiworkers-mcp login). Does not reveal any secret. Call aiworkers_login_poll afterward to collect the result."""
    try:
        device_code, user_code, expires_in = device_start()
    except RuntimeError as e:
        return str(e)
    save_pending_device_code(device_code, user_code)
    return json.dumps({
        "success": True,
        "user_code": user_code,
        "verify_url": login_verify_url(user_code),
        "expires_in": expires_in,
        "next": "Tell the human to open verify_url in Telegram and tap Confirm in the Mini App, then call aiworkers_login_poll.",
    }, ensure_ascii=False, indent=2)


@mcp.tool()
def aiworkers_login_poll() -> str:
    """Poll for the result of aiworkers_login_start. Call again if status is 'pending' (human hasn't confirmed yet). On 'confirmed' the new parent awp_ token is written straight to credentials.json locally and NOT returned here — only its prefix/eth_address are. Restart the agent afterward so the new token is picked up."""
    pending = load_pending_device_code()
    device_code = str(pending.get("device_code") or "").strip()
    if not device_code:
        return json.dumps({"success": False, "message": "no pending login — call aiworkers_login_start first"}, ensure_ascii=False)
    try:
        data = device_poll(device_code)
    except RuntimeError as e:
        return str(e)
    status = data.get("status")
    if status == "pending":
        return json.dumps({"success": True, "status": "pending"}, ensure_ascii=False)
    if status == "confirmed":
        secret = str(data.get("parent_token") or "").strip()
        prefix = data.get("prefix") or (secret[:12] if secret else None)
        eth_address = data.get("eth_address")
        saved_path = None
        if secret:
            saved_path = save_parent_token(secret)
        secret = None  # drop the reference before building the response below
        clear_pending_device_code()
        return json.dumps({
            "success": True,
            "status": "confirmed",
            "kind": "parent",
            "prefix": prefix,
            "eth_address": eth_address,
            "saved": str(saved_path) if saved_path else None,
            "restart_hint": "Restart the agent (MCP server process) so the new awp_ token is used.",
        }, ensure_ascii=False, indent=2)
    clear_pending_device_code()
    return json.dumps({"success": True, "status": status}, ensure_ascii=False)


@mcp.tool()
def aiworkers_skill() -> str:
    """Return the AIWorkers MCP SKILL.md (how to log in and which tools to call). No existing key required."""
    return skill_as_json(install=False)


@mcp.tool()
def aiworkers_skill_update() -> str:
    """Write/refresh SKILL.md into ~/.cursor/skills/aiworkers (and project .cursor/skills if present). Call this to pick up the latest skill after a deploy. No existing key required."""
    return skill_as_json(install=True)


@mcp.tool()
def aiworkers_whoami() -> str:
    """Show what this API key can see: groups, modules, endpoint map. Call this first. If there is no key, or the stored one is invalid/revoked/expired, this reports that plainly instead of raising — it never echoes the full secret, only its prefix."""
    token = resolve_token()
    if not token:
        payload = login_help()
        payload["success"] = False
        payload["message"] = (
            "no MCP token. Open url, copy the one-time token, then run aiworkers-mcp login"
        )
        return json.dumps(payload, ensure_ascii=False, indent=2)
    try:
        data = request_ai("GET", "/api/mcp/whoami")
    except RuntimeError:
        try:
            data = request_ai("GET", "/api/survey/agent")
        except RuntimeError as e:
            payload = login_help()
            payload["success"] = False
            payload["message"] = (
                "a token is saved locally but the server rejected it (invalid, revoked, or expired). "
                "Open url, get a fresh one-time token, then run aiworkers-mcp login"
            )
            payload["token_prefix"] = token[:12]
            payload["server_error"] = str(e)[:300]
            return json.dumps(payload, ensure_ascii=False, indent=2)
    if not isinstance(data, dict):
        data = {"raw": data}
    data["modules_enabled"] = sorted(enabled_modules())
    groups.remember_whoami(data)
    data["effective"] = groups.effective_snapshot()
    return json.dumps(data, ensure_ascii=False, indent=2)


def _issue_error(exc: RuntimeError) -> str:
    """Error JSON passthrough; adds a hint for mcp_key_issue_disabled."""
    try:
        payload = json.loads(str(exc))
    except json.JSONDecodeError:
        return str(exc)
    if isinstance(payload, dict) and payload.get("code") == "mcp_key_issue_disabled":
        payload["hint"] = (
            "выпуск новых ключей через MCP выключен человеком в Mini App; "
            "не обходить, попросить включить"
        )
    return json.dumps(payload, ensure_ascii=False, indent=2) if isinstance(payload, dict) else str(exc)


@mcp.tool()
def aiworkers_token_mint(module: str, group_id: str = "", save: bool = True) -> str:
    """Mint a child awm_ token for one module + one group. Parent awp_ only. save=true (default) writes it to credentials.json so this MCP can call that module without Mini App; the response then carries only the token prefix, never the secret. save=false returns the secret ONCE and stores nothing. Free for now; later will debit group TokenTime."""
    requested = (module or "").strip().lower()
    if requested not in MINTABLE_MODULES:
        raise ValueError(f"module must be one of: {', '.join(sorted(MINTABLE_MODULES))}")
    mod = canonicalize_module(requested)
    if mod not in CANONICAL_CHILD_MODULES:
        raise ValueError(f"module must be one of: {', '.join(sorted(MINTABLE_MODULES))}")
    gid = resolve_group_id(group_id, module=mod)
    if not gid:
        raise ValueError("group_id required (arg, AIWORKERS_GROUP_ID, or credentials.json)")
    if not resolve_token():
        payload = login_help()
        payload["success"] = False
        payload["message"] = (
            "parent awp_ required to mint. Open url, copy the token, then aiworkers-mcp login"
        )
        return json.dumps(payload, ensure_ascii=False, indent=2)
    try:
        data = request_ai(
            "POST",
            "/api/mcp/identity/tokens",
            json={"module": mod, "group_id": gid},
        )
    except RuntimeError as e:
        return _issue_error(e)
    if not isinstance(data, dict):
        data = {"raw": data}
    secret = str(data.get("token") or "").strip()
    if save and secret:
        path = save_child_token(secret, module=mod, group_id=gid, source="mint")
        data.pop("token", None)
        data["token_prefix"] = secret[:12]
        data["saved"] = str(path)
        data["saved_module"] = mod
        data["saved_group_id"] = gid
        data["restart_hint"] = (
            "child is in credentials.json; next tool calls for this module use it. "
            "The secret is not shown (save=true). Restart the agent if a tool still 403s. "
            "Do not commit the token or paste the seed."
        )
        # nothing else in the response may carry the secret
        return mask_secrets(json.dumps(data, ensure_ascii=False, indent=2)).replace(secret, secret[:8] + "…[masked]")
    data["restart_hint"] = (
        "save=false: the token is shown ONCE, copy it now; it is not stored. "
        "Do not commit the token or paste the seed."
    )
    return json.dumps(data, ensure_ascii=False, indent=2)


@mcp.resource("aiworkers://skill")
def aiworkers_skill_resource() -> str:
    """Latest SKILL.md for this MCP."""
    return fetch_skill()["content"]


_MODULE_LOADERS = {
    "surveys": surveys.register,
    "tasks": tasks.register,
    "workers": workers.register,
    "telegram": telegram.register,
    "finance": finance.register,
    "crm": crm.register,
    "ads": ads.register,
    "vibetag": vibetag.register,
}


# Групповые модули: _context в ответах, маскирование секретов, STRICT_WRITES.
# У vibetag нет group_id, для него действует только маскирование секретов.
_GROUP_MODULES = frozenset({"surveys", "tasks", "workers", "telegram", "crm", "vibetag"})


def _load_modules() -> None:
    chosen = enabled_modules()
    if (os.getenv("AIWORKERS_MODULES") or "").strip().lower() in ("*", "all"):
        chosen.add("ads")
    for name, loader in _MODULE_LOADERS.items():
        if name in chosen:
            loader(GuardedMcp(mcp, name) if name in _GROUP_MODULES else mcp)
    groups.register(mcp)
    ai.register(mcp)
    tg.register(mcp)
    flashcards.register(mcp)
    developer.register(mcp)


_load_modules()


_REPO_URL = "git+https://github.com/dimaneuron/aiworkers-mcp.git"


def _cmd_update() -> int:
    """Reinstall the package from GitHub with whichever tool installed it (uv/pipx), then refresh SKILL.md."""
    import shutil
    import subprocess

    from aiworkers_mcp import __version__

    if shutil.which("uv"):
        cmd = ["uv", "tool", "install", "--force", _REPO_URL]
    elif shutil.which("pipx"):
        cmd = ["pipx", "install", "--force", _REPO_URL]
    else:
        cmd = [sys.executable, "-m", "pip", "install", "--user", "--upgrade", _REPO_URL]
    print(f"aiworkers-mcp {__version__}: updating via {cmd[0]}…")
    rc = subprocess.call(cmd)
    if rc != 0:
        print(f"update failed (exit {rc})", file=sys.stderr)
        return rc
    exe = shutil.which("aiworkers-mcp")
    if exe:
        subprocess.call([exe, "--version"])
        subprocess.call([exe, "skill", "update"], stdout=subprocess.DEVNULL)
    print("Done. Restart the MCP server (Cursor/Claude → MCP → restart aiworkers) to load new tools.")
    return 0


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "login":
        from aiworkers_mcp.login import cmd_login

        cmd_login(sys.argv[2:])
        return
    if len(sys.argv) > 1 and sys.argv[1] in {"--version", "-V", "version"}:
        from aiworkers_mcp import __version__

        print(f"aiworkers-mcp {__version__}")
        return
    if len(sys.argv) > 1 and sys.argv[1] == "update":
        sys.exit(_cmd_update())
    if len(sys.argv) > 1 and sys.argv[1] in {"skill", "skill-update", "skill-install"}:
        from aiworkers_mcp.skill import read_bundled_skill, skill_as_json

        cmd = sys.argv[1]
        if cmd == "skill" and (len(sys.argv) < 3 or sys.argv[2] not in {"update", "install"}):
            print(read_bundled_skill())
            return
        print(skill_as_json(install=True))
        return
    if not resolve_token():
        print(
            "Warning: no MCP token (aiworkers-mcp login or AIWORKERS_API_KEY) — authenticated tools will return 401.",
            file=sys.stderr,
        )
    mcp.run()


if __name__ == "__main__":
    main()

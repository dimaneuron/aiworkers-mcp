"""Worker card, memory, chats, ready replies — HTTP to /api/mcp/*."""

from __future__ import annotations

import json
from typing import Any

from aiworkers_mcp.http import request_ai as _request_ai, require_group_id as _require_group_id


def request_ai(method: str, path: str, **kwargs: Any):
    kwargs.setdefault("module", "workers")
    return _request_ai(method, path, **kwargs)


def require_group_id(group_id: str = ""):
    return _require_group_id(group_id, module="workers")


def _rr_group_id(group_id: str = ""):
    """Group for readyreply tools: a narrow `readyreply` child (or workers/parent) works."""
    return _require_group_id(group_id, module="readyreply")


def _mon_group_id(group_id: str = ""):
    """Group for monitors tools: narrow `monitors` child (or parent) only."""
    return _require_group_id(group_id, module="monitors")


def _mon_request(method: str, path: str, **kwargs: Any):
    kwargs.setdefault("module", "monitors")
    return _request_ai(method, path, **kwargs)


def _rr_request(method: str, path: str, **kwargs: Any):
    kwargs.setdefault("module", "readyreply")
    return _request_ai(method, path, **kwargs)


def _dump(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def _call(method: str, path: str, **kwargs: Any) -> str:
    try:
        return _dump(request_ai(method, path, **kwargs))
    except RuntimeError as exc:
        try:
            payload = json.loads(str(exc))
        except json.JSONDecodeError:
            raise
        if isinstance(payload, dict) and payload.get("status_code") in (400, 403, 409, 429):
            return _dump(payload)
        raise


def _fetch_text(path: str, gid: str) -> str:
    """GET an endpoint that returns markdown (request_ai would parse it as JSON and truncate)."""
    import httpx

    from aiworkers_mcp import http as _http

    with httpx.Client(timeout=60.0, headers=_http.headers_ai("workers", group_id=gid)) as client:
        resp = client.get(f"{_http.API_BASE}{path}")
    try:
        data = resp.json()
    except Exception:
        data = None
    if resp.status_code >= 400:
        raise RuntimeError(json.dumps(data if isinstance(data, dict) else {"success": False, "message": resp.text[:500], "status_code": resp.status_code}, ensure_ascii=False))
    if isinstance(data, dict):
        for k in ("markdown", "docs", "text"):
            if isinstance(data.get(k), str):
                return data[k]
        return _dump(data)
    return resp.text


def _need_group(group_id: str = "") -> str:
    try:
        return require_group_id(group_id)
    except ValueError:
        raise ValueError("нужен group_id") from None


def register(mcp) -> None:
    @mcp.tool()
    def workers_list() -> str:
        """List workers this key can access. Each row has group tt/usd/stars. Root account is the shared USD wallet once. For one group use workers_balance."""
        return _call("GET", "/api/mcp/workers")

    @mcp.tool()
    def workers_get(group_id: str = "") -> str:
        """Read the worker card (no bot tokens). For money prefer workers_balance."""
        gid = require_group_id(group_id)
        return _call("GET", f"/api/mcp/workers/{gid}")

    @mcp.tool()
    def workers_update(group_id: str = "", patch_json: str = "{}") -> str:
        """Update worker fields: status, lang, paid_until, translate_langs. Never write tt here — use workers_salary_quote or workers_tt_buy_quote."""
        try:
            patch = json.loads(patch_json or "{}")
        except json.JSONDecodeError as e:
            raise ValueError(f"invalid patch_json: {e}") from e
        if not isinstance(patch, dict):
            raise ValueError("patch_json must be an object")
        if "tt" in patch:
            raise ValueError(
                "do not write tt via workers_update; use workers_salary_quote or workers_tt_buy_quote"
            )
        gid = require_group_id(group_id)
        return _call("POST", f"/api/mcp/workers/{gid}", json=patch)

    @mcp.tool()
    def workers_balance(group_id: str = "") -> str:
        """Two layers: account.usd (shared wallet) and group.tt (TokenTime). Empty group_id uses credentials / AIWORKERS_GROUP_ID, else «нужен group_id». Does not charge."""
        gid = _need_group(group_id)
        return _call("GET", f"/api/mcp/workers/{gid}/balance")

    @mcp.tool()
    def workers_topup_link(group_id: str = "", amount_usd: float | None = None) -> str:
        """URL to top up the ACCOUNT wallet in @aiworkersbot (users.balance). Does not credit group tt. No tt_credit. If amount_usd omitted: ask_amount=true and start=addBalance. If set: start=addBalance_10 (integer USD); bot shows Change amount. Dot in start payload is invalid."""
        gid = _need_group(group_id)
        params = {}
        if amount_usd is not None:
            params["amount_usd"] = amount_usd
        return _call("GET", f"/api/mcp/workers/{gid}/topup_link", params=params)

    @mcp.tool()
    def workers_salary_quote(add_usd: int, group_id: str = "") -> str:
        """Preview raising YOUR contribution by whole USD. Debits account, adds add_usd*3600 tt, raises solary. Does not charge until workers_salary_confirm(quote_id, confirm=true). Other admins can raise their own share."""
        gid = _need_group(group_id)
        return _call("POST", f"/api/mcp/workers/{gid}/salary/quote", json={"add_usd": add_usd})

    @mcp.tool()
    def workers_salary_confirm(quote_id: str, confirm: bool = False, group_id: str = "") -> str:
        """Charge a salary quote. confirm must be true. Quote lives ~5 min; reuse is 409. Cannot decrease contribution (write @dimaneuron)."""
        gid = _need_group(group_id)
        return _call(
            "POST",
            f"/api/mcp/workers/{gid}/salary/confirm",
            json={"quote_id": quote_id, "confirm": confirm},
        )

    @mcp.tool()
    def workers_tt_buy_quote(
        group_id: str = "",
        amount_usd: float | None = None,
        tt: float | None = None,
    ) -> str:
        """Preview one-time tt buy at 10x subscription ($10 → 3600 tt). Does not change solary. Pass amount_usd or tt. Does not charge until workers_tt_buy_confirm."""
        gid = _need_group(group_id)
        body: dict[str, Any] = {}
        if amount_usd is not None:
            body["amount_usd"] = amount_usd
        if tt is not None:
            body["tt"] = tt
        return _call("POST", f"/api/mcp/workers/{gid}/tt/quote", json=body)

    @mcp.tool()
    def workers_tt_buy_confirm(quote_id: str, confirm: bool = False, group_id: str = "") -> str:
        """Charge a one-time tt quote. confirm must be true. Quote lives ~5 min; reuse is 409. solary unchanged."""
        gid = _need_group(group_id)
        return _call(
            "POST",
            f"/api/mcp/workers/{gid}/tt/confirm",
            json={"quote_id": quote_id, "confirm": confirm},
        )

    @mcp.tool()
    def workers_partner() -> str:
        """Platform partner terms, catalog/builder/community URLs, ref_link. rates is a constants dict — do not invent percents if empty. Not the worker-bot /ref product."""
        return _call("GET", "/api/mcp/workers/partner")

    @mcp.tool()
    def workers_memory_get(group_id: str = "", topic: str = "") -> str:
        """Read memory topics and entries. Optional topic=topic_<id>."""
        gid = require_group_id(group_id)
        params: dict[str, Any] = {}
        if topic:
            params["topic"] = topic
        return _dump(request_ai("GET", f"/api/mcp/workers/{gid}/memory", params=params))

    @mcp.tool()
    def workers_memory_add(content: str, group_id: str = "", topic: str = "") -> str:
        """Add a memory entry to a topic (topic_*)."""
        gid = require_group_id(group_id)
        if not topic:
            raise ValueError("topic is required")
        return _dump(
            request_ai(
                "POST",
                f"/api/mcp/workers/{gid}/memory",
                json={"action": "add", "memory_topic": topic, "content": content},
            )
        )

    @mcp.tool()
    def workers_memory_edit(
        message_id: str, content: str, group_id: str = "", topic: str = ""
    ) -> str:
        """Edit a memory entry by message_id."""
        gid = require_group_id(group_id)
        if not topic:
            raise ValueError("topic is required")
        return _dump(
            request_ai(
                "POST",
                f"/api/mcp/workers/{gid}/memory",
                json={
                    "action": "edit",
                    "memory_topic": topic,
                    "message_id": message_id,
                    "content": content,
                },
            )
        )

    @mcp.tool()
    def workers_memory_delete(message_id: str, group_id: str = "", topic: str = "") -> str:
        """Delete a memory entry by message_id."""
        gid = require_group_id(group_id)
        if not topic:
            raise ValueError("topic is required")
        return _dump(
            request_ai(
                "POST",
                f"/api/mcp/workers/{gid}/memory",
                json={
                    "action": "delete",
                    "memory_topic": topic,
                    "message_id": message_id,
                },
            )
        )

    @mcp.tool()
    def workers_memory_create_topic(name: str = "", group_id: str = "") -> str:
        """Create a new memory forum topic."""
        gid = require_group_id(group_id)
        return _dump(
            request_ai(
                "POST",
                f"/api/mcp/workers/{gid}/memory",
                json={"action": "create_topic", "name": name},
            )
        )

    @mcp.tool()
    def workers_chats_list(group_id: str = "", limit: int = 100) -> str:
        """List user chats (no message logs)."""
        gid = require_group_id(group_id)
        return _dump(
            request_ai("GET", f"/api/mcp/workers/{gid}/chats", params={"limit": limit})
        )

    @mcp.tool()
    def workers_chats_get(user_id: str, group_id: str = "") -> str:
        """Get one user chat card (no message logs)."""
        gid = require_group_id(group_id)
        uid = (user_id or "").strip()
        if not uid:
            raise ValueError("user_id is required")
        return _dump(
            request_ai("GET", f"/api/mcp/workers/{gid}/chats", params={"user_id": uid})
        )

    @mcp.tool()
    def workers_chat_send(
        user_id: str,
        text: str = "",
        rr_id: str = "",
        channel: str = "auto",
        group_id: str = "",
    ) -> str:
        """Send one message to a known chat from workers_chats_list. channel=auto|bot|embed|topic (auto: bot DM, or embed outbox for widget users). Mirrors into the user's forum topic. Need text and/or rr_id. Does not send to arbitrary Telegram ids. Rate-limited."""
        gid = require_group_id(group_id)
        uid = (user_id or "").strip()
        if not uid:
            raise ValueError("user_id is required")
        body: dict[str, Any] = {"user_id": uid, "channel": channel or "auto"}
        if text:
            body["text"] = text
        if rr_id:
            body["rr_id"] = rr_id
        return _call("POST", f"/api/mcp/workers/{gid}/chats/send", json=body)

    @mcp.tool()
    def channels_list(group_id: str = "") -> str:
        """List external HTTP channels of the worker bot (id, label, user_id, enabled, mirror_dm, has_webhook, limit_day). has_webhook=false is normal (webhook is optional). Keys are never returned."""
        gid = require_group_id(group_id)
        return _call("GET", f"/api/mcp/workers/{gid}/channels")

    @mcp.tool()
    def channels_create(label: str, user_id: str = "", group_id: str = "") -> str:
        """Create an external channel (Bearer awc_...) bound to a Telegram user_id (empty = group owner). The key and webhook_secret are shown ONLY in this response: give them to the human, they cannot be read again (use channels_rotate_key)."""
        gid = require_group_id(group_id)
        body: dict[str, Any] = {"label": label or ""}
        if (user_id or "").strip():
            body["user_id"] = user_id.strip()
        return _call("POST", f"/api/mcp/workers/{gid}/channels", json=body)

    def _cid(channel_id: str) -> str:
        cid = (channel_id or "").strip()
        if not cid:
            raise ValueError("channel_id is required")
        return cid

    @mcp.tool()
    def channels_set_webhook(channel_id: str, url: str, group_id: str = "") -> str:
        """OPTIONAL: set the https webhook URL for server integrations (events reply|operator_message, signed with X-AIW-Signature). Without a webhook the reply comes in the same POST (wait) and missed ones are fetched via GET /api/channel/result and /events. url='' removes the webhook."""
        gid = require_group_id(group_id)
        return _call("POST", f"/api/mcp/workers/{gid}/channels/{_cid(channel_id)}/webhook", json={"url": (url or "").strip()})

    @mcp.tool()
    def channels_rotate_key(channel_id: str, group_id: str = "") -> str:
        """Issue a new channel key; the old one stops working at once. The new key is shown ONLY in this response."""
        gid = require_group_id(group_id)
        return _call("POST", f"/api/mcp/workers/{gid}/channels/{_cid(channel_id)}/rotate")

    @mcp.tool()
    def channels_set_enabled(channel_id: str, enabled: bool, group_id: str = "") -> str:
        """Enable or disable a channel without revoking its key."""
        gid = require_group_id(group_id)
        return _call("POST", f"/api/mcp/workers/{gid}/channels/{_cid(channel_id)}/enable", json={"enabled": bool(enabled)})

    @mcp.tool()
    def channels_set_mirror(channel_id: str, enabled: bool, group_id: str = "") -> str:
        """Turn the DM mirror on/off: when on (default) every turn of the channel is duplicated to the channel owner's Telegram DM with the group bot (incoming message + bot reply, labelled with the channel label and awc_<channel_id>, never the secret key). The duplicates are not stored in history and do not trigger the bot."""
        gid = require_group_id(group_id)
        return _call("POST", f"/api/mcp/workers/{gid}/channels/{_cid(channel_id)}/mirror", json={"enabled": bool(enabled)})

    @mcp.tool()
    def channels_set_limit(channel_id: str, limit_day: int, group_id: str = "") -> str:
        """Set the daily message limit of a channel (0 = no limit)."""
        gid = require_group_id(group_id)
        return _call("POST", f"/api/mcp/workers/{gid}/channels/{_cid(channel_id)}/limit", json={"limit_day": int(limit_day)})

    @mcp.tool()
    def channels_revoke(channel_id: str, group_id: str = "") -> str:
        """Permanently revoke a channel (key stops working, irreversible). Confirm with the human first."""
        gid = require_group_id(group_id)
        return _call("DELETE", f"/api/mcp/workers/{gid}/channels/{_cid(channel_id)}")

    @mcp.tool()
    def channels_docs(group_id: str = "") -> str:
        """Return the markdown integration guide for external channels (sync reply with wait, /result, /events, optional webhook, signature check)."""
        gid = require_group_id(group_id)
        return _fetch_text(f"/api/mcp/workers/{gid}/channels/docs", gid)

    @mcp.tool()
    def pay_products_list(group_id: str = "") -> str:
        """List Telegram Stars products of the worker (Mini App page payments): product_id, title, price_stars, has_webhook, enabled. Webhook secrets are never returned."""
        gid = require_group_id(group_id)
        return _call("GET", f"/api/mcp/workers/{gid}/pay/products")

    @mcp.tool()
    def pay_product_upsert(product_id: str, price_stars: int = 0, title: str = "", description: str = "", callback_url: str = "", enabled: bool = True, rotate_secret: bool = False, group_id: str = "") -> str:
        """Create/update a Stars product (a-z0-9_-, price 1..10000). callback_url (https) enables a payment.succeeded webhook signed with X-AIW-Signature; its webhook_secret is shown ONLY when set or rotated. price_stars=0 keeps the current price on update."""
        gid = require_group_id(group_id)
        body: dict[str, Any] = {"product_id": (product_id or "").strip(), "enabled": bool(enabled), "rotate_secret": bool(rotate_secret)}
        if price_stars:
            body["price_stars"] = int(price_stars)
        if title:
            body["title"] = title
        if description:
            body["description"] = description
        if callback_url:
            body["callback_url"] = callback_url.strip()
        return _call("POST", f"/api/mcp/workers/{gid}/pay/products", json=body)

    @mcp.tool()
    def pay_product_delete(product_id: str, group_id: str = "") -> str:
        """Delete a Stars product (past payments stay in the ledger)."""
        gid = require_group_id(group_id)
        return _call("DELETE", f"/api/mcp/workers/{gid}/pay/products/{(product_id or '').strip()}")

    @mcp.tool()
    def pay_key_issue(group_id: str = "") -> str:
        """Issue (or rotate) the payments key awpay_... used by external projects for GET /api/pay/status. Shown ONLY in this response; the old key stops working."""
        gid = require_group_id(group_id)
        return _call("POST", f"/api/mcp/workers/{gid}/pay/key")

    @mcp.tool()
    def pay_payments_list(user_id: str = "", product_id: str = "", limit: int = 100, group_id: str = "") -> str:
        """List recorded Stars payments (charge_id, user_id, product_id, amount, ts, status paid|refunded), newest first."""
        gid = require_group_id(group_id)
        params: dict[str, Any] = {"limit": int(limit)}
        if user_id:
            params["user_id"] = user_id
        if product_id:
            params["product_id"] = product_id
        return _call("GET", f"/api/mcp/workers/{gid}/pay/payments", params=params)

    @mcp.tool()
    def pay_refund(charge_id: str, group_id: str = "") -> str:
        """Refund a Stars payment by its charge_id (refundStarPayment). The payment becomes status=refunded and /api/pay/status stops reporting paid. Irreversible: confirm with the human first."""
        gid = require_group_id(group_id)
        return _call("POST", f"/api/mcp/workers/{gid}/pay/refund", json={"charge_id": (charge_id or "").strip()})

    @mcp.tool()
    def workers_broadcast_quote(rr_id: str, group_id: str = "") -> str:
        """Preview a one-shot DM blast of a ready reply to everyone who already wrote this worker bot. Does not send until workers_broadcast_confirm(quote_id, confirm=true). Not widget, not folders, not arbitrary ids."""
        gid = require_group_id(group_id)
        rid = (rr_id or "").strip()
        if not rid:
            raise ValueError("rr_id is required")
        return _call("POST", f"/api/mcp/workers/{gid}/broadcast/quote", json={"rr_id": rid})

    @mcp.tool()
    def workers_broadcast_confirm(quote_id: str, confirm: bool = False, group_id: str = "") -> str:
        """Start the quoted bot-user blast. confirm must be true. Quote lives ~5 min; reuse 409. Status goes to the mailing topic."""
        gid = require_group_id(group_id)
        qid = (quote_id or "").strip()
        if not qid:
            raise ValueError("quote_id is required")
        return _call(
            "POST",
            f"/api/mcp/workers/{gid}/broadcast/confirm",
            json={"quote_id": qid, "confirm": confirm},
        )

    @mcp.tool()
    def workers_readyreply_list(group_id: str = "", rr_id: str = "") -> str:
        """List ready replies (triggers, buttons, ids), or one item if rr_id is set. CLOUD auth only: awp_/awm_ key on ai.knopka.click (module workers, or the narrow `readyreply` child from aiworkers_token_mint). It reads the cloud worker's replies, not a self-hosted tg-mcp; a self-hosted client reads the same data with GET /api/mcp/workers/<gid>/readyreply and a readyreply child key."""
        gid = _rr_group_id(group_id)
        params: dict[str, Any] = {}
        if rr_id:
            params["rr_id"] = rr_id
        return _dump(_rr_request("GET", f"/api/mcp/workers/{gid}/readyreply", params=params))

    @mcp.tool()
    def workers_readyreply_upsert(
        item_json: str,
        group_id: str = "",
        rr_id: str = "",
        triggers_only: bool = False,
    ) -> str:
        """Create or update a ready reply (CLOUD auth: awp_/awm_ on ai.knopka.click). Posts the donor into the native ready-reply Telegram topic (P{message_id} + customization button). item_json: text/triggers/caption/buttons/topic_name. The response item contains `start_link` (https://t.me/<worker_bot>?start=P<message_id>): give THIS link to the user to open the ready reply in the bot, not `tg_link` (internal Telegram topic link, admin-only; may be null if the bot is not connected). triggers_only=true: rr_id must exist and item_json may hold only {"triggers": [...]}; it replaces the trigger list and NEVER posts or edits the donor and never creates the control message. This is the mode a self-hosted tg-mcp uses to sync triggers; a child key minted with module `readyreply` can do only this (plus list)."""
        try:
            item = json.loads(item_json or "{}")
        except json.JSONDecodeError as e:
            raise ValueError(f"invalid item_json: {e}") from e
        if not isinstance(item, dict):
            raise ValueError("item_json must be an object")
        gid = _rr_group_id(group_id)
        payload = {"action": "upsert", **item}
        if rr_id:
            payload["rr_id"] = rr_id
        if triggers_only:
            if not payload.get("rr_id") and not payload.get("id"):
                raise ValueError("triggers_only needs rr_id")
            payload["triggers_only"] = True
        return _dump(_rr_request("POST", f"/api/mcp/workers/{gid}/readyreply", json=payload))

    @mcp.tool()
    def workers_readyreply_delete(rr_id: str, group_id: str = "") -> str:
        """Delete a ready reply by id (cloud DB record only; the Telegram donor message stays). Needs a workers/parent key; the narrow `readyreply` child cannot delete."""
        gid = _rr_group_id(group_id)
        rid = (rr_id or "").strip()
        if not rid:
            raise ValueError("rr_id is required")
        return _dump(
            _rr_request(
                "POST",
                f"/api/mcp/workers/{gid}/readyreply",
                json={"action": "delete", "rr_id": rid},
            )
        )

    @mcp.tool()
    def workers_monitors_list(group_id: str = "") -> str:
        """List keyword-monitor rules of the self-hosted Telegram userbot (tg-mcp) stored in the cloud for this group. CLOUD auth: awp_ or an awm_ child minted with module `monitors` (aiworkers_token_mint). Rule fields: id, enabled, keywords, exclude, chats (null = all groups), emoji, log_chat, log_topic (forum topic id or null), sender_cooldown_secs, skip_bots."""
        gid = _mon_group_id(group_id)
        return _dump(_mon_request("GET", f"/api/mcp/workers/{gid}/monitors"))

    @mcp.tool()
    def workers_monitor_upsert(rule_json: str, group_id: str = "") -> str:
        """Create or update (by rule.id, idempotent) a keyword-monitor rule. rule_json example: {"id":"rent-search-pattaya","enabled":true,"keywords":["сниму*","ищу квартиру"],"exclude":["сдам*"],"chats":null,"emoji":"👍","log_chat":"-1002176166659","log_topic":null,"sender_cooldown_secs":1800,"skip_bots":true}. `слово*` = prefix match, a phrase with spaces matches whole. log_topic = forum topic id inside log_chat. Limits: 50 rules/group, 500 items per array. Unknown fields are kept."""
        try:
            rule = json.loads(rule_json or "{}")
        except json.JSONDecodeError as e:
            raise ValueError(f"invalid rule_json: {e}") from e
        if not isinstance(rule, dict):
            raise ValueError("rule_json must be an object")
        gid = _mon_group_id(group_id)
        return _dump(
            _mon_request("POST", f"/api/mcp/workers/{gid}/monitors", json={"action": "upsert", "rule": rule})
        )

    @mcp.tool()
    def workers_monitor_delete(rule_id: str, group_id: str = "") -> str:
        """Delete a keyword-monitor rule by id (cloud copy only; the local tg-mcp keeps its file until it syncs)."""
        gid = _mon_group_id(group_id)
        rid = (rule_id or "").strip()
        if not rid:
            raise ValueError("rule_id is required")
        return _dump(
            _mon_request("POST", f"/api/mcp/workers/{gid}/monitors", json={"action": "delete", "id": rid})
        )

    @mcp.tool()
    def workers_readyreply_create_topic(name: str = "", group_id: str = "") -> str:
        """Create a Telegram topic for ready replies."""
        gid = require_group_id(group_id)
        return _dump(
            request_ai(
                "POST",
                f"/api/mcp/workers/{gid}/readyreply",
                json={"action": "create_topic", "name": name},
            )
        )

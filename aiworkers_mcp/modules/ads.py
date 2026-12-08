"""Advertising campaigns — HTTP to /api/mcp/ads/*."""

from __future__ import annotations

import json
import os
from typing import Any

from aiworkers_mcp.http import request_ai as _request_ai, require_group_id as _require_group_id


def request_ai(method: str, path: str, **kwargs: Any):
    kwargs.setdefault("module", "ads")
    return _request_ai(method, path, **kwargs)


def require_group_id(group_id: str = ""):
    return _require_group_id(group_id, module="ads")


def _dump(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def _admin_enabled() -> bool:
    """Maintenance tools are registered only when AIWORKERS_MCP_ADS_ADMIN=1."""
    return (os.environ.get("AIWORKERS_MCP_ADS_ADMIN") or "").strip().lower() in ("1", "true", "yes")


def _call(method: str, path: str, **kwargs: Any) -> str:
    try:
        return _dump(request_ai(method, path, **kwargs))
    except RuntimeError as exc:
        try:
            payload = json.loads(str(exc))
        except json.JSONDecodeError:
            raise
        if isinstance(payload, dict) and payload.get("status_code") in (400, 402, 403, 404, 409, 429):
            return _dump(payload)
        raise


def _json_obj(raw: str, name: str) -> dict:
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError as e:
        raise ValueError(f"invalid {name}: {e}") from e
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object")
    return value


def register(mcp) -> None:
    @mcp.tool()
    def ads_platforms_list() -> str:
        """List advertising platforms and whether each is available now."""
        return _call("GET", "/api/mcp/ads/platforms")

    @mcp.tool()
    def ads_platforms_compare(brief_json: str = "{}") -> str:
        """Compare platforms for a brief (product, audience, goal, budget_usd, link, geo, language, notes as JSON) and get a recommendation."""
        return _call("POST", "/api/mcp/ads/platforms/compare", json={"brief": _json_obj(brief_json, "brief_json")})

    @mcp.tool()
    def ads_campaign_create(brief_json: str, platform: str = "telegram", group_id: str = "") -> str:
        """Create an ad campaign draft from a brief (JSON with at least "product"; optional audience, goal, budget_usd, link, geo, language, notes). Returns campaign_id."""
        gid = require_group_id(group_id)
        return _call(
            "POST",
            "/api/mcp/ads/campaigns",
            json={"brief": _json_obj(brief_json, "brief_json"), "platform": platform, "group_id": gid},
        )

    @mcp.tool()
    def ads_campaign_prepare(campaign_id: int, group_id: str = "") -> str:
        """Build the target audience and three creative variants for a campaign."""
        gid = require_group_id(group_id)
        return _call("POST", f"/api/mcp/ads/campaigns/{int(campaign_id)}/prepare", json={"group_id": gid})

    @mcp.tool()
    def ads_campaign_get(campaign_id: int, group_id: str = "") -> str:
        """Read one campaign: status, brief, audience, creatives, budget."""
        gid = require_group_id(group_id)
        return _call("GET", f"/api/mcp/ads/campaigns/{int(campaign_id)}", params={"group_id": gid})

    @mcp.tool()
    def ads_campaigns_list(limit: int = 50, offset: int = 0, group_id: str = "") -> str:
        """List campaigns of the group with their status labels."""
        gid = require_group_id(group_id)
        return _call("GET", "/api/mcp/ads/campaigns", params={"group_id": gid, "limit": limit, "offset": offset})

    @mcp.tool()
    def ads_campaign_submit(campaign_id: int, creative_index: int = 0, group_id: str = "") -> str:
        """Choose a creative variant (0-based index) and start the campaign launch."""
        gid = require_group_id(group_id)
        return _call(
            "POST",
            f"/api/mcp/ads/campaigns/{int(campaign_id)}/submit",
            json={"creative_index": creative_index, "group_id": gid},
        )

    @mcp.tool()
    def ads_campaign_stats(campaign_id: int, group_id: str = "") -> str:
        """Latest statistics, history and recommendations (raise budget, change creative, pause) for a campaign."""
        gid = require_group_id(group_id)
        return _call("GET", f"/api/mcp/ads/campaigns/{int(campaign_id)}/stats", params={"group_id": gid})

    @mcp.tool()
    def ads_campaign_update(campaign_id: int, brief_json: str, group_id: str = "") -> str:
        """Edit brief fields of a campaign before launch (JSON with any of product, audience, goal, budget_usd, link, geo, language, notes). Creatives must be prepared again afterwards."""
        gid = require_group_id(group_id)
        return _call(
            "POST",
            f"/api/mcp/ads/campaigns/{int(campaign_id)}/update",
            json={"brief": _json_obj(brief_json, "brief_json"), "group_id": gid},
        )

    @mcp.tool()
    def ads_creative_edit(campaign_id: int, creative_index: int, title: str = "", text: str = "", cta: str = "", group_id: str = "") -> str:
        """Edit title / text / cta of one creative variant (0-based index)."""
        gid = require_group_id(group_id)
        body: dict[str, Any] = {"creative_index": creative_index, "group_id": gid}
        for key, val in (("title", title), ("text", text), ("cta", cta)):
            if val:
                body[key] = val
        return _call("POST", f"/api/mcp/ads/campaigns/{int(campaign_id)}/creative/edit", json=body)

    @mcp.tool()
    def ads_creatives_more(campaign_id: int, group_id: str = "") -> str:
        """Generate additional creative variants for a campaign."""
        gid = require_group_id(group_id)
        return _call("POST", f"/api/mcp/ads/campaigns/{int(campaign_id)}/creatives/more", json={"group_id": gid})

    @mcp.tool()
    def ads_campaign_budget(campaign_id: int, budget_usd: float | None = None, amount: float | None = None, group_id: str = "") -> str:
        """Change the campaign budget. Pass amount in the advertising account currency (preferred) or budget_usd (legacy, converted)."""
        gid = require_group_id(group_id)
        body: dict[str, Any] = {"group_id": gid}
        if amount is not None:
            body["amount"] = amount
        elif budget_usd is not None:
            body["budget_usd"] = budget_usd
        else:
            raise ValueError("amount or budget_usd required")
        return _call("POST", f"/api/mcp/ads/campaigns/{int(campaign_id)}/budget", json=body)

    @mcp.tool()
    def ads_balance(group_id: str = "") -> str:
        """Advertising balance of the group: available, in ads, pending, in the account currency with a USD estimate."""
        gid = require_group_id(group_id)
        return _call("GET", "/api/mcp/ads/balance", params={"group_id": gid})

    @mcp.tool()
    def ads_balance_topup_quote(amount_usd: float, group_id: str = "") -> str:
        """Top up the advertising balance from the account balance (quote, then confirm): returns quote_id and the amount that will arrive."""
        gid = require_group_id(group_id)
        return _call("POST", "/api/mcp/ads/balance/topup/quote", json={"amount_usd": amount_usd, "group_id": gid})

    @mcp.tool()
    def ads_balance_topup_confirm(quote_id: str, confirm: bool = False, group_id: str = "") -> str:
        """Confirm a top-up quote (confirm=true) and get the updated advertising balance."""
        gid = require_group_id(group_id)
        return _call(
            "POST",
            "/api/mcp/ads/balance/topup/confirm",
            json={"quote_id": quote_id, "confirm": bool(confirm), "group_id": gid},
        )

    @mcp.tool()
    def ads_campaign_cancel(campaign_id: int, group_id: str = "") -> str:
        """Cancel a campaign."""
        gid = require_group_id(group_id)
        return _call("POST", f"/api/mcp/ads/campaigns/{int(campaign_id)}/cancel", json={"group_id": gid})

    @mcp.tool()
    def ads_campaign_pause(campaign_id: int, group_id: str = "") -> str:
        """Pause a running campaign."""
        gid = require_group_id(group_id)
        return _call("POST", f"/api/mcp/ads/campaigns/{int(campaign_id)}/pause", json={"group_id": gid})

    @mcp.tool()
    def ads_campaign_resume(campaign_id: int, group_id: str = "") -> str:
        """Resume a paused campaign."""
        gid = require_group_id(group_id)
        return _call("POST", f"/api/mcp/ads/campaigns/{int(campaign_id)}/resume", json={"group_id": gid})

    @mcp.tool()
    def ads_creative_replace(campaign_id: int, creative_index: int = -1, creative_json: str = "", group_id: str = "") -> str:
        """Replace the creative of a launched campaign: pass creative_index of an existing variant, or creative_json ({"title","text","cta"}) for your own."""
        gid = require_group_id(group_id)
        body: dict[str, Any] = {"group_id": gid}
        if creative_index != -1:
            body["creative_index"] = creative_index
        if creative_json and creative_json.strip():
            body["creative"] = _json_obj(creative_json, "creative_json")
        return _call("POST", f"/api/mcp/ads/campaigns/{int(campaign_id)}/creative/replace", json=body)

    @mcp.tool()
    def ads_campaign_delete(campaign_id: int, group_id: str = "") -> str:
        """Delete a campaign that has not been launched (or was cancelled)."""
        gid = require_group_id(group_id)
        return _call("DELETE", f"/api/mcp/ads/campaigns/{int(campaign_id)}", params={"group_id": gid})

    @mcp.tool()
    def ads_campaign_requests(campaign_id: int, group_id: str = "") -> str:
        """List change requests of a campaign with their state."""
        gid = require_group_id(group_id)
        return _call("GET", f"/api/mcp/ads/campaigns/{int(campaign_id)}/requests", params={"group_id": gid})

    if _admin_enabled():
        @mcp.tool()
        def ads_requests_pending(state: str = "pending") -> str:
            """Maintenance: list change requests across all groups, default state=pending."""
            return _call("GET", "/api/mcp/ads/requests", params={"state": state})

        @mcp.tool()
        def ads_request_resolve(campaign_id: int, request_id: int, state: str, note: str = "") -> str:
            """Maintenance: close a change request, state is done or declined, optional note."""
            return _call(
                "POST",
                f"/api/mcp/ads/campaigns/{int(campaign_id)}/requests/{int(request_id)}/resolve",
                json={"state": state, "note": note},
            )

        @mcp.tool()
        def ads_ops_update(campaign_id: int, status: str = "", stats_url: str = "", budget_usd: float | None = None, note: str = "") -> str:
            """Maintenance: update campaign status / stats_url / budget, optional note."""
            body: dict[str, Any] = {}
            if note:
                body["note"] = note
            if status:
                body["status"] = status
            if stats_url:
                body["stats_url"] = stats_url
            if budget_usd is not None:
                body["budget_usd"] = budget_usd
            return _call("POST", f"/api/mcp/ads/campaigns/{int(campaign_id)}/ops", json=body)

        @mcp.tool()
        def ads_stats_record(campaign_id: int, views: int, clicks: int, spent_usd: float) -> str:
            """Maintenance: record a statistics snapshot for a campaign."""
            return _call(
                "POST",
                f"/api/mcp/ads/campaigns/{int(campaign_id)}/stats",
                json={"views": views, "clicks": clicks, "spent_usd": spent_usd},
            )

        @mcp.tool()
        def ads_admin_reconcile(tenant_id: str = "") -> str:
            """Maintenance: run a balance reconciliation, for one tenant or all."""
            return _call("POST", "/api/mcp/ads/admin/reconcile", json={"tenant_id": tenant_id} if tenant_id else {})

        @mcp.tool()
        def ads_admin_bind(campaign_id: int, tg_ad_id: int) -> str:
            """Maintenance: attach an already running ad to a campaign."""
            return _call("POST", f"/api/mcp/ads/admin/campaigns/{int(campaign_id)}/bind", json={"tg_ad_id": int(tg_ad_id)})

        @mcp.tool()
        def ads_admin_unfreeze(tenant_id: str) -> str:
            """Maintenance: reactivate the advertising account of a tenant."""
            return _call("POST", f"/api/mcp/ads/admin/tenants/{tenant_id}/unfreeze", json={})

        @mcp.tool()
        def ads_admin_pause(tenant_id: str) -> str:
            """Maintenance: pause every live ad of a tenant at once."""
            return _call("POST", f"/api/mcp/ads/admin/tenants/{tenant_id}/pause", json={})

        @mcp.tool()
        def ads_admin_api_calls(limit: int = 100, tenant_id: str = "") -> str:
            """Maintenance: recent outgoing API calls log."""
            params: dict[str, Any] = {"limit": limit}
            if tenant_id:
                params["tenant_id"] = tenant_id
            return _call("GET", "/api/mcp/ads/admin/api_calls", params=params)


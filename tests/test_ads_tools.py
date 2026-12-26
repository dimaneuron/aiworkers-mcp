"""ads tools: balance / top-up wiring and staff tools gated by AIWORKERS_MCP_ADS_ADMIN."""

import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aiworkers_mcp.modules import ads as ads_mod

STAFF = {"ads_requests_pending", "ads_request_resolve", "ads_ops_update", "ads_stats_record",
         "ads_admin_reconcile", "ads_admin_bind", "ads_admin_unfreeze", "ads_admin_pause", "ads_admin_api_calls"}


class _Mcp:
    def __init__(self):
        self.tools = {}

    def tool(self):
        def deco(fn):
            self.tools[fn.__name__] = fn
            return fn

        return deco


def _register(flag):
    env = {k: v for k, v in os.environ.items() if k != "AIWORKERS_MCP_ADS_ADMIN"}
    if flag is not None:
        env["AIWORKERS_MCP_ADS_ADMIN"] = flag
    m = _Mcp()
    with patch.dict(os.environ, env, clear=True):
        ads_mod.register(m)
    return m


class AdsToolsTest(unittest.TestCase):
    def test_staff_tools_hidden_without_flag(self):
        for flag in (None, "", "0"):
            names = set(_register(flag).tools)
            self.assertFalse(names & STAFF, flag)
            self.assertIn("ads_balance", names)
            self.assertIn("ads_campaign_budget", names)

    def test_staff_tools_with_flag(self):
        names = set(_register("1").tools)
        self.assertTrue(STAFF <= names)

    def test_descriptions_neutral(self):
        for t in _register("1").tools.values():
            doc = (t.__doc__ or "").lower()
            self.assertNotIn("staff", doc)
            self.assertNotIn("internal", doc)

    def test_balance_and_topup_calls(self):
        tools = _register(None).tools
        calls = []

        def fake(method, path, **kw):
            calls.append((method, path, kw))
            return {"success": True}

        with patch.object(ads_mod, "request_ai", fake), patch.object(ads_mod, "require_group_id", lambda g="": "-100"):
            tools["ads_balance"]()
            tools["ads_balance_topup_quote"](10)
            tools["ads_balance_topup_confirm"]("q1", True)
            tools["ads_campaign_budget"](5, amount=20)
            tools["ads_campaign_budget"](5, budget_usd=30)
            with self.assertRaises(ValueError):
                tools["ads_campaign_budget"](5)
        self.assertEqual(calls[0][:2], ("GET", "/api/mcp/ads/balance"))
        self.assertEqual(calls[1][2]["json"], {"amount_usd": 10, "group_id": "-100"})
        self.assertEqual(calls[2][2]["json"], {"quote_id": "q1", "confirm": True, "group_id": "-100"})
        self.assertEqual(calls[3][2]["json"], {"group_id": "-100", "amount": 20})
        self.assertEqual(calls[4][2]["json"], {"group_id": "-100", "budget_usd": 30})

    def test_402_returned_as_payload(self):
        tools = _register(None).tools
        err = RuntimeError(json.dumps({"success": False, "status_code": 402, "message": "insufficient_funds"}))

        def boom(*a, **k):
            raise err

        with patch.object(ads_mod, "request_ai", boom), patch.object(ads_mod, "require_group_id", lambda g="": "-100"):
            out = json.loads(tools["ads_balance"]())
        self.assertEqual(out["status_code"], 402)


if __name__ == "__main__":
    unittest.main()

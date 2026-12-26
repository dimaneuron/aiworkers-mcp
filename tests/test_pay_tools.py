"""pay_* tools: HTTP wiring (mocked)."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aiworkers_mcp.modules import workers as w


class _Mcp:
    def __init__(self):
        self.tools = {}

    def tool(self):
        def deco(fn):
            self.tools[fn.__name__] = fn
            return fn
        return deco


class PayToolsTest(unittest.TestCase):
    def test_wiring(self):
        m = _Mcp()
        w.register(m)
        calls = []
        with patch.object(w, "request_ai", lambda method, path, **kw: calls.append((method, path, kw)) or {"success": True}), \
                patch.object(w, "require_group_id", lambda g="": g or "-100"):
            t = m.tools
            t["pay_products_list"]()
            t["pay_product_upsert"]("p1", price_stars=100, callback_url=" https://a.b/h ")
            t["pay_product_delete"]("p1")
            t["pay_key_issue"]()
            t["pay_payments_list"](user_id="42")
            t["pay_refund"](" ch1 ")
        self.assertEqual([(c[0], c[1]) for c in calls], [
            ("GET", "/api/mcp/workers/-100/pay/products"),
            ("POST", "/api/mcp/workers/-100/pay/products"),
            ("DELETE", "/api/mcp/workers/-100/pay/products/p1"),
            ("POST", "/api/mcp/workers/-100/pay/key"),
            ("GET", "/api/mcp/workers/-100/pay/payments"),
            ("POST", "/api/mcp/workers/-100/pay/refund"),
        ])
        self.assertEqual(calls[1][2]["json"]["callback_url"], "https://a.b/h")
        self.assertEqual(calls[5][2]["json"], {"charge_id": "ch1"})


if __name__ == "__main__":
    unittest.main()

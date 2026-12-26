"""channels_* tools: HTTP wiring (mocked)."""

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


class ChannelsToolsTest(unittest.TestCase):
    def setUp(self):
        self.m = _Mcp()
        w.register(self.m)
        self.calls = []

        def fake(method, path, **kw):
            self.calls.append((method, path, kw))
            return {"success": True}

        self.p1 = patch.object(w, "request_ai", fake)
        self.p2 = patch.object(w, "require_group_id", lambda g="": g or "-100")
        self.p1.start()
        self.p2.start()

    def tearDown(self):
        self.p1.stop()
        self.p2.stop()

    def test_registered(self):
        for n in ("channels_list", "channels_create", "channels_set_webhook", "channels_rotate_key",
                  "channels_set_enabled", "channels_set_mirror", "channels_set_limit", "channels_revoke", "channels_docs"):
            self.assertIn(n, self.m.tools)

    def test_wiring(self):
        t = self.m.tools
        t["channels_list"]()
        t["channels_create"]("site", user_id="42")
        t["channels_create"]("x")
        t["channels_set_webhook"]("c1", " https://a.b/hook ")
        t["channels_rotate_key"]("c1")
        t["channels_set_enabled"]("c1", False)
        t["channels_set_limit"]("c1", 50)
        t["channels_revoke"]("c1")
        t["channels_set_mirror"]("c1", False)
        t["channels_set_mirror"]("c1", True)
        c = self.calls
        self.assertEqual(c[0][:2], ("GET", "/api/mcp/workers/-100/channels"))
        self.assertEqual(c[1][2]["json"], {"label": "site", "user_id": "42"})
        self.assertEqual(c[2][2]["json"], {"label": "x"})
        self.assertEqual(c[3][:2], ("POST", "/api/mcp/workers/-100/channels/c1/webhook"))
        self.assertEqual(c[3][2]["json"], {"url": "https://a.b/hook"})
        self.assertEqual(c[4][:2], ("POST", "/api/mcp/workers/-100/channels/c1/rotate"))
        self.assertEqual(c[5][2]["json"], {"enabled": False})
        self.assertEqual(c[6][2]["json"], {"limit_day": 50})
        self.assertEqual(c[7][:2], ("DELETE", "/api/mcp/workers/-100/channels/c1"))
        self.assertEqual(c[8][:2], ("POST", "/api/mcp/workers/-100/channels/c1/mirror"))
        self.assertEqual(c[8][2]["json"], {"enabled": False})
        self.assertEqual(c[9][2]["json"], {"enabled": True})
        self.assertIn("never the secret", self.m.tools["channels_set_mirror"].__doc__)

    def test_webhook_optional_and_removable(self):
        t = self.m.tools
        t["channels_set_webhook"]("c1", "")
        self.assertEqual(self.calls[-1][2]["json"], {"url": ""})
        doc = t["channels_set_webhook"].__doc__
        self.assertIn("OPTIONAL", doc)
        self.assertIn("/result", doc)
        self.assertIn("/events", doc)
        self.assertIn("/events", t["channels_docs"].__doc__)

    def test_channel_id_required(self):
        with self.assertRaises(ValueError):
            self.m.tools["channels_revoke"]("")

    def test_key_shown_once_in_docstrings(self):
        for n in ("channels_create", "channels_rotate_key"):
            self.assertIn("ONLY", self.m.tools[n].__doc__)


if __name__ == "__main__":
    unittest.main()

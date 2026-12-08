"""request_ai/request_booking выбирают токен по группе из group_id=, params, json и пути."""

import json
import unittest

from _helpers import fake_httpx, tmp_credentials

from aiworkers_mcp import http

CRED = {
    "parent": "awp_PARENTPARENTPARENT0001",
    "keys": {
        "workers": {"token": "awm_WORKERSGROUPAAAAAAAA01", "group_id": "-100111"},
        "telegram": {"token": "awm_TELEGRAMGROUPAAAAAAA1", "group_id": "-100111"},
    },
}
CRED_NO_PARENT = {"keys": CRED["keys"]}


class GroupRoutingTest(unittest.TestCase):
    def test_path_group_matches_child(self):
        with tmp_credentials(CRED), fake_httpx() as f:
            http.request_ai("GET", "/api/mcp/workers/-100111/balance", module="workers")
        self.assertTrue(f.tokens()[0].startswith("awm_WORKERS"))

    def test_path_other_group_never_sends_foreign_child(self):
        with tmp_credentials(CRED), fake_httpx() as f:
            http.request_ai("GET", "/api/mcp/workers/-100222/balance", module="workers")
        tok = f.tokens()[0]
        self.assertTrue(tok.startswith("awp_PARENT"))
        self.assertFalse(tok.startswith("awm_"))

    def test_no_token_for_group_and_no_parent_is_clear_error(self):
        with tmp_credentials(CRED_NO_PARENT), fake_httpx() as f:
            with self.assertRaises(RuntimeError) as cm:
                http.request_ai("GET", "/api/mcp/telegram/-100222/status", module="telegram")
        self.assertEqual(f.calls, [])
        payload = json.loads(str(cm.exception))
        self.assertIn("-100222", payload["message"])

    def test_explicit_group_id_kwarg_not_in_body(self):
        with tmp_credentials(CRED), fake_httpx() as f:
            http.request_ai("POST", "/api/survey/agent", module="workers",
                            group_id="-100111", json={"a": 1})
        self.assertEqual(f.calls[0]["json"], {"a": 1})
        self.assertTrue(f.tokens()[0].startswith("awm_WORKERS"))

    def test_explicit_group_id_other_group_uses_parent(self):
        with tmp_credentials(CRED), fake_httpx() as f:
            http.request_ai("GET", "/api/x", module="workers", group_id="-100999")
        self.assertTrue(f.tokens()[0].startswith("awp_PARENT"))
        self.assertNotIn("group_id", f.calls[0])

    def test_params_group_still_works(self):
        with tmp_credentials(CRED), fake_httpx() as f:
            http.request_ai("GET", "/api/mcp/crm/context", module="workers",
                            params={"group_id": "-100111"})
        self.assertTrue(f.tokens()[0].startswith("awm_WORKERS"))

    def test_path_regex_variants(self):
        g = http._group_from_path
        self.assertEqual(g("/api/mcp/tasks/-100555"), "-100555")
        self.assertEqual(g("/api/mcp/crm/42/x?y=1"), "42")
        self.assertEqual(g("/api/mcp/workers"), "")
        self.assertEqual(g("/api/mcp/crm/context"), "")

    def test_booking_group_kwarg(self):
        data = {"keys": {"tasks": {"token": "awm_TASKSGROUPAAAAAAAAAA1", "group_id": "-100111"}}}
        with tmp_credentials(data), fake_httpx() as f:
            http.request_booking("POST", "/x", group_id="-100111", json={"k": 1})
            with self.assertRaises(RuntimeError):
                http.request_booking("POST", "/x", group_id="-100222", json={"k": 1})
        self.assertEqual(len(f.calls), 1)
        self.assertEqual(f.calls[0]["json"], {"k": 1})


if __name__ == "__main__":
    unittest.main()

"""aiworkers_use_group / groups_list / token_list, приоритет группы, whoami.effective."""

import json
import unittest
from unittest.mock import patch

from _helpers import FakeMcp, fake_httpx, tmp_credentials

from aiworkers_mcp import groups, http

WHOAMI = {"success": True, "groups": [
    {"group_id": -1001, "title": "Цветочная лавка"},
    {"group_id": -1002, "title": "Цветы оптом"},
    {"group_id": -1003, "title": "Кофейня"},
]}
CRED = {
    "parent": "awp_PARENTPARENTPARENT0001",
    "keys": {"surveys": {"token": "awm_SURVEYSAAAAAAAAAAAAA1", "group_id": "-1003"}},
    "tokens": [
        {"prefix": "awm_SURVEYSAA", "module": "surveys", "group_id": "-1003",
         "token": "awm_SURVEYSAAAAAAAAAAAAA1", "source": "mint", "created_at": 1},
        {"prefix": "awm_WORKERSBB", "module": "workers", "group_id": "-1001",
         "token": "awm_WORKERSBBBBBBBBBBBBB1", "source": "mint", "created_at": 2},
    ],
}


def _tools():
    m = FakeMcp()
    groups.register(m)
    return m.tools


def _whoami(rec):
    return WHOAMI if rec["url"].endswith("/api/mcp/whoami") else {"success": True}


class GroupsToolsTest(unittest.TestCase):
    def test_use_group_numeric_and_priority(self):
        with tmp_credentials(CRED, env={"AIWORKERS_GROUP_ID": "-1003"}), fake_httpx(_whoami):
            self.assertEqual(http.resolve_group_id("", "surveys"), "-1003")  # env
            out = json.loads(_tools()["aiworkers_use_group"]("-1001"))
            self.assertTrue(out["success"])
            self.assertEqual(out["group_title"], "Цветочная лавка")
            self.assertEqual(http.resolve_group_id("", "surveys"), "-1001")  # сессия > env
            self.assertEqual(http.resolve_group_id("-5", "surveys"), "-5")   # аргумент > сессия

    def test_use_group_by_fragment(self):
        with tmp_credentials(CRED), fake_httpx(_whoami):
            out = json.loads(_tools()["aiworkers_use_group"]("кофе"))
            self.assertEqual(out["active_group"], "-1003")

    def test_ambiguous_changes_nothing(self):
        with tmp_credentials(CRED), fake_httpx(_whoami):
            t = _tools()
            t["aiworkers_use_group"]("-1003")
            out = json.loads(t["aiworkers_use_group"]("цвет"))
            self.assertTrue(out["ambiguous"])
            self.assertEqual({c["group_id"] for c in out["candidates"]}, {"-1001", "-1002"})
            self.assertEqual(groups.active_group(), "-1003")

    def test_no_match(self):
        with tmp_credentials(CRED), fake_httpx(_whoami):
            out = json.loads(_tools()["aiworkers_use_group"]("нет такой"))
            self.assertFalse(out["success"])
            self.assertEqual(groups.active_group(), "")

    def test_persist_writes_default_group(self):
        with tmp_credentials(CRED) as path, fake_httpx(_whoami):
            _tools()["aiworkers_use_group"]("-1002", persist=True)
            self.assertEqual(json.loads(path.read_text())["default_group"], "-1002")
            groups.reset_state()
            self.assertEqual(http.resolve_group_id("", "surveys"), "-1002")

    def test_session_not_persisted_by_default(self):
        with tmp_credentials(CRED) as path, fake_httpx(_whoami):
            _tools()["aiworkers_use_group"]("-1002")
            self.assertNotIn("default_group", json.loads(path.read_text()))

    def test_groups_list_cache_and_paging(self):
        with tmp_credentials(CRED), fake_httpx(_whoami) as f:
            t = _tools()
            a = json.loads(t["aiworkers_groups_list"]())
            b = json.loads(t["aiworkers_groups_list"](query="цвет", limit=1))
            self.assertFalse(a["cached"])
            self.assertTrue(b["cached"])
            self.assertEqual((b["total"], len(b["groups"])), (2, 1))
            self.assertEqual(len(f.calls), 1)
            t["aiworkers_groups_list"](refresh=True)
            self.assertEqual(len(f.calls), 2)
            c = json.loads(t["aiworkers_groups_list"](offset=2))
            self.assertEqual(len(c["groups"]), 1)

    def test_groups_cache_expires(self):
        with tmp_credentials(CRED), fake_httpx(_whoami) as f:
            t = _tools()
            t["aiworkers_groups_list"]()
            groups._CACHE["ts"] -= groups.CACHE_TTL + 1
            t["aiworkers_groups_list"]()
            self.assertEqual(len(f.calls), 2)

    def test_cache_has_no_secrets(self):
        leaky = {"groups": [{"group_id": 1, "title": "G", "bot_token": "123:ABC", "token": "awm_LEAKLEAKLEAKLEAKLEAK"}]}
        with tmp_credentials(CRED), fake_httpx(lambda r: leaky):
            out = _tools()["aiworkers_groups_list"]()
        self.assertNotIn("LEAK", out)
        self.assertNotIn("123:ABC", out)

    def test_token_list_prefixes_only(self):
        with tmp_credentials(CRED):
            t = _tools()
            out = t["aiworkers_token_list"]()
            self.assertNotIn("SURVEYSAAAAAAAAAAAAA1", out)
            self.assertNotIn("PARENTPARENTPARENT0001", out)
            data = json.loads(out)
            self.assertTrue(all("token" not in r for r in data["tokens"]))
            self.assertEqual({r["kind"] for r in data["tokens"]}, {"child", "parent"})
            only = json.loads(t["aiworkers_token_list"](module="workers", group_id="-1001"))
            self.assertEqual(only["count"], 1)
            self.assertEqual(only["tokens"][0]["prefix"], "awm_WORKERSB")

    def test_effective_snapshot(self):
        with tmp_credentials(CRED), fake_httpx(_whoami):
            _tools()["aiworkers_use_group"]("-1001")
            eff = groups.effective_snapshot()
        self.assertEqual(eff["active_group"], "-1001")
        self.assertEqual(eff["per_module"]["workers"]["token_prefix"], "awm_WORKERSB")
        self.assertEqual(eff["per_module"]["surveys"]["group_id"], "-1001")
        self.assertTrue(eff["per_module"]["surveys"]["token_prefix"].startswith("awp_"))

    def test_session_group_drives_token_choice(self):
        with tmp_credentials(CRED), fake_httpx(_whoami) as f:
            groups.set_active_group("-1003")
            http.request_ai("GET", "/api/survey/agent", module="surveys")
        self.assertTrue(f.tokens()[0].startswith("awm_SURVEYS"))


if __name__ == "__main__":
    unittest.main()

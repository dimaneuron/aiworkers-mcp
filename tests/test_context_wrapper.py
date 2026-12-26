"""_context в ответах групповых инструментов, маскирование, AIWORKERS_STRICT_WRITES."""

import json
import unittest

from _helpers import FakeMcp, FakeResponse, fake_httpx, tmp_credentials

from aiworkers_mcp import groups, output
from aiworkers_mcp.modules import crm, surveys, tasks, telegram, workers

CRED = {
    "parent": "awp_PARENTPARENTPARENT0001",
    "tokens": [
        {"prefix": "awm_WORKERSAA", "module": "workers", "group_id": "-1001",
         "token": "awm_WORKERSAAAAAAAAAAAAA1", "source": "mint", "created_at": 1},
        {"prefix": "awm_SURVEYSBB", "module": "surveys", "group_id": "-1002",
         "token": "awm_SURVEYSBBBBBBBBBBBBB1", "source": "mint", "created_at": 2},
    ],
}


def _reg(mod, name):
    m = FakeMcp()
    mod.register(output.GuardedMcp(m, name))
    return m.tools


class ContextWrapperTest(unittest.TestCase):
    def setUp(self):
        self._ctx = tmp_credentials(CRED)
        self._ctx.__enter__()
        groups._CACHE["groups"] = [{"group_id": "-1001", "title": "Цветочная лавка"}]
        groups._CACHE["ts"] = 10 ** 12

    def tearDown(self):
        self._ctx.__exit__(None, None, None)

    def test_context_added_for_group_tools(self):
        with fake_httpx():
            out = json.loads(_reg(workers, "workers")["workers_balance"]("-1001"))
        self.assertEqual(out["_context"], {
            "group_id": "-1001", "group_title": "Цветочная лавка", "token_prefix": "awm_WORKERSA"})
        self.assertTrue(out["success"])

    def test_context_for_survey_and_unknown_title(self):
        with fake_httpx():
            out = json.loads(_reg(surveys, "surveys")["survey_agent_stats"]("s1", group_id="-1002"))
        self.assertEqual(out["_context"]["group_id"], "-1002")
        self.assertIsNone(out["_context"]["group_title"])
        self.assertEqual(out["_context"]["token_prefix"], "awm_SURVEYSB")

    def test_context_uses_active_group_when_not_passed(self):
        groups.set_active_group("-1001")
        with fake_httpx():
            out = json.loads(_reg(telegram, "telegram")["telegram_status"]())
        self.assertEqual(out["_context"]["group_id"], "-1001")

    def test_no_context_for_account_tools(self):
        with fake_httpx():
            t = _reg(workers, "workers")
            out = json.loads(t["workers_list"]())
            self.assertNotIn("_context", out)
            self.assertNotIn("_context", json.loads(t["workers_partner"]()))

    def test_signature_and_name_preserved(self):
        import inspect
        fn = _reg(tasks, "tasks")["tasks_get"]
        self.assertEqual(fn.__name__, "tasks_get")
        self.assertIn("group_id", inspect.signature(fn).parameters)
        self.assertEqual(inspect.signature(fn).parameters["task_id"].annotation, int)

    def test_secrets_masked_in_output_and_errors(self):
        leak = "awm_" + "L3akL3akL3akL3akL3ak"
        with fake_httpx(lambda r: {"success": True, "note": leak}):
            out = _reg(workers, "workers")["workers_balance"]("-1001")
        self.assertNotIn("L3akL3ak", out)
        with fake_httpx(lambda r: FakeResponse({"message": leak}, 500)):
            with self.assertRaises(RuntimeError) as cm:
                _reg(workers, "workers")["workers_balance"]("-1001")
        self.assertNotIn("L3akL3ak", str(cm.exception))

    def test_channel_key_not_masked(self):
        key = "awc_" + "K3yK3yK3yK3yK3yK3yK3"
        with fake_httpx(lambda r: {"success": True, "key": key}):
            out = _reg(workers, "workers")["channels_create"]("lbl", group_id="-1001")
        self.assertIn(key, out)

    def test_strict_writes_requires_explicit_group(self):
        env = {"AIWORKERS_STRICT_WRITES": "1", "AIWORKERS_GROUP_ID": "-1001"}
        with tmp_credentials(CRED, env=env), fake_httpx() as f:
            groups.set_active_group("-1001")
            w, s, t = _reg(workers, "workers"), _reg(surveys, "surveys"), _reg(telegram, "telegram")
            calls = [
                lambda: s["survey_agent_delete"]("sid", confirm=True),
                lambda: s["survey_agent_archive"]("sid"),
                lambda: w["workers_salary_confirm"]("q1", confirm=True),
                lambda: w["workers_tt_buy_confirm"]("q1", confirm=True),
                lambda: w["workers_broadcast_quote"]("rr"),
                lambda: w["workers_broadcast_confirm"]("q1", confirm=True),
                lambda: w["workers_chat_send"]("u1", text="hi"),
                lambda: w["channels_revoke"]("c1"),
                lambda: t["telegram_restart"](),
            ]
            for call in calls:
                out = json.loads(call())
                self.assertFalse(out["success"])
                self.assertTrue(out["strict_writes"])
            self.assertEqual(f.calls, [])
            # с явным group_id проходит; чтение без group_id тоже
            ok = json.loads(s["survey_agent_archive"]("sid", group_id="-1001"))
            self.assertTrue(ok["success"])
            self.assertTrue(json.loads(w["workers_balance"]())["success"])
            self.assertEqual(len(f.calls), 2)

    def test_strict_off_by_default(self):
        with fake_httpx() as f:
            out = json.loads(_reg(surveys, "surveys")["survey_agent_delete"]("sid", confirm=True))
        self.assertTrue(out["success"])
        self.assertEqual(len(f.calls), 1)

    def test_crm_context_present(self):
        with fake_httpx():
            out = json.loads(_reg(crm, "crm")["crm_context"](group_id="-1001"))
        self.assertEqual(out["_context"]["group_id"], "-1001")


if __name__ == "__main__":
    unittest.main()

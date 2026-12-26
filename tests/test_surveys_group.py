"""survey_* принимают необязательный group_id: выбор токена, не попадает в тело."""

import inspect
import json
import unittest

from _helpers import FakeMcp, fake_httpx, tmp_credentials

from aiworkers_mcp.modules import surveys

CRED = {
    "parent": "awp_PARENTPARENTPARENT0001",
    "tokens": [
        {"prefix": "awm_SURVEYSAA", "module": "surveys", "group_id": "-1001",
         "token": "awm_SURVEYSAAAAAAAAAAAAA1", "source": "mint", "created_at": 1},
        {"prefix": "awm_SURVEYSBB", "module": "surveys", "group_id": "-1002",
         "token": "awm_SURVEYSBBBBBBBBBBBBB1", "source": "mint", "created_at": 2},
    ],
}

FORMS = {"success": True, "forms": [
    {"survey_id": "a", "group_id": "-1001"},
    {"survey_id": "b", "group_id": "-1002"},
    {"survey_id": "c"},
]}


def _tools():
    m = FakeMcp()
    surveys.register(m)
    return m.tools


class SurveysGroupTest(unittest.TestCase):
    def test_all_survey_tools_have_optional_group_id(self):
        for name, fn in _tools().items():
            p = inspect.signature(fn).parameters.get("group_id")
            self.assertIsNotNone(p, name)
            self.assertFalse(p.default is inspect.Parameter.empty, name)

    def test_group_id_selects_token_and_not_in_body(self):
        with tmp_credentials(CRED), fake_httpx() as f:
            t = _tools()
            t["survey_agent_update"]("sid1", "dsl text", group_id="-1002")
            t["survey_agent_get"]("sid1", group_id="-1001")
            t["survey_agent_delete"]("sid1", confirm=True, group_id="-1002")
            t["survey_agent_archive"]("sid1", group_id="-1001")
        self.assertTrue(f.tokens()[0].startswith("awm_SURVEYSBB"))
        self.assertTrue(f.tokens()[1].startswith("awm_SURVEYSAA"))
        self.assertTrue(f.tokens()[2].startswith("awm_SURVEYSBB"))
        self.assertTrue(f.tokens()[3].startswith("awm_SURVEYSAA"))
        self.assertEqual(f.calls[0]["json"], {"text": "dsl text"})
        self.assertEqual(f.calls[3]["json"], {"archived": True})
        for c in f.calls:
            self.assertNotIn("group_id", json.dumps(c["json"] or {}))
            self.assertNotIn("group_id", c["params"] or {})

    def test_list_forms_filters_by_form_group(self):
        with tmp_credentials(CRED), fake_httpx(lambda r: FORMS) as f:
            out = json.loads(_tools()["survey_agent_list_forms"](group_id="-1001"))
        ids = [r["survey_id"] for r in out["forms"]]
        self.assertEqual(ids, ["a", "c"])
        self.assertTrue(f.tokens()[0].startswith("awm_SURVEYSAA"))

    def test_without_group_id_behaviour_unchanged(self):
        with tmp_credentials(CRED), fake_httpx(lambda r: FORMS) as f:
            out = json.loads(_tools()["survey_agent_list_forms"]())
        self.assertEqual(len(out["forms"]), 3)
        self.assertEqual(f.calls[0]["params"], None)
        # без группы выбирается первый подходящий токен, как раньше
        self.assertTrue(f.tokens()[0].startswith("awm_SURVEYS"))

    def test_unknown_group_uses_parent_never_foreign_child(self):
        with tmp_credentials(CRED), fake_httpx() as f:
            _tools()["survey_agent_stats"]("sid1", group_id="-9999")
        self.assertTrue(f.tokens()[0].startswith("awp_PARENT"))


if __name__ == "__main__":
    unittest.main()

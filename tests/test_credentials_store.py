"""Хранилище credentials: tokens[], старый формат, блокировка, права 0600, битый JSON."""

import json
import os
import stat
import subprocess
import sys
import threading
import unittest
from pathlib import Path

from _helpers import tmp_credentials

from aiworkers_mcp import http
from aiworkers_mcp.login import save_child_token

ROOT = Path(__file__).resolve().parents[1]


def _tok(tag: str) -> str:
    return ("awm_" + tag + "X" * 24)[:28]


class CredentialsStoreTest(unittest.TestCase):
    def test_old_format_resolves_without_migration(self):
        old = {"parent": "awp_PARENTPARENTPARENT0001",
               "keys": {"surveys": {"token": _tok("OLD"), "group_id": "-1"}}}
        with tmp_credentials(old) as path:
            self.assertTrue(http.resolve_token("surveys", "-1").startswith("awm_OLD"))
            self.assertTrue(http.resolve_token("surveys", "-2").startswith("awp_"))
            self.assertEqual(json.loads(path.read_text()), old)

    def test_two_tokens_same_module_different_groups(self):
        with tmp_credentials({}) as path:
            save_child_token(_tok("AAAA"), module="surveys", group_id="-1")
            save_child_token(_tok("BBBB"), module="surveys", group_id="-2")
            self.assertTrue(http.resolve_token("surveys", "-1").startswith("awm_AAAA"))
            self.assertTrue(http.resolve_token("surveys", "-2").startswith("awm_BBBB"))
            data = json.loads(path.read_text())
            self.assertEqual(len(data["tokens"]), 2)
            self.assertEqual(data["keys"]["surveys"]["group_id"], "-1")  # legacy: только если пусто
            self.assertEqual({r["prefix"] for r in data["tokens"]}, {_tok("AAAA")[:12], _tok("BBBB")[:12]})
            for r in data["tokens"]:
                self.assertEqual(set(r), {"prefix", "module", "group_id", "token", "source", "created_at"})

    def test_same_pair_replaces_duplicate(self):
        with tmp_credentials({}) as path:
            save_child_token(_tok("AAAA"), module="tasks", group_id="-1")
            save_child_token(_tok("CCCC"), module="tasks", group_id="-1")
            data = json.loads(path.read_text())
            self.assertEqual(len(data["tokens"]), 1)
            self.assertTrue(http.resolve_token("tasks", "-1").startswith("awm_CCCC"))
            self.assertTrue(data["keys"]["tasks"]["token"].startswith("awm_CCCC"))

    def test_alias_module_found_via_booking(self):
        with tmp_credentials({}):
            save_child_token(_tok("BOOK"), module="calendar", group_id="-7")
            self.assertTrue(http.resolve_token("crm", "-7").startswith("awm_BOOK"))

    def test_permissions_0600(self):
        with tmp_credentials({}) as path:
            save_child_token(_tok("AAAA"), module="surveys", group_id="-1")
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)

    def test_corrupt_json_does_not_crash_and_is_kept(self):
        with tmp_credentials() as path:
            path.write_text("{not json", encoding="utf-8")
            self.assertEqual(http.load_credentials(), {})
            save_child_token(_tok("AAAA"), module="surveys", group_id="-1")
            self.assertTrue(http.resolve_token("surveys", "-1").startswith("awm_AAAA"))
            self.assertEqual(path.with_name(path.name + ".corrupt").read_text(), "{not json")

    def test_save_credentials_merges_not_clobbers(self):
        with tmp_credentials({"parent": "awp_PARENTPARENTPARENT0001", "x": 1}) as path:
            http.save_credentials({"knopka_ai": {"key": "k"}})
            data = json.loads(path.read_text())
            self.assertEqual(data["x"], 1)
            self.assertIn("parent", data)
            self.assertIn("knopka_ai", data)

    def test_threads_do_not_lose_writes(self):
        with tmp_credentials({}) as path:
            def work(i):
                save_child_token(_tok(f"T{i:03d}"), module="surveys", group_id=str(-1000 - i))

            ts = [threading.Thread(target=work, args=(i,)) for i in range(30)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertEqual(len(json.loads(path.read_text())["tokens"]), 30)

    def test_processes_do_not_lose_writes(self):
        code = (
            "import sys; sys.path.insert(0, %r)\n"
            "from aiworkers_mcp.login import save_child_token\n"
            "i = int(sys.argv[1])\n"
            "save_child_token(('awm_P%%03d' %% i) + 'X'*24, module='tasks', group_id=str(-2000 - i))\n"
        ) % str(ROOT)
        with tmp_credentials({}) as path:
            env = dict(os.environ)
            procs = [subprocess.Popen([sys.executable, "-c", code, str(i)], env=env) for i in range(12)]
            self.assertTrue(all(p.wait(timeout=60) == 0 for p in procs))
            self.assertEqual(len(json.loads(path.read_text())["tokens"]), 12)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()

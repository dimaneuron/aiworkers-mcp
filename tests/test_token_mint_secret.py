"""aiworkers_token_mint: секрет не в ответе при save=true; фильтр маскирует aw*_ и sk-."""

import json
import unittest

from _helpers import fake_httpx, tmp_credentials

from aiworkers_mcp import server
from aiworkers_mcp.output import dump, mask_secrets

SECRET = "awm_" + "S3cr3tS3cr3tS3cr3tAB"
PARENT = "awp_PARENTPARENTPARENT0001"


def _mint_response(rec):
    return {"success": True, "token": SECRET, "prefix": SECRET[:12], "module": "surveys",
            "note": f"copy {SECRET} now"}


class TokenMintSecretTest(unittest.TestCase):
    def test_save_true_hides_secret_but_stores_it(self):
        with tmp_credentials({"parent": PARENT}) as path, fake_httpx(_mint_response):
            out = server.aiworkers_token_mint("surveys", "-100", save=True)
            self.assertNotIn(SECRET, out)
            self.assertNotIn("S3cr3tS3cr3tS3cr3tAB", out)
            data = json.loads(out)
            self.assertNotIn("token", data)
            self.assertEqual(data["token_prefix"], SECRET[:12])
            stored = json.loads(path.read_text())
            self.assertEqual(stored["tokens"][0]["token"], SECRET)

    def test_save_false_shows_secret_once_and_stores_nothing(self):
        with tmp_credentials({"parent": PARENT}) as path, fake_httpx(_mint_response):
            out = server.aiworkers_token_mint("surveys", "-100", save=False)
            self.assertEqual(json.loads(out)["token"], SECRET)
            self.assertNotIn("tokens", json.loads(path.read_text()))

    def test_mask_patterns(self):
        txt = "a awp_" + "A" * 20 + " b awm_" + "b-_" * 8 + " c aws_" + "C" * 25 + " d awc_" + "D" * 21
        txt += " e sk-" + "E" * 20 + " f sk-" + "x" * 40
        out = mask_secrets(txt)
        for ch in ("A" * 20, "C" * 25, "D" * 21, "E" * 20, "x" * 40):
            self.assertNotIn(ch, out)
        self.assertEqual(out.count("[masked]"), 6)

    def test_short_or_unrelated_not_masked(self):
        txt = "awp_short sk-short awx_" + "A" * 30 + " task-" + "B" * 30
        self.assertEqual(mask_secrets(txt), txt)

    def test_dump_masks(self):
        out = dump({"k": SECRET, "n": [1, {"x": "sk-" + "z" * 30}]})
        self.assertNotIn("S3cr3t", out)
        self.assertNotIn("zzzzzzzzzz", out)


if __name__ == "__main__":
    unittest.main()

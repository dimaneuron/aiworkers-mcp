"""vibetag_* tools: requests, token choice, clear/empty rules, local file checks. No network."""

from __future__ import annotations

import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from _helpers import FakeHttpx, FakeMcp, FakeResponse, tmp_credentials

from aiworkers_mcp import http, groups
from aiworkers_mcp.modules import vibetag

PARENT = {"parent": "awp_parent"}
JPEG = b"\xff\xd8\xff" + b"0" * 32
TOOLS = {
    "vibetag_meta", "vibetag_cards_list", "vibetag_card_get", "vibetag_card_create", "vibetag_card_update",
    "vibetag_about_set", "vibetag_button_upsert", "vibetag_button_remove", "vibetag_social_upsert",
    "vibetag_social_remove", "vibetag_media_set", "vibetag_stats", "vibetag_slug_change", "vibetag_card_delete",
    "vibetag_card_undo",
}


def tools():
    mcp = FakeMcp()
    vibetag.register(mcp)
    return mcp.tools


class VibetagToolsTests(unittest.TestCase):
    def run_tool(self, tool, /, data=PARENT, env=None, responder=None, **kwargs):
        fake = FakeHttpx(responder)
        with tmp_credentials(data, env), patch.object(http.httpx, "Client", fake.Client):
            out = json.loads(tools()[tool](**kwargs))
        return out, fake.calls

    def test_all_tools_registered(self):
        self.assertEqual(set(tools()), TOOLS)

    def test_requests(self):
        cases = [
            ("vibetag_meta", {}, "GET", "/meta", None),
            ("vibetag_cards_list", {}, "GET", "/cards", None),
            ("vibetag_card_get", {"card": "Demo"}, "GET", "/cards/demo", None),
            ("vibetag_card_create", {"slug": "demo", "name": "О", "handles_json": '["o"]'},
             "POST", "/cards", {"slug": "demo", "name": "О", "handles": ["o"]}),
            ("vibetag_button_upsert", {"card": "demo", "label": "Запись", "url": "https://x.y"},
             "PATCH", "/cards/demo", {"ops": [{"op": "button.add", "label": "Запись", "url": "https://x.y"}]}),
            ("vibetag_button_upsert", {"card": "demo", "match_label": "Запись", "position": 2},
             "PATCH", "/cards/demo", {"ops": [{"op": "button.update", "match": {"label": "Запись"}, "position": 2}]}),
            ("vibetag_button_remove", {"card": "demo", "label": "Запись"},
             "PATCH", "/cards/demo", {"ops": [{"op": "button.remove", "match": {"label": "Запись"}}]}),
            ("vibetag_social_upsert", {"card": "demo", "item_id": "tg1", "auto": False},
             "PATCH", "/cards/demo", {"ops": [{"op": "social.update", "id": "tg1", "auto": False}]}),
            ("vibetag_social_upsert", {"card": "demo", "platform": "telegram", "url": "https://t.me/x"},
             "PATCH", "/cards/demo", {"ops": [{"op": "social.add", "platform": "telegram", "url": "https://t.me/x"}]}),
            ("vibetag_social_remove", {"card": "demo", "item_id": "tg1"},
             "PATCH", "/cards/demo", {"ops": [{"op": "social.remove", "id": "tg1"}]}),
            ("vibetag_slug_change", {"card": "demo", "new_slug": "New", "confirm_slug": "demo", "rev": "r"},
             "POST", "/cards/demo/slug", {"new_slug": "new", "confirm_slug": "demo", "rev": "r"}),
            ("vibetag_card_delete", {"card": "demo", "confirm_slug": "demo", "rev": "r"},
             "POST", "/cards/demo/delete", {"confirm_slug": "demo", "rev": "r"}),
            ("vibetag_card_undo", {"card": "demo", "rev": "r"}, "POST", "/cards/demo/undo", {"rev": "r"}),
        ]
        for name, kwargs, method, path, body in cases:
            with self.subTest(name=name, kwargs=kwargs):
                _, calls = self.run_tool(name, **kwargs)
                self.assertEqual(len(calls), 1)
                self.assertEqual(calls[0]["method"], method)
                self.assertTrue(calls[0]["url"].endswith("/api/mcp/vibetag" + path), calls[0]["url"])
                self.assertEqual(calls[0]["json"], body)
                self.assertEqual(calls[0]["auth"], "Bearer awp_parent")

    def test_empty_means_keep_and_clear_erases(self):
        _, calls = self.run_tool("vibetag_card_update", card="demo", name="Новое", seo_title="T",
                                 clear="photo, birth,accent,seo_image", rev="r", dry_run=True)
        self.assertEqual(calls[0]["json"], {
            "set": {"name": "Новое", "photo": "", "birth": "", "style": {"accent": ""},
                    "seo": {"title": "T", "image": ""}},
            "rev": "r", "dry_run": True,
        })
        _, calls = self.run_tool("vibetag_about_set", card="demo", role="Коуч", faq_json="[]", clear="lead,topics")
        self.assertEqual(calls[0]["json"], {"set": {"about": {"role": "Коуч", "faq": [], "lead": "", "topics": []}}})

    def test_local_errors_send_nothing(self):
        cases = [
            ("vibetag_card_update", {"card": "demo"}),
            ("vibetag_card_update", {"card": "demo", "clear": "analytics"}),
            ("vibetag_card_update", {"card": "demo", "birth": "1990-01-01", "clear": "birth"}),
            ("vibetag_card_update", {"card": "demo", "handles_json": '"x"'}),
            ("vibetag_about_set", {"card": "demo"}),
            ("vibetag_card_get", {"card": "../meta"}),
            ("vibetag_card_get", {"card": "https://vibetag.knopka.click/demo"}),
            ("vibetag_button_upsert", {"card": "demo", "label": "x"}),
            ("vibetag_social_upsert", {"card": "demo", "platform": "telegram"}),
            ("vibetag_media_set", {"card": "demo", "kind": "photo"}),
            ("vibetag_media_set", {"card": "demo", "kind": "doc", "url": "https://x.y/a"}),
        ]
        for name, kwargs in cases:
            with self.subTest(name=name, kwargs=kwargs):
                out, calls = self.run_tool(name, **kwargs)
                self.assertFalse(out["success"])
                self.assertEqual(out["status_code"], 400)
                self.assertEqual(calls, [])

    def test_media_only_uploads_real_media(self):
        with tempfile.TemporaryDirectory() as d:
            photo, secret, big, fifo = (Path(d) / n for n in ("p.jpg", "id_rsa", "big.jpg", "pipe"))
            photo.write_bytes(JPEG)
            secret.write_bytes(b"-----BEGIN OPENSSH PRIVATE KEY-----")
            big.write_bytes(JPEG + b"0" * (2 * 1024 * 1024))
            os.mkfifo(fifo)
            _, calls = self.run_tool("vibetag_media_set", card="demo", kind="photo", file_path=str(photo), rev="r")
            self.assertEqual(calls[0]["json"], {"kind": "photo", "rev": "r",
                                                "content_base64": base64.b64encode(JPEG).decode()})
            for path, kind in ((secret, "photo"), (big, "photo"), (photo, "video"), (fifo, "photo"),
                               (Path(d), "photo"), (Path(d) / "absent", "photo")):
                with self.subTest(path=path.name, kind=kind):
                    out, calls = self.run_tool("vibetag_media_set", card="demo", kind=kind, file_path=str(path))
                    self.assertFalse(out["success"])
                    self.assertEqual(calls, [])

    def test_child_bound_to_any_group_is_used_despite_active_group(self):
        data = {"parent": "awp_parent", "tokens": [{"module": "vibetag", "group_id": "-100111", "token": "awm_vt"}]}
        _, calls = self.run_tool("vibetag_cards_list", data=data, env={"AIWORKERS_GROUP_ID": "-100222"})
        self.assertEqual(calls[0]["auth"], "Bearer awm_vt")
        with tmp_credentials(data), patch.object(groups, "active_group", lambda: "-100333"):
            self.assertEqual(http.resolve_token("vibetag", group_id="-100333"), "awm_vt")
        fake = FakeHttpx()
        with tmp_credentials(data), patch.object(groups, "active_group", lambda: "-100333"), \
                patch.object(http.httpx, "Client", fake.Client):
            tools()["vibetag_cards_list"]()
        self.assertEqual(fake.calls[0]["auth"], "Bearer awm_vt")

    def test_other_module_child_is_never_borrowed(self):
        data = {"tokens": [{"module": "workers", "group_id": "-100111", "token": "awm_workers"}]}
        out, calls = self.run_tool("vibetag_cards_list", data=data)
        self.assertEqual(out["status_code"], 403)
        self.assertEqual(calls, [])

    def test_server_errors_are_clean_json(self):
        for status, code in ((404, "not_found"), (409, "conflict"), (422, "invalid_fields"), (502, "vibetag_error")):
            out, _ = self.run_tool("vibetag_card_get", card="demo", responder=lambda rec: FakeResponse(
                {"success": False, "code": code, "message": "m"}, status))
            self.assertEqual((out["code"], out["status_code"]), (code, status))
        out, _ = self.run_tool("vibetag_cards_list", responder=lambda rec: FakeResponse(
            {"success": False, "message": "<html>"}, 404))
        self.assertIn("не поддерживает", out["message"])

    def test_timeout_on_write_warns(self):
        def boom(rec):
            raise httpx.ReadTimeout("slow")

        out, _ = self.run_tool("vibetag_card_undo", card="demo", rev="r", responder=boom)
        self.assertEqual(out["status_code"], 504)
        self.assertIn("перед повтором", out["message"])

    def test_media_timeout_is_longer(self):
        seen = []
        fake = FakeHttpx()

        def client(*args, **kwargs):
            seen.append(kwargs["timeout"])
            return fake.Client(*args, **kwargs)

        with tmp_credentials(PARENT), patch.object(http.httpx, "Client", client):
            tools()["vibetag_media_set"](card="demo", kind="photo", url="https://x.y/a.jpg")
            tools()["vibetag_cards_list"]()
        self.assertEqual(seen, [75.0, 60.0])

    def test_server_loads_tools(self):
        import asyncio

        with tmp_credentials(PARENT):
            from aiworkers_mcp.server import mcp

            listed = {t.name: t for t in asyncio.run(mcp.list_tools())}
        self.assertTrue(TOOLS <= set(listed))
        self.assertEqual(listed["vibetag_card_update"].inputSchema["required"], ["card"])


if __name__ == "__main__":
    unittest.main()

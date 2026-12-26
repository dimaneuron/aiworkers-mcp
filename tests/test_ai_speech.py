import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aiworkers_mcp.modules import ai


class _Mcp:
    def __init__(self):
        self.tools = {}

    def tool(self):
        return lambda fn: self.tools.setdefault(fn.__name__, fn)


class AiSpeechTests(unittest.TestCase):
    def setUp(self):
        mcp = _Mcp()
        ai.register(mcp)
        self.tools = mcp.tools
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "a.mp3"

    def test_saves_audio(self):
        with mock.patch.object(ai, "request_knopka_speech", return_value=b"ID3x"):
            res = json.loads(self.tools["ai_speech"]("hi", output_path=str(self.out)))
        self.assertTrue(res["success"])
        self.assertEqual(self.out.read_bytes(), b"ID3x")

    def test_existing_file_is_not_billed_or_overwritten(self):
        self.out.write_bytes(b"old")
        with mock.patch.object(ai, "request_knopka_speech") as call:
            res = json.loads(self.tools["ai_speech"]("hi", output_path=str(self.out)))
        call.assert_not_called()
        self.assertFalse(res["success"])
        self.assertEqual(self.out.read_bytes(), b"old")

    def test_ai_request_refuses_speech(self):
        res = json.loads(self.tools["ai_request"]("POST", "/v1/audio/speech", "{}"))
        self.assertIn("ai_speech", res["message"])

"""Общие помощники для тестов: FakeMcp, временные credentials, фейковый httpx."""

from __future__ import annotations

import contextlib
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aiworkers_mcp import http as _http  # noqa: E402

_ENV_DROP = (
    "AIWORKERS_API_KEY", "SURVEY_MCP_API_KEY", "TASKS_MCP_API_KEY",
    "AIWORKERS_SURVEY_API_KEY", "AIWORKERS_GROUP_ID", "TASKS_GROUP_ID",
    "AIWORKERS_STRICT_WRITES",
    "AIWORKERS_KEY_SURVEYS", "AIWORKERS_KEY_TASKS", "AIWORKERS_KEY_WORKERS",
    "AIWORKERS_KEY_TELEGRAM", "AIWORKERS_KEY_CRM", "AIWORKERS_KEY_BOOKING",
    "AIWORKERS_KEY_BOOK", "AIWORKERS_KEY_CALENDAR",
)


class FakeMcp:
    """Минимальная замена FastMCP: собирает функции инструментов по имени."""

    def __init__(self):
        self.tools = {}

    def tool(self, *args, **kwargs):
        def deco(fn):
            self.tools[fn.__name__] = fn
            return fn

        return deco

    def resource(self, *args, **kwargs):
        return lambda fn: fn


def reset_caches():
    """Сбросить состояние сессии и кэш групп, если модуль groups уже есть."""
    try:
        from aiworkers_mcp import groups
    except ImportError:
        return
    groups.reset_state()


@contextlib.contextmanager
def tmp_credentials(data=None, env=None):
    """Временный credentials.json + AIWORKERS_CREDENTIALS; реальный файл хоста не читается.

    Отдаёт путь к файлу; кэши сбрасываются до и после.
    """
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "credentials.json"
        if data is not None:
            path.write_text(json.dumps(data), encoding="utf-8")
        base = {k: v for k, v in os.environ.items() if k not in _ENV_DROP}
        base["AIWORKERS_CREDENTIALS"] = str(path)
        base.update(env or {})
        with patch.dict(os.environ, base, clear=True), \
                patch.object(_http, "DEFAULT_GROUP_ID", base.get("AIWORKERS_GROUP_ID", "")):
            reset_caches()
            try:
                yield path
            finally:
                reset_caches()


class FakeResponse:
    def __init__(self, data=None, status_code=200):
        self.status_code = status_code
        self._data = {"success": True} if data is None else data
        self.text = json.dumps(self._data)

    def json(self):
        return self._data


class FakeHttpx:
    """Подмена httpx.Client: записывает url, метод, тело и Authorization."""

    def __init__(self, responder=None):
        self.calls = []
        self.responder = responder

    def Client(self, *args, **kwargs):  # noqa: N802
        outer = self
        headers = dict(kwargs.get("headers") or {})

        class _Client:
            def __enter__(self_inner):
                return self_inner

            def __exit__(self_inner, *a):
                return False

            def request(self_inner, method, url, **kw):
                return self_inner._do(method, url, kw)

            def get(self_inner, url, **kw):
                return self_inner._do("GET", url, kw)

            def _do(self_inner, method, url, kw):
                rec = {
                    "method": method, "url": url,
                    "json": kw.get("json"), "params": kw.get("params"),
                    "auth": headers.get("Authorization", ""),
                }
                outer.calls.append(rec)
                if outer.responder:
                    out = outer.responder(rec)
                    return out if isinstance(out, FakeResponse) else FakeResponse(out)
                return FakeResponse()

        return _Client()

    def tokens(self):
        """Токены из Authorization (для сравнения по префиксу)."""
        return [c["auth"].replace("Bearer ", "") for c in self.calls]


@contextlib.contextmanager
def fake_httpx(responder=None):
    fake = FakeHttpx(responder)
    with patch.object(_http.httpx, "Client", fake.Client):
        yield fake

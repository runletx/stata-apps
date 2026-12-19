"""Test helpers: launch ``python -m stata_apps serve`` and talk to it over real stdio."""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import time
from pathlib import Path

from mcp import Client, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "tests" / "_artifacts"
ARTIFACTS.mkdir(parents=True, exist_ok=True)

SERVER_CMD = [sys.executable, "-m", "stata_apps", "serve"]
# user preferences go to a test file, never to the real %APPDATA%\stata-apps\prefs.json
PREFS_FILE = ARTIFACTS / "prefs-test.json"
SERVER_ENV = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "STATA_APPS_LOG_LEVEL": "INFO",
              "STATA_APPS_PREFS_FILE": str(PREFS_FILE),
              # no real browser, no write to the user's clients.log
              "STATA_APPS_AUTO_OPEN": "off", "STATA_APPS_CLIENT_LOG": str(ARTIFACTS / "clients.log")}


MOCK_ENV = {**SERVER_ENV, "STATA_APPS_ENGINE": "mock", "STATA_APPS_MOCK_DELAY_MS": "200"}


def engine_env(engine: str) -> dict:
    return MOCK_ENV if engine == "mock" else SERVER_ENV


@contextlib.asynccontextmanager
async def mcp_client(log_name: str, stray: list, env: dict | None = None):
    """MCP client over stdio. Transport-level exceptions (e.g. JSON parse errors) go into ``stray``."""

    async def message_handler(msg):
        if isinstance(msg, Exception):
            stray.append(repr(msg))

    params = StdioServerParameters(command=SERVER_CMD[0], args=SERVER_CMD[1:], env=env or SERVER_ENV)
    with (ARTIFACTS / f"{log_name}-server-stderr.log").open("w", encoding="utf-8") as errlog:
        async with Client(stdio_client(params, errlog=errlog), message_handler=message_handler,
                          read_timeout_seconds=300) as client:
            yield client


def text_of(res) -> str:
    return "".join(getattr(c, "text", "") for c in res.content)


async def call(client, name: str, args: dict | None = None):
    res = await client.call_tool(name, args or {})
    sc = res.structured_content or {}
    return res, sc


def pid_alive(pid: int) -> bool:
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True,
                         text=True, errors="replace").stdout
    return f'"{pid}"' in out


def wait_gone(pids, timeout: float = 15.0) -> list[int]:
    deadline = time.time() + timeout
    alive = list(pids)
    while alive and time.time() < deadline:
        alive = [p for p in alive if pid_alive(p)]
        if alive:
            time.sleep(0.3)
    return alive


# ------------------------------------------------------------ companion browser ----
class Browserish:
    """Minimal HTTP client for the companion server (stdlib only), behaving like the panel page.

    Exchanges the one-time link for the session cookie, reads the CSRF token from the page, then POSTs JSON
    with the right Origin / CSRF header. Every header can be overridden to test the security checks.
    """

    def __init__(self, url: str) -> None:
        from urllib.parse import urlsplit

        u = urlsplit(url)
        self.port = u.port
        self.link = url
        self.path_q = u.path + "?" + u.query
        self.origin = f"http://127.0.0.1:{self.port}"
        self.cookie: str | None = None
        self.cookie_name: str | None = None
        self.csrf: str | None = None

    def raw(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
        import http.client

        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        h = {"Host": f"127.0.0.1:{self.port}"}
        if body is not None:
            h["Content-Length"] = str(len(body))
        h.update(headers or {})
        c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for k, v in h.items():
            if v is not None:
                c.putheader(k, v)
        c.endheaders(body)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, data, r.getheaders()

    def exchange(self) -> tuple[int, dict]:
        st, hd, _, all_h = self.raw("GET", self.path_q)
        if st == 303:
            sc = next(v for k, v in all_h if k.lower() == "set-cookie")
            name, val = sc.split(";", 1)[0].split("=", 1)
            self.cookie_name, self.cookie = name, val
            self.set_cookie_header = sc
        return st, hd

    def page(self, **headers) -> tuple[int, str]:
        import re

        h = {"Cookie": f"{self.cookie_name}={self.cookie}"} if self.cookie else {}
        h.update(headers)
        st, _, data, _ = self.raw("GET", "/lab", headers=h)
        text = data.decode("utf-8", "replace")
        m = re.search(r'<meta name="stata-apps-csrf" content="([^"]+)"', text)
        if m:
            self.csrf = m.group(1)
        return st, text

    def api(self, op: str, args: dict | None = None, **override) -> tuple[int, dict]:
        import json as _json

        h = {"Content-Type": "application/json", "Origin": self.origin,
             "Cookie": f"{self.cookie_name}={self.cookie}" if self.cookie else None,
             "X-Stata-Apps-CSRF": self.csrf}
        h.update(override)
        path = op if op.startswith("/") else f"/api/es/{op}"
        st, _, data, _ = self.raw("POST", path, _json.dumps(args or {}).encode(), h)
        try:
            return st, _json.loads(data or b"{}")
        except ValueError:
            return st, {"raw": data.decode("utf-8", "replace")}

    def sc(self, op: str, args: dict | None = None) -> dict:
        st, body = self.api(op, args)
        assert st == 200, (op, st, body)
        assert not body.get("isError"), (op, body)
        return body["structuredContent"]

    def run_job(self, op: str, args: dict, timeout: float = 300) -> dict:
        ack = self.sc(op, args)
        deadline = time.time() + timeout
        while time.time() < deadline:
            j = self.sc("job", {"job_id": ack["job_id"], "wait_ms": 1500})
            if j["state"] not in ("queued", "running"):
                return j
        raise TimeoutError(op)

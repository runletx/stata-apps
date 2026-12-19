"""the server tells from the client's `initialize` capabilities whether it shows embedded panels (MCP Apps).

Scripted stdio clients (raw newline-delimited JSON-RPC, Mock engine, no Stata):
* declares ``io.modelcontextprotocol/ui`` with the mcp-app MIME type (Claude Desktop, Codex, Antigravity) -> panel;
* declares capabilities without it (OpenCode, CLI clients) -> a local browser link by default, with how to open it;
* declares the extension without the MIME type (cannot tell) -> panel plus "if you cannot see the panel, mode='browser'";
* an explicit ``mode`` always wins;
* the link (or the hint) is the FIRST field of structuredContent: OpenCode runs tools from code and its model sees
  only that JSON, not the text content ;
* every panel tool writes one routing line to clients.log (STATA_APPS_CLIENT_LOG here).
"""

from __future__ import annotations

import json
import re
import subprocess
import threading
from types import SimpleNamespace

import pytest

from helpers import ARTIFACTS, MOCK_ENV, SERVER_CMD
from stata_apps import client_ui

pytestmark = pytest.mark.mock
UI = "io.modelcontextprotocol/ui"
MIME = "text/html;profile=mcp-app"
APPS = {"extensions": {UI: {"mimeTypes": [MIME]}}}
NO_APPS: dict = {}
NO_MIME = {"extensions": {UI: {}}}
LINK = re.compile(r"http://127\.0\.0\.1:\d+/\S+")


class Scripted:
    """A minimal MCP client that declares exactly the capabilities it is given."""

    def __init__(self, name: str, capabilities: dict, env: dict | None = None):
        self.err = (ARTIFACTS / f"client-ui-{name}-stderr.log").open("w", encoding="utf-8")
        self.p = subprocess.Popen(SERVER_CMD, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.err,
                                  env=env or MOCK_ENV, text=True, encoding="utf-8", bufsize=1)
        self.id = 0
        self.lines: list[str] = []
        self.cv = threading.Condition()
        threading.Thread(target=self._read, daemon=True).start()
        r = self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": capabilities,
                                        "clientInfo": {"name": f"scripted-{name}", "version": "0"}})
        assert "result" in r, r
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _read(self):
        for line in self.p.stdout:
            with self.cv:
                self.lines.append(line)
                self.cv.notify_all()

    def send(self, obj):
        self.p.stdin.write(json.dumps(obj) + "\n")
        self.p.stdin.flush()

    def request(self, method, params, timeout=120):
        self.id += 1
        want = self.id
        self.send({"jsonrpc": "2.0", "id": want, "method": method, "params": params})
        with self.cv:
            while True:
                for line in self.lines:
                    m = json.loads(line)          # every stdout line must be JSON-RPC
                    if m.get("id") == want:
                        return m
                assert self.cv.wait(timeout), f"no answer to {method}"

    def tool(self, name, args):
        r = self.request("tools/call", {"name": name, "arguments": args})
        assert "result" in r, r
        res = r["result"]
        text = "".join(c.get("text", "") for c in res.get("content", []))
        assert not res.get("isError"), text
        return text, res.get("structuredContent") or {}

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(10)
        except Exception:  # noqa: BLE001
            self.p.kill()
        self.err.close()


TABLE = ("stata_table", {"kind": "regression", "estimates": ["baseline", "controls", "full"]})
ES = ("stata_event_study", {"outcome": "y", "id": "id", "time": "year", "first_treat": "g", "controls": ["x", "z"]})


def _check_link(text, sc, tool):
    assert "browser" in sc and sc["browser"]["url"].startswith("http://127.0.0.1:"), sc
    assert sc["browser"]["url"] in text
    # an instruction to the assistant comes first: open it yourself, else stata_open_panel
    assert "ACTION FOR THE ASSISTANT" in text and "built-in browser" in text and "stata_open_panel" in text
    assert "Single-use" in text and "127.0.0.1" in text and f"{tool} again with mode='browser'" in text
    # what a structuredContent-only client (OpenCode) shows its model: the instruction and the link come first
    first = next(iter(sc))
    assert first == "open_in_browser", list(sc)[:3]
    # wording: the capability line was "This client does not show embedded panels …"; it is now neutral
    assert sc["browser"]["url"] in sc["open_in_browser"] and (
        sc["open_in_browser"].startswith("ACTION FOR THE ASSISTANT")
        or re.match(r"The [^\n]+ panel is shown inside the chat by clients that support MCP Apps; this client did not "
                    r"declare that support, so the panel is also offered as a browser link\.\nACTION FOR THE ASSISTANT",
                    sc["open_in_browser"]))
    assert json.dumps(sc).index(sc["browser"]["url"]) < 900


@pytest.mark.parametrize("tool,args", [TABLE, ES], ids=["stata_table", "stata_event_study"])
def test_auto_follows_declared_capability(tool, args):
    c = Scripted("apps", APPS)
    try:
        text, sc = c.tool(tool, args)          # declared: embedded, no link
        assert "browser" not in sc and not LINK.search(text), text
        assert "open_in_browser" not in sc and "panel_hint" not in sc
        text, sc = c.tool(tool, {**args, "mode": "browser"})   # explicit mode wins
        _check_link(text, sc, tool)
        assert "did not declare that support" not in text      # wording (was "does not show embedded panels")
    finally:
        c.close()
    c = Scripted("noapps", NO_APPS)
    try:
        text, sc = c.tool(tool, args)          # not declared: a browser link by default, and why
        _check_link(text, sc, tool)
        assert "did not declare that support" in text          # wording (was "does not show embedded panels")
        text, sc = c.tool(tool, {**args, "mode": "panel"})     # explicit mode wins
        assert "browser" not in sc and not LINK.search(text), text
    finally:
        c.close()
    c = Scripted("nomime", NO_MIME)
    try:
        text, sc = c.tool(tool, args)          # cannot tell: panel plus the one-line hint
        assert "browser" not in sc and not LINK.search(text), text
        assert f"If you cannot see the panel in this chat, call {tool} again with mode='browser'" in text
        assert next(iter(sc)) == "panel_hint" and "mode='browser'" in sc["panel_hint"]
    finally:
        c.close()


def test_declared_client_table_reply_unchanged():
    """A declaring client (Claude Desktop) gets the table reply as before: no link, no hint, and the panel tools
    keep their session gate (the two-process case itself is tests/test_two_processes.py)."""
    c = Scripted("apps-gate", APPS)
    try:
        text, sc = c.tool(*TABLE)
        assert "mode='browser'" not in text and "browser" not in sc and sc["status"] == "ok"
        r = c.request("tools/call", {"name": "kit_spec", "arguments": {"session_id": "not-this-session"}})
        assert (r["result"].get("structuredContent") or {}).get("status") == "session_reset", r
    finally:
        c.close()


def test_every_panel_tool_writes_a_routing_line():
    log = ARTIFACTS / "client-ui-routing.log"
    for f in (log, log.with_name(log.name + ".1")):
        f.unlink(missing_ok=True)
    c = Scripted("routing", NO_APPS, {**MOCK_ENV, "STATA_APPS_CLIENT_LOG": str(log)})
    try:
        import ck_reference as ck

        c.tool(*TABLE)
        c.tool(*ES)
        c.tool("stata_chart", ck.CASES["fit_linear"][0])
        c.tool("stata_graph_view", {"mode": "panel"})
    finally:
        c.close()
    lines = log.read_text(encoding="utf-8").splitlines()
    for tool, want in [("stata_table", "mode=auto -> browser"), ("stata_event_study", "mode=auto -> browser"),
                       ("stata_chart", "mode=auto -> browser"), ("stata_graph_view", "mode=panel -> panel")]:
        hit = [ln for ln in lines if f"{tool}: client scripted-routing 0 declared MCP Apps=no, {want}" in ln]
        assert hit, (tool, lines)
        assert re.match(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d \[pid \d+\] ", hit[0]), hit[0]


def test_routing_log_location(monkeypatch, tmp_path):
    monkeypatch.setenv("STATA_APPS_CLIENT_LOG", str(tmp_path / "x.log"))
    assert client_ui.routing_log_path() == tmp_path / "x.log"
    monkeypatch.delenv("STATA_APPS_CLIENT_LOG")
    monkeypatch.setenv("STATA_APPS_PREFS_FILE", str(tmp_path / "p" / "prefs.json"))
    assert client_ui.routing_log_path() == tmp_path / "p" / "clients.log"
    # rotation keeps one older file
    monkeypatch.setattr(client_ui, "ROUTING_LOG_MAX", 50)
    for _ in range(5):
        client_ui._append_routing_log("stata_table: client t declared MCP Apps=no, mode=auto -> browser")
    assert (tmp_path / "p" / "clients.log").exists() and (tmp_path / "p" / "clients.log.1").exists()
    sc = client_ui.lead({"status": "ok", "spec": {}, "open_in_browser": "old"}, "open_in_browser", "new")
    assert list(sc) == ["open_in_browser", "status", "spec"] and sc["open_in_browser"] == "new"


def _env(tmp, **kw):
    return {**MOCK_ENV, "STATA_APPS_CLIENT_LOG": str(tmp / "clients.log"), "STATA_APPS_OPENER": f"record:{tmp / 'opened.txt'}",
            **kw}


def _opened(tmp) -> list[str]:
    f = tmp / "opened.txt"
    return f.read_text(encoding="utf-8").split() if f.exists() else []


def test_open_panel_tool_single_use_and_refusals(tmp_path):
    """An agent without a browser tool: stata_open_panel opens the server's own link in the default browser
    (recorded here), a used link is replaced by a fresh one, foreign links are refused."""
    from helpers import Browserish

    c = Scripted("open", NO_APPS, _env(tmp_path, STATA_APPS_AUTO_OPEN="off"))
    try:
        text, sc = c.tool(*TABLE)
        url = sc["browser"]["url"]
        assert "If the link is still unopened" not in text          # auto-open off: no promise of a fallback
        r = c.request("tools/call", {"name": "stata_open_panel", "arguments": {}})["result"]
        so = r["structuredContent"]
        assert not r.get("isError") and so["status"] == "opened" and so["fresh_link"] is False, r
        assert _opened(tmp_path) == [url]
        # the browser redeems the token; the link is single-use
        b = Browserish(url)
        status, headers = b.exchange()
        assert status == 303 and headers["location"] == "/kit?spec_id=" + sc["spec"]["id"]
        assert Browserish(url).exchange()[0] == 403
        # asked again for the used link: a fresh link for the same panel, opened
        r = c.request("tools/call", {"name": "stata_open_panel", "arguments": {"url": url}})["result"]
        so = r["structuredContent"]
        assert so["fresh_link"] is True and so["previous_state"] == "opened" and so["browser"]["url"] != url
        assert so["browser"]["url"].split("?")[0] == url.split("?")[0] and _opened(tmp_path)[-1] == so["browser"]["url"]
        assert Browserish(so["browser"]["url"]).exchange()[1]["location"] == headers["location"]
        assert next(iter(so)) == "message" and "do not open the link yourself" in so["message"]
        # never anything this server did not issue
        port = url.split(":")[2].split("/")[0]
        for bad in ["https://example.com/", f"http://127.0.0.1:{port}/kit?t=forged-token",
                    f"http://127.0.0.1:1/kit?t={url.split('t=')[1]}", f"http://localhost:{port}/kit?t={url.split('t=')[1]}",
                    "file:///C:/Windows/System32/calc.exe"]:
            r = c.request("tools/call", {"name": "stata_open_panel", "arguments": {"url": bad}})["result"]
            assert r.get("isError") and r["structuredContent"]["status"] == "refused", (bad, r)
        assert len(_opened(tmp_path)) == 2
        # the 403 page tells the user how to get a new link
        st, _, body, _ = Browserish(url).raw("GET", "/kit?t=" + url.split("t=")[1])
        assert st == 403 and b"stata_open_panel" in body
        # a link nobody opened is mentioned in the next result
        text2, sc2 = c.tool(*TABLE)
        text3, sc3 = c.tool(*TABLE)
        assert "was never opened" in text3 and "was never opened" in sc3["open_in_browser"]
    finally:
        c.close()


def test_auto_open_fallback_and_now(tmp_path):
    from helpers import Browserish

    c = Scripted("fallback", NO_APPS, _env(tmp_path, STATA_APPS_AUTO_OPEN="fallback", STATA_APPS_AUTO_OPEN_DELAY_S="1.5"))
    try:
        # nobody opens it: the server opens the default browser after the delay
        text, sc = c.tool(*TABLE)
        assert "If the link is still unopened after 1.5 seconds" in text
        u1 = sc["browser"]["url"]
        # the agent opens the next one at once (its built-in browser): the server must not open it again
        _, sc2 = c.tool(*TABLE)
        u2 = sc2["browser"]["url"]
        status, hd = Browserish(u2).exchange()
        assert status == 303 and hd["location"] == "/kit?spec_id=" + sc2["spec"]["id"]
        import time as _t
        _t.sleep(4)
        assert _opened(tmp_path) == [u1]
        assert Browserish(u1).exchange()[1]["location"] == "/kit?spec_id=" + sc["spec"]["id"]
        log = (tmp_path / "clients.log").read_text(encoding="utf-8")
        assert "not opened by the assistant within 1.5 s" in log and "link opened before the fallback" in log
    finally:
        c.close()
    (tmp_path / "now").mkdir(exist_ok=True)
    c = Scripted("now", NO_APPS, _env(tmp_path / "now", STATA_APPS_AUTO_OPEN="now"))
    try:
        text, sc = c.tool(*TABLE)
        assert "The server has just opened it" in text and "Do NOT open the link yourself" in text
        assert _opened(tmp_path / "now") == [sc["browser"]["url"]]
    finally:
        c.close()
    # a client that declares MCP Apps never triggers any opening
    (tmp_path / "apps").mkdir(exist_ok=True)
    c = Scripted("apps-noopen", APPS, _env(tmp_path / "apps", STATA_APPS_AUTO_OPEN="now"))
    try:
        _, sc = c.tool(*TABLE)
        assert "browser" not in sc and _opened(tmp_path / "apps") == []
    finally:
        c.close()


def test_auto_open_settings_unit(monkeypatch):
    for v, want in [(None, "fallback"), ("off", "off"), ("now", "now"), ("default", "now"), ("weird", "fallback"),
                    ("FALLBACK", "fallback"), ("0", "off")]:
        if v is None:
            monkeypatch.delenv("STATA_APPS_AUTO_OPEN", raising=False)
        else:
            monkeypatch.setenv("STATA_APPS_AUTO_OPEN", v)
        assert client_ui.auto_open_mode() == want, v
    monkeypatch.setenv("STATA_APPS_AUTO_OPEN_DELAY_S", "x")
    assert client_ui.auto_open_delay() == 20.0


def test_panel_support_unit():
    from mcp_types import ClientCapabilities

    ns = lambda caps: SimpleNamespace(client_capabilities=caps)  # noqa: E731
    assert client_ui.panel_support(ns(ClientCapabilities(extensions={UI: {"mimeTypes": [MIME]}}))) == "yes"
    assert client_ui.panel_support(ns(ClientCapabilities())) == "no"
    assert client_ui.panel_support(ns(ClientCapabilities(extensions={"other/ext": {}}))) == "no"
    assert client_ui.panel_support(ns(ClientCapabilities(extensions={UI: {}}))) == "unknown"
    assert client_ui.panel_support(ns(None)) == "unknown"
    assert client_ui.panel_support(object()) == "unknown"
    for mode, support, want in [("auto", "yes", "panel"), ("auto", "no", "browser"), ("auto", "unknown", "panel+hint"),
                                ("browser", "yes", "browser"), ("panel", "no", "panel"), ("panel", "unknown", "panel")]:
        caps = {"yes": ClientCapabilities(extensions={UI: {"mimeTypes": [MIME]}}), "no": ClientCapabilities(),
                "unknown": None}[support]
        assert client_ui.route(ns(caps), mode, "t") == (want, support)

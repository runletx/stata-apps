"""companion browser mode (loopback HTTP inside the MCP main process).

Run with both engines: ``mock`` (no Stata, runs in CI) and ``stata`` (real Stata 18, marker real_stata).
The security checks do not depend on the engine; the "same worker" checks need real Stata.
"""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
import threading
import time

import pytest

from helpers import (ARTIFACTS, ROOT, SERVER_CMD, Browserish, call, engine_env, mcp_client, text_of)

DATA = (ROOT / "tests" / "data").as_posix()
ROLES_MAIN = {"outcome": "y", "id": "id", "time": "year", "first_treat": "g"}
ENGINES = [pytest.param("mock", marks=pytest.mark.mock), pytest.param("stata", marks=pytest.mark.real_stata)]


def _submit_args(roles: dict, st: dict, panel: str, v: int, **spec) -> dict:
    return {**roles, "panel_id": panel, "req_version": v, "session_id": st["session_id"], "epoch": st["epoch"],
            "absorb": [roles["id"], roles["time"]], "cluster": [roles["id"]], **spec}


async def _load_main(client, engine: str) -> None:
    if engine == "stata":
        res, sc = await call(client, "stata_run", {
            "code": f'clear all\nimport delimited using "{DATA}/es_main.csv", clear asdouble'})
        assert sc["status"] == "ok", text_of(res)


async def _open_browser(client, **kw) -> dict:
    res, sc = await call(client, "stata_event_study", {**ROLES_MAIN, "controls": ["x", "z"], "mode": "browser", **kw})
    assert not res.is_error, text_of(res)
    assert "browser" in sc and sc["browser"]["url"].startswith("http://127.0.0.1:"), sc
    assert sc["browser"]["url"] in text_of(res)
    return sc


def _coefs(r: dict) -> list:
    return [(c["rel_time"], c["coef"], c["se"], c["ci_low"], c["ci_high"]) for c in r["coefficients"]]


# --------------------------------------------------------------------------------------------- security ----
@pytest.mark.parametrize("engine", ENGINES)
def test_link_cookie_and_request_checks(engine):
    log_name = f"browser-security-{engine}"

    async def scenario():
        stray: list = []
        async with mcp_client(log_name, stray, env=engine_env(engine)) as client:
            await _load_main(client, engine)
            sc = await _open_browser(client)
            url = sc["browser"]["url"]
            token = url.split("t=", 1)[1]
            b = Browserish(url)
            out = await asyncio.to_thread(_security_checks, b, url)
            # same request, through the browser path and the MCP tool: identical numbers
            st = b.sc("history")
            j = await asyncio.to_thread(b.run_job, "submit", _submit_args(ROLES_MAIN, st, "p-sec", 1, controls=["x"]))
            assert j["state"] == "done", j
            res, d = await call(client, "es_estimate", {**ROLES_MAIN, "controls": ["x"]})
            assert not res.is_error
            assert j["result"]["N"] == d["N"] and _coefs(j["result"]) == _coefs(d)
            out["http_equals_es_estimate"] = {"N": d["N"], "n_coefs": len(d["coefficients"])}
            # a second link works once as well (new token), the first one stays dead
            res2, sc2 = await call(client, "stata_event_study", {**ROLES_MAIN, "mode": "browser"})
            b2 = Browserish(sc2["browser"]["url"])
            assert b2.exchange()[0] == 303
            assert Browserish(url).exchange()[0] == 403
            # without mode, a client that does not advertise MCP Apps (this test client) also gets a link
            res3, sc3 = await call(client, "stata_event_study", {**ROLES_MAIN})
            assert "browser" in sc3, "auto mode must fall back to the browser link for clients without MCP Apps"
            out["auto_mode_without_apps"] = "link"
        assert not stray, stray
        err = (ARTIFACTS / f"{log_name}-server-stderr.log").read_text(encoding="utf-8", errors="replace")
        assert token not in err and b.cookie not in err, "credential leaked into the log"
        assert "companion browser server listening on 127.0.0.1:" in err
        out["log_has_no_credentials"] = True
        (ARTIFACTS / f"{log_name}.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")

    asyncio.run(scenario())


def _security_checks(b: Browserish, url: str) -> dict:
    out: dict = {}
    port = b.port
    # Host check before anything else (DNS rebinding): even a valid link is refused under a foreign Host
    st, _, _, _ = b.raw("GET", b.path_q, headers={"Host": f"attacker.example:{port}"})
    assert st == 403
    st, _, _, _ = b.raw("GET", b.path_q, headers={"Host": "127.0.0.1"})  # wrong port
    assert st == 403
    # the token was not consumed by the refused requests; exchange it now
    st, hd = b.exchange()
    assert st == 303 and hd["location"] == "/lab", (st, hd)
    assert "t=" not in hd["location"]
    sc = b.set_cookie_header.lower()
    assert "httponly" in sc and "samesite=lax" in sc and "path=/" in sc
    assert b.cookie_name == f"stata_apps_{port}"
    out["cookie"] = {"name": b.cookie_name, "flags": "HttpOnly; SameSite=Lax; Path=/"}
    # single use
    assert b.raw("GET", b.path_q)[0] == 403
    assert b.raw("GET", "/lab?t=not-a-token")[0] == 403
    # page: needs the cookie
    assert b.raw("GET", "/lab")[0] == 403
    st, html = b.page()
    assert st == 200 and '<meta name="stata-apps-transport" content="http">' in html and b.csrf
    st, hd, _, _ = b.raw("GET", "/lab", headers={"Cookie": f"{b.cookie_name}={b.cookie}"})
    assert "frame-ancestors 'none'" in hd["content-security-policy"] and hd["x-frame-options"] == "DENY"
    assert not any(k.startswith("access-control-") for k in hd)
    # page under a foreign Origin
    assert b.page(Origin="http://evil.example")[0] == 403
    # API: everything right -> 200
    st, body = b.api("history")
    assert st == 200 and body["structuredContent"]["open_config"]["roles"]["outcome"] == "y"
    checks = {
        "no cookie": dict(Cookie=None),
        "wrong cookie": dict(Cookie=f"{b.cookie_name}=forged"),
        "no Origin": dict(Origin=None),
        "foreign Origin": dict(Origin="http://evil.example"),
        "other port Origin": dict(Origin=f"http://127.0.0.1:{port + 1}"),
        "null Origin": dict(Origin="null"),
        "no CSRF header": {"X-Stata-Apps-CSRF": None},
        "wrong CSRF header": {"X-Stata-Apps-CSRF": "x" * 32},
        "cross-site fetch": {"Sec-Fetch-Site": "cross-site"},
        "form post": {"Content-Type": "application/x-www-form-urlencoded"},
        "foreign Host": {"Host": f"attacker.example:{port}"},
        "rebinding Host": {"Host": f"rebind.attacker.example:{port}"},
    }
    out["forbidden"] = {}
    for name, h in checks.items():
        st, body = b.api("history", **h)
        assert st == 403, (name, st, body)
        out["forbidden"][name] = st
    # no CORS: a preflight gets no Access-Control-* headers
    st, hd, _, _ = b.raw("OPTIONS", "/api/es/history", headers={
        "Origin": "http://evil.example", "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type,x-stata-apps-csrf"})
    assert st in (403, 404, 405) and not any(k.startswith("access-control-") for k in hd), (st, hd)
    out["preflight"] = st
    # there is no way to run arbitrary Stata code, even fully authenticated
    out["no_run_endpoint"] = {}
    for path in ("/api/es/stata_run", "/api/es/run", "/api/es/inspect", "/api/es/es_estimate", "/api/stata_run",
                 "/api/run", "/mcp", "/api/es/../stata_run"):
        st, body = b.api(path, {"code": "display 1"})
        assert st == 404, (path, st, body)
        out["no_run_endpoint"][path] = st
    # unknown arguments are refused (typed signature of the MCP tool), e.g. smuggling Stata code
    st, body = b.api("submit", {"outcome": "y", "id": "id", "time": "year", "first_treat": "g", "panel_id": "p-x1",
                                "req_version": 1, "session_id": "s", "epoch": 0, "code": "shell calc"})
    assert st == 400 and body["structuredContent"]["status"] == "invalid_arguments", body
    # variable names are validated (no free text / no command injection)
    st, body = b.api("submit", {"outcome": "y", "id": "id", "time": "year", "first_treat": "g", "panel_id": "p-x2",
                                "req_version": 1, "session_id": "s", "epoch": 0, "controls": ["x; shell calc"]})
    assert st == 200 and body["isError"] and body["structuredContent"]["status"] == "invalid_arguments", body
    out["validation"] = "unknown args -> 400; bad variable names -> invalid_arguments"
    return out


def test_token_expiry_and_session_limits():
    """Unit level (no server process): expired tokens and idle sessions are refused."""
    from stata_apps import browser

    srv = browser.BrowserServer(lambda: "<html><head></head></html>", {})
    srv.port = 12345
    link = srv.issue_link()
    tok = link["url"].split("t=", 1)[1]
    srv._tokens[browser._h(tok)] = time.time() - 1  # expired
    assert not srv._consume_token(tok)
    link = srv.issue_link()
    tok = link["url"].split("t=", 1)[1]
    assert srv._consume_token(tok) and not srv._consume_token(tok)
    _, sess = srv._new_session()
    sess.last -= browser.SESSION_IDLE_S + 1
    assert not srv._alive(sess, time.time())
    assert all(len(k) == 64 for k in srv._sessions), "only hashes are stored"


# -------------------------------------------------------------------------------------- two instances ----
@pytest.mark.parametrize("engine", ENGINES)
def test_two_instances_ports_and_data_are_separate(engine):
    async def scenario():
        stray: list = []
        async with mcp_client(f"browser-two-a-{engine}", stray, env=engine_env(engine)) as a, \
                mcp_client(f"browser-two-b-{engine}", stray, env=engine_env(engine)) as b:
            await _load_main(a, engine)
            if engine == "stata":
                res, sc = await call(b, "stata_run", {
                    "code": f'clear all\nimport delimited using "{DATA}/es_main.csv", clear asdouble\n'
                            "keep if id <= 150"})
                assert sc["status"] == "ok"
            else:
                await call(b, "stata_run", {"code": "mock use dgp"})
            sa = await _open_browser(a)
            roles_b = ROLES_MAIN if engine == "stata" else {**ROLES_MAIN, "time": "time"}
            res, sb = await call(b, "stata_event_study", {**roles_b, "controls": ["x"], "mode": "browser"})
            assert not res.is_error, text_of(res)
            ba, bb = Browserish(sa["browser"]["url"]), Browserish(sb["browser"]["url"])
            assert ba.port != bb.port
            for x in (ba, bb):
                assert x.exchange()[0] == 303 and x.page()[0] == 200
            ha, hb = ba.sc("history"), bb.sc("history")
            assert ha["session_id"] != hb["session_id"]
            assert ha["open_config"]["N"] == sa["N"] and hb["open_config"]["N"] == sb["N"] and sa["N"] != sb["N"]
            ja = await asyncio.to_thread(ba.run_job, "submit", _submit_args(ROLES_MAIN, ha, "p-inst-a", 1))
            jb = await asyncio.to_thread(bb.run_job, "submit", _submit_args(roles_b, hb, "p-inst-b", 1))
            assert ja["state"] == jb["state"] == "done"
            assert ja["result"]["N"] != jb["result"]["N"]
            # each estimate equals its own instance's direct es_estimate
            _, da = await call(a, "es_estimate", {**ROLES_MAIN})
            _, db = await call(b, "es_estimate", {**roles_b})
            assert ja["result"]["N"] == da["N"] and jb["result"]["N"] == db["N"]
            # cookies are per port: A's cookie (under either name) does not open B
            st, _ = bb.api("history", Cookie=f"{bb.cookie_name}={ba.cookie}")
            assert st == 403
            st, _ = bb.api("history", Cookie=f"{ba.cookie_name}={ba.cookie}")
            assert st == 403
            # A's page origin cannot call B
            st, _ = bb.api("history", Origin=ba.origin)
            assert st == 403
            (ARTIFACTS / f"browser-two-{engine}.json").write_text(json.dumps({
                "ports": [ba.port, bb.port], "sessions": [ha["session_id"], hb["session_id"]],
                "N": [ja["result"]["N"], jb["result"]["N"]]}), encoding="utf-8")
        assert not stray, stray

    asyncio.run(scenario())


# ------------------------------------------------------------------------------------- same worker ----
@pytest.mark.real_stata
def test_browser_uses_the_same_worker_as_stata_run():
    """A variable created by the AI with stata_run is usable in the browser; results == es_estimate; epoch."""

    async def scenario():
        stray: list = []
        async with mcp_client("browser-same-worker", stray) as client:
            await _load_main(client, "stata")
            res, sc = await call(client, "stata_run", {"code": "generate double xz = x + 0.5 * z"})
            assert sc["status"] == "ok"
            sc = await _open_browser(client, controls=["x", "xz"])
            b = Browserish(sc["browser"]["url"])
            b.exchange()
            b.page()
            st = b.sc("history")
            assert st["open_config"]["control_candidates"] == ["x", "xz"]
            assert st["session_id"] == sc["session_id"] and st["epoch"] == sc["epoch"]
            j = await asyncio.to_thread(b.run_job, "submit", _submit_args(ROLES_MAIN, st, "p-sw", 1, controls=["xz"]))
            assert j["state"] == "done", j
            _, d = await call(client, "es_estimate", {**ROLES_MAIN, "controls": ["xz"]})
            assert j["result"]["N"] == d["N"] and _coefs(j["result"]) == _coefs(d)
            assert "xz" in j["result"]["command"]
            # the AI changes the data: a browser request built for the old epoch is not run
            await call(client, "stata_run", {"code": "replace xz = 2 * xz"})
            j2 = await asyncio.to_thread(b.run_job, "submit", _submit_args(ROLES_MAIN, st, "p-sw", 2, controls=["xz"]))
            assert j2["state"] == "stale", j2
            st2 = b.sc("history")
            assert st2["epoch"] == st["epoch"] + 1
            j3 = await asyncio.to_thread(b.run_job, "submit", _submit_args(ROLES_MAIN, st2, "p-sw", 3, controls=["xz"]))
            assert j3["state"] == "done"
            # the browser page pushes its summary; the model reads it back
            b.sc("context", {"text": "[test summary] controls xz", "source": "browser"})
            res, s = await call(client, "stata_event_study_status")
            assert "[test summary] controls xz" in text_of(res) and s["panel_context"]["source"] == "browser"
            (ARTIFACTS / "browser-same-worker.json").write_text(json.dumps({
                "N": d["N"], "epoch_before": st["epoch"], "epoch_after": st2["epoch"],
                "stale_state": j2["state"]}), encoding="utf-8")
        assert not stray, stray

    asyncio.run(scenario())


# ------------------------------------------------------------------------------------- stdout purity ----
@pytest.mark.parametrize("engine", ENGINES)
def test_stdout_stays_pure_jsonrpc_with_browser_traffic(engine):
    """Raw stdio (no SDK): browser mode + HTTP traffic (good and refused requests) never write to stdout."""
    errlog = (ARTIFACTS / f"browser-raw-{engine}-stderr.log").open("wb")
    p = subprocess.Popen(SERVER_CMD, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errlog,
                         env=engine_env(engine), bufsize=0)
    chunks: list[bytes] = []

    def reader():
        while True:
            b = p.stdout.read(65536)
            if not b:
                return
            chunks.append(b)

    th = threading.Thread(target=reader, daemon=True)
    th.start()

    def send(obj):
        p.stdin.write((json.dumps(obj) + "\n").encode())

    def wait_for(rid, timeout=180):
        deadline = time.time() + timeout
        while time.time() < deadline:
            for line in b"".join(chunks).split(b"\n"):
                if line.strip():
                    try:
                        m = json.loads(line)
                    except ValueError:
                        continue
                    if m.get("id") == rid:
                        return m
            time.sleep(0.1)
        raise TimeoutError(rid)

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "raw", "version": "0"}}})
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        wait_for(1)
        if engine == "stata":
            send({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "stata_run", "arguments": {
                "code": f'import delimited using "{DATA}/es_main.csv", clear asdouble'}}})
            wait_for(2)
        send({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "stata_event_study", "arguments": {
            **ROLES_MAIN, "controls": ["x", "z"], "mode": "browser"}}})
        m = wait_for(3)
        url = m["result"]["structuredContent"]["browser"]["url"]
        b = Browserish(url)
        b.raw("GET", b.path_q, headers={"Host": "evil.example"})
        b.exchange()
        b.page()
        b.raw("GET", "/lab")
        st = b.sc("history")
        for v, ctl in enumerate([[], ["x"], ["z"], ["x", "z"]], start=1):
            j = b.run_job("submit", _submit_args(ROLES_MAIN, st, "p-raw", v, controls=ctl))
            assert j["state"] == "done"
        b.api("history", Origin="http://evil.example")
        b.api("/api/es/stata_run", {"code": "display 1"})
        b.api("submit", {"bogus": 1})
        send({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "stata_event_study_status",
                                                                             "arguments": {}}})
        wait_for(4)
    finally:
        p.stdin.close()
        try:
            p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            p.kill()
        th.join(5)
        errlog.close()
    raw = b"".join(chunks)
    lines = raw.split(b"\n")
    assert lines[-1] == b"", "stdout does not end with a newline"
    bad = []
    for line in lines[:-1]:
        try:
            assert json.loads(line).get("jsonrpc") == "2.0"
        except Exception:  # noqa: BLE001
            bad.append(line[:200])
    (ARTIFACTS / f"browser-raw-{engine}.json").write_text(json.dumps({
        "bytes": len(raw), "lines": len(lines) - 1, "bad": [x.decode("utf-8", "replace") for x in bad]}),
        encoding="utf-8")
    assert not bad, bad
    err = (ARTIFACTS / f"browser-raw-{engine}-stderr.log").read_bytes()
    assert re.search(rb"companion browser server listening", err)

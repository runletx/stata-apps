"""process isolation and stability over real stdio (needs local Stata)."""

from __future__ import annotations

import asyncio
import json
import subprocess
import threading
import time

import pytest

from helpers import ARTIFACTS, SERVER_CMD, SERVER_ENV, call, mcp_client, pid_alive, text_of, wait_gone

pytestmark = pytest.mark.real_stata

LONG = "forvalues i = 1/4000 {\n    display \"long output line `i' ------------------------------------------\"\n}"

# 50 commands: normal, multi-line, syntax errors, unknown commands, long output, sysuse/display/set more off.
COMMANDS: list[tuple[str, str]] = []
for k in range(5):
    COMMANDS += [
        ("ok", "set more off"),
        ("ok", f'display "hello {k}"'),
        ("ok", "sysuse auto, clear"),
        ("ok", "summarize price mpg\nregress price mpg weight"),
        ("err", "regress price mpg,, robust"),            # syntax error r(198)
        ("err", "this_is_not_a_command"),                # r(199)
        ("long", LONG),
        ("ok", 'display "中文 输出 ✓"'),                  # non-ASCII output
        ("err", "use no_such_file_here.dta, clear"),      # r(601)
        ("ok", "generate double z = price / mpg\ndrop z"),
    ]
assert len(COMMANDS) == 50


def test_fifty_runs_over_stdio():
    stray: list = []
    report = []

    async def scenario():
        async with mcp_client("isolation-fifty", stray) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            assert {"stata_run", "stata_inspect", "stata_session", "es_estimate"} <= set(tools)
            assert (tools["es_estimate"].meta or {}).get("ui", {}).get("visibility") == ["app"]
            sid0 = None
            for n, (kind, code) in enumerate(COMMANDS, 1):
                res, sc = await call(client, "stata_run", {"code": code})
                txt = text_of(res)
                report.append({"n": n, "kind": kind, "is_error": res.is_error, "rc": sc.get("rc"),
                               "epoch": sc.get("epoch"), "chars": len(txt), "truncated": sc.get("truncated")})
                assert txt.strip(), f"#{n} empty text content"
                assert sc.get("session_id"), f"#{n} no session id"
                sid0 = sid0 or sc["session_id"]
                assert sc["session_id"] == sid0, "session changed unexpectedly"
                assert sc["epoch"] == n, f"#{n} epoch {sc['epoch']}"
                if kind == "err":
                    assert res.is_error and sc["rc"] > 0 and sc["status"] == "stata_error", (n, code, sc)
                    assert f"r({sc['rc']})" in txt
                else:
                    assert not res.is_error and sc["rc"] == 0, (n, code, txt[:500])
                if kind == "long":
                    assert sc["truncated"] and sc["output_chars_total"] > 200_000
                    assert len(sc["output"]) < 25_000 and "omitted by stata-apps" in sc["output"]
                    assert "line 4000" in sc["output"]  # the tail is kept
            # still healthy, state is persistent
            res, sc = await call(client, "stata_inspect", {"what": "e"})
            assert sc["macros"]["cmd"] == "regress"
            res, sc = await call(client, "stata_inspect", {"what": "data"})
            assert sc["N"] == 74 and text_of(res).strip()

    asyncio.run(scenario())
    (ARTIFACTS / "isolation-fifty.json").write_text(json.dumps({"stray": stray, "calls": report}, indent=1), encoding="utf-8")
    assert stray == [], stray


def test_raw_stdout_is_pure_jsonrpc():
    """Bypass the SDK client: every byte on stdout must belong to a JSON-RPC message."""
    errlog = (ARTIFACTS / "isolation-raw-server-stderr.log").open("wb")
    p = subprocess.Popen(SERVER_CMD, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errlog, env=SERVER_ENV,
                         bufsize=0)
    chunks: list[bytes] = []

    def reader():
        while True:
            b = p.stdout.read1(65536) if hasattr(p.stdout, "read1") else p.stdout.read(65536)
            if not b:
                return
            chunks.append(b)

    th = threading.Thread(target=reader, daemon=True)
    th.start()

    def send(obj):
        p.stdin.write((json.dumps(obj) + "\n").encode())

    send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "raw", "version": "0"}}})
    send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    codes = ["sysuse auto, clear", 'display "x"', "set more off", "regress price mpg", "bogus_cmd", LONG,
             "list in 1/30", "describe", "regress price,,", 'noisily display "done"']
    for i, c in enumerate(codes):
        send({"jsonrpc": "2.0", "id": 10 + i, "method": "tools/call",
              "params": {"name": "stata_run", "arguments": {"code": c}}})
    send({"jsonrpc": "2.0", "id": 99, "method": "tools/call", "params": {"name": "stata_inspect", "arguments": {}}})
    want = {1, 99, *range(10, 10 + len(codes))}
    deadline = time.time() + 180
    got: set = set()
    while time.time() < deadline and not want <= got:
        time.sleep(0.3)
        got = set()
        for line in b"".join(chunks).split(b"\n"):
            if line.strip():
                try:
                    got.add(json.loads(line).get("id"))
                except ValueError:
                    pass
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
    msgs = []
    for line in lines[:-1]:
        try:
            m = json.loads(line)
            assert m.get("jsonrpc") == "2.0"
            msgs.append(m)
        except Exception:  # noqa: BLE001
            bad.append(line[:200])
    (ARTIFACTS / "isolation-raw.json").write_text(json.dumps({"bytes": len(raw), "lines": len(lines) - 1,
                                                         "bad": [b.decode("utf-8", "replace") for b in bad]}),
                                              encoding="utf-8")
    assert not bad, bad
    assert want <= {m.get("id") for m in msgs}
    # Stata's output must have gone into JSON strings, never raw onto stdout.
    assert b"StataCorp" not in b"".join(line for line in lines if not line.startswith(b"{"))


def test_kill_worker_then_reset():
    stray: list = []

    async def scenario():
        async with mcp_client("isolation-killworker", stray) as client:
            _, sc = await call(client, "stata_run", {"code": "sysuse auto, clear"})
            sid1 = sc["session_id"]
            _, st = await call(client, "stata_session", {})
            wpid, real_pid = st["worker_pid"], st["stata"]["pid"]
            assert pid_alive(real_pid)
            subprocess.run(["taskkill", "/F", "/PID", str(real_pid)], capture_output=True)
            assert wait_gone([real_pid]) == []
            # The main process still answers.
            res, st2 = await call(client, "stata_session", {})
            assert not res.is_error and st2["worker_dead_pending_reset"], st2
            assert "died" in text_of(res)
            # Next request is NOT executed; it reports the reset and a new session id.
            res, sc = await call(client, "stata_run", {"code": 'display "should not run"'})
            assert res.is_error and sc["status"] == "session_reset", sc
            assert sc["old_session_id"] == sid1 and sc["session_id"] and sc["session_id"] != sid1
            assert "SESSION RESET" in text_of(res) and "should not run" not in text_of(res)
            # The new session is usable and empty.
            res, sc = await call(client, "stata_run", {"code": "display c(N)"})
            assert not res.is_error and sc["epoch"] == 1 and sc["session_id"] != sid1
            _, d = await call(client, "stata_inspect", {"what": "data"})
            assert d["N"] == 0
            # explicit reset also changes the id
            res, r = await call(client, "stata_session", {"action": "reset"})
            assert r["old_session_id"] == sc["session_id"] and r["session_id"] != sc["session_id"]
            assert wait_gone([wpid]) == [] or not pid_alive(wpid)

    asyncio.run(scenario())
    assert stray == []


def test_kill_main_process_leaves_no_stata():
    errlog = (ARTIFACTS / "isolation-killmain-server-stderr.log").open("wb")
    p = subprocess.Popen(SERVER_CMD, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errlog, env=SERVER_ENV)

    def rpc(obj):
        p.stdin.write((json.dumps(obj) + "\n").encode())
        p.stdin.flush()
        if "id" not in obj:
            return None
        while True:
            line = p.stdout.readline()
            assert line, "server closed stdout"
            m = json.loads(line)
            if m.get("id") == obj["id"]:
                return m

    rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "raw", "version": "0"}}})
    rpc({"jsonrpc": "2.0", "method": "notifications/initialized"})
    rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
         "params": {"name": "stata_run", "arguments": {"code": "sysuse auto, clear"}}})
    st = rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
              "params": {"name": "stata_session", "arguments": {}}})["result"]["structuredContent"]
    pids = {p.pid, st["main_pid"], st["worker_pid"], st["stata"]["pid"]}
    assert st["job_object"] is True
    assert all(pid_alive(x) for x in pids)
    # Hard-kill ONLY the process we started (no /T): the Job Object must take the worker down.
    subprocess.run(["taskkill", "/F", "/PID", str(p.pid)], capture_output=True)
    left = wait_gone(pids, timeout=20)
    errlog.close()
    (ARTIFACTS / "isolation-killmain.json").write_text(json.dumps({"pids": sorted(pids), "left": left}), encoding="utf-8")
    assert left == [], f"processes survived: {left}"

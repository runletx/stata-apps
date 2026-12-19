"""Two server processes for one client.

Claude Desktop keeps two connections to each local MCP server, so it runs two ``stata-apps serve`` processes.
The model's tool calls can reach one of them and the embedded panel's tool calls the other. This test plays the
panel side: a fresh server process (no Stata session of its own) gets a panel request carrying the session id
of another process. It must not start a second Stata, and it must answer with no session id and
worker_alive=false, which the panel shows as "this panel cannot reach your Stata session".

Real engine, but Stata is never started (the request is refused before a worker would be launched).
"""

from __future__ import annotations

import asyncio

from helpers import SERVER_ENV, call, mcp_client

OTHER = {"outcome": "y", "id": "id", "time": "year", "first_treat": "g", "panel_id": "p-other",
         "req_version": 1, "session_id": "0123456789ab", "epoch": 1}


async def _scenario():
    stray: list = []
    async with mcp_client("two-processes", stray, SERVER_ENV) as c:
        _, ack = await call(c, "es_submit", OTHER)
        assert ack["status"] == "ok", ack
        for _ in range(40):
            _, job = await call(c, "es_job", {"job_id": ack["job_id"], "wait_ms": 1500})
            if job["state"] not in ("queued", "running"):
                break
        _, st = await call(c, "stata_session", {})
    assert not stray, stray
    return job, st


def test_panel_request_reaching_a_process_without_session():
    job, st = asyncio.run(_scenario())
    assert job["state"] == "session_reset", job
    assert job["session_id"] is None and job["worker_alive"] is False, job
    # no second Stata was started in this process
    assert st.get("worker_started") is False, st

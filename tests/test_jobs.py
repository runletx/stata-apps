"""JobManager without Stata: Latest-Wins on the server, stale / reset classification, history, baseline."""

from __future__ import annotations

import asyncio

from stata_apps.jobs import JobManager
from stata_apps.session import SessionReset, StaleRequest


class FakeSession:
    def __init__(self) -> None:
        self.session_id = "s1"
        self.epoch = 3
        self.calls: list[dict] = []
        self.gate = asyncio.Event()
        self.dead = False

    def alive(self) -> bool:
        return not self.dead

    async def call(self, op, args, *, timeout=None, bump_epoch=False, expect=None):
        self.calls.append(dict(args))
        await self.gate.wait()
        sid, ep = expect
        if self.dead:
            raise StaleRequest(sid, ep, self.session_id, self.epoch)
        if sid != self.session_id or ep != self.epoch:
            raise StaleRequest(sid, ep, self.session_id, self.epoch)
        return {"N": 10, "spec": {}, "sample": {"hash": "h"}, "identification": {"status": "identified"},
                "controls_seen": args.get("controls"), "reghdfe_output": "x"}, self.session_id, self.epoch


ARGS = {"outcome": "y", "id": "id", "time": "t", "first_treat": "g", "treat": None, "controls": [],
        "absorb": None, "cluster": None, "lead_min": -5, "lag_max": 5, "base": -1, "endpoints": "bin"}


def run(coro):
    return asyncio.run(coro)


def test_latest_wins_and_history():
    async def go():
        s = FakeSession()
        jm = JobManager(s)
        jobs = [jm.submit("estimate", "p1", 1, {**ARGS, "controls": ["c1"]}, "s1", 3)]
        await asyncio.sleep(0.05)  # job 1 reaches Stata
        jobs += [jm.submit("estimate", "p1", v, {**ARGS, "controls": [f"c{v}"]}, "s1", 3) for v in range(2, 6)]
        await asyncio.sleep(0.05)
        # the first job is already in Stata; jobs 2-4 were superseded before running; 5 waits
        assert [j.state for j in jobs] == ["running", "superseded", "superseded", "superseded", "queued"]
        s.gate.set()
        for j in jobs:
            await jm.wait(j.job_id, 2000)
        assert [j.state for j in jobs] == ["done", "superseded", "superseded", "superseded", "done"]
        assert jobs[0].superseded_by == jobs[4].job_id  # finished, but flagged: not the latest
        assert len(s.calls) == 2 and s.calls[-1]["controls"] == ["c5"]
        hist = jm.get_history()
        assert [h["job_id"] for h in hist] == [jobs[4].job_id]  # superseded results are not history
        assert "reghdfe_output" not in jobs[4].result
        # out-of-order arrival of an older version
        late = jm.submit("estimate", "p1", 3, dict(ARGS), "s1", 3)
        assert late.state == "superseded"
        # other panels are independent
        other = jm.submit("estimate", "p2", 1, dict(ARGS), "s1", 3)
        await jm.wait(other.job_id, 2000)
        assert other.state == "done"
        # baseline
        bl = jm.pin(jobs[4].job_id)
        assert bl["epoch"] == 3 and jm.get_baseline()["job_id"] == jobs[4].job_id
        nxt = jm.submit("estimate", "p1", 9, dict(ARGS), "s1", 3)
        await jm.wait(nxt.job_id, 2000)
        assert s.calls[-1]["compare_to"][0] == jobs[4].job_id
        jm.opened({"roles": {}})
        assert jm.get_baseline() is None

    run(go())


def test_stale_and_reset():
    async def go():
        s = FakeSession()
        s.gate.set()
        jm = JobManager(s)
        j = jm.submit("estimate", "p1", 1, dict(ARGS), "s1", 2)  # old epoch
        await jm.wait(j.job_id, 2000)
        assert j.state == "stale"
        j = jm.submit("estimate", "p1", 2, dict(ARGS), "s0", 3)  # old session id
        await jm.wait(j.job_id, 2000)
        assert j.state == "session_reset"
        s.dead = True
        j = jm.submit("estimate", "p1", 3, dict(ARGS), "s1", 3)  # worker died, id not renewed yet
        await jm.wait(j.job_id, 2000)
        assert j.state == "session_reset"

        async def boom(*a, **k):
            raise SessionReset("worker crashed", "s1", "s2")

        s.call = boom
        j = jm.submit("estimate", "p1", 4, dict(ARGS), "s1", 3)
        await jm.wait(j.job_id, 2000)
        assert j.state == "session_reset" and j.error["session_id"] == "s2"

    run(go())

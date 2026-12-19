"""Asynchronous estimation jobs for the Event Study Lab panel (main process).

The panel never waits on a long tool call: it submits a job, gets a ``job_id``
back immediately, and polls ``es_job`` (with a short server-side wait). Rules:

* **Serial**: jobs run one after another through the session's serial queue;
  AI commands (``stata_run`` ...) are never dropped and interleave normally.
* **Latest-Wins per panel**: each request carries ``panel_id`` and a
  monotonically increasing ``req_version``. A newer submit supersedes every
  older job of the same panel that has not started yet (it is never run). A
  request that arrives with a version not newer than the latest one is
  superseded on arrival. A job that is already running cannot be interrupted
  (Stata has no reliable interrupt); its result is kept but flagged.
* **Session / epoch**: each request carries the ``session_id`` and data
  ``epoch`` it was built for; they are checked when the job reaches the head of
  the queue (``StataSession.call(expect=...)``). A different session id means
  the worker was restarted: the job ends as ``session_reset``. A different
  epoch means the data changed: ``stale``.
* **History**: every finished, non-superseded estimate is appended to a
  linear, in-memory spec history of the current session; one entry can be
  pinned as the baseline. Both are dropped when the session id changes.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import os
import time
import uuid
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from typing import Any

from .config import DEFAULT_TIMEOUT_S
from .session import SessionReset, StaleRequest, StataSession, WorkerError

log = logging.getLogger("stata_apps.jobs")

MAX_JOBS = 200
MAX_WAIT_MS = 5000
SPEC_KEYS = ("controls", "absorb", "cluster", "lead_min", "lag_max", "base", "endpoints")
ROLE_KEYS = ("outcome", "id", "time", "first_treat", "treat")

TERMINAL = {"done", "error", "stale", "superseded", "session_reset"}


@dataclass
class Job:
    job_id: str
    kind: str                      # "estimate" | "fixed"
    panel_id: str
    req_version: int
    args: dict
    expect: tuple[str | None, int | None]
    spec: dict = field(default_factory=dict)
    open_id: str | None = None     # which opened Event Study Lab sent it (re-mounted panels restore by it)
    state: str = "queued"
    result: dict | None = None
    error: dict | None = None
    created: float = field(default_factory=time.time)
    started: float | None = None
    finished: float | None = None
    session_id: str | None = None
    epoch: int | None = None
    superseded_by: str | None = None
    history_seq: int | None = None
    done: asyncio.Event = field(default_factory=asyncio.Event)

    def public(self, with_result: bool = True) -> dict:
        out = {"job_id": self.job_id, "kind": self.kind, "state": self.state, "panel_id": self.panel_id,
               "req_version": self.req_version, "request_session_id": self.expect[0],
               "request_epoch": self.expect[1], "spec": self.spec, "superseded_by": self.superseded_by,
               "history_seq": self.history_seq, "open_id": self.open_id,
               "queued_ms": _ms(self.created, self.started), "run_ms": _ms(self.started, self.finished)}
        if self.error:
            out["error"] = self.error
        if with_result and self.result is not None:
            out["result"] = self.result
        return out


def _ms(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else round((b - a) * 1000, 1)


def spec_of(args: dict) -> dict:
    return {k: args.get(k) for k in SPEC_KEYS}


class JobManager:
    def __init__(self, session: StataSession) -> None:
        self.session = session
        self.jobs: OrderedDict[str, Job] = OrderedDict()
        self.latest: dict[str, tuple[int, str]] = {}
        self._lock: asyncio.Lock | None = None
        self._tasks: set[asyncio.Task] = set()
        self._seq = itertools.count(1)
        self.counters: Counter = Counter()
        # per session id
        self.history: dict[str, list[dict]] = {}
        self.baseline: dict[str, dict] = {}
        self.open_config: dict | None = None
        self.panel_context: dict | None = None  # last summary pushed by a panel (browser or MCP Apps)

    # ------------------------------------------------------------ submit ----
    def submit(self, kind: str, panel_id: str, req_version: int, args: dict,
               session_id: str | None, epoch: int | None, spec: dict | None = None,
               open_id: str | None = None) -> Job:
        self.counters[f"submit_{kind}"] += 1
        job = Job(job_id=uuid.uuid4().hex[:12], kind=kind, panel_id=panel_id, req_version=int(req_version),
                  args=args, expect=(session_id, epoch), spec=spec or spec_of(args), open_id=open_id)
        self._remember(job)
        prev = self.latest.get(panel_id)
        if prev is not None and job.req_version <= prev[0]:
            self._finish(job, "superseded")
            job.superseded_by = prev[1]
            return job
        self.latest[panel_id] = (job.req_version, job.job_id)
        for other in self.jobs.values():
            if other.panel_id == panel_id and other is not job and other.state == "queued":
                other.superseded_by = job.job_id
                self._finish(other, "superseded")
        args.setdefault("sample_token", job.job_id)
        task = asyncio.get_running_loop().create_task(self._run(job))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job

    def _remember(self, job: Job) -> None:
        self.jobs[job.job_id] = job
        while len(self.jobs) > MAX_JOBS:
            old_id, old = next(iter(self.jobs.items()))
            if old.state not in TERMINAL:
                break
            self.jobs.pop(old_id)

    def _finish(self, job: Job, state: str) -> None:
        job.state = state
        job.finished = time.time()
        self.counters[f"job_{state}"] += 1
        job.done.set()

    # --------------------------------------------------------------- run ----
    async def _run(self, job: Job) -> None:
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            if job.state != "queued":
                return
            if self.latest.get(job.panel_id, (None, None))[1] != job.job_id:
                self._finish(job, "superseded")
                return
            job.state = "running"
            job.started = time.time()
            self.counters["stata_runs"] += 1
            op = "es_estimate" if job.kind == "estimate" else "es_fixed_sample"
            # sample-change messages: compare with the pinned baseline and the previous result
            refs = []
            bl = self.get_baseline()
            if bl and bl.get("epoch") == job.expect[1]:  # only samples of the same data are comparable
                refs.append(bl["job_id"])
            hist = self.get_history()
            if job.open_id is not None:  # "previous" = previous result of the same opened lab
                hist = [h for h in hist if h.get("open_id") == job.open_id]
            if hist:
                refs.append(hist[-1]["job_id"])
            job.args["compare_to"] = list(dict.fromkeys(refs))
            if os.environ.get("STATA_APPS_TEST_SAMPLE_KEYS") == "1":  # tests only: e(sample) by unit+time in result
                job.args["_export_sample_keys"] = True
            try:
                res, sid, ep = await self.session.call(op, job.args, timeout=float(DEFAULT_TIMEOUT_S),
                                                       expect=job.expect)
            except StaleRequest as exc:
                job.session_id, job.epoch = exc.sid, exc.epoch
                # a different session id, or the worker of this session died: the session is gone
                if (exc.req_sid is not None and exc.req_sid != exc.sid) or not self.session.alive():
                    job.error = {"kind": "session_reset", "message": str(exc), "old_session_id": exc.req_sid,
                                 "session_id": exc.sid}
                    self._finish(job, "session_reset")
                else:
                    job.error = {"kind": "stale", "message": str(exc), "epoch": exc.epoch}
                    self._finish(job, "stale")
                return
            except SessionReset as exc:
                job.error = {"kind": "session_reset", "message": str(exc), "old_session_id": exc.old_session,
                             "session_id": exc.new_session}
                self._finish(job, "session_reset")
                return
            except WorkerError as exc:
                job.error = {"kind": exc.kind, "message": str(exc)}
                self._finish(job, "error")
                return
            except Exception as exc:  # noqa: BLE001
                log.exception("job %s failed", job.job_id)
                job.error = {"kind": type(exc).__name__, "message": str(exc)}
                self._finish(job, "error")
                return
            res.pop("reghdfe_output", None)
            job.result = res
            job.session_id, job.epoch = sid, ep
            if self.latest.get(job.panel_id, (None, None))[1] != job.job_id:
                job.superseded_by = self.latest[job.panel_id][1]
            self._add_history(job)
            self._finish(job, "done")

    # ----------------------------------------------------------- status ----
    async def wait(self, job_id: str, wait_ms: int) -> Job | None:
        self.counters["status"] += 1
        job = self.jobs.get(job_id)
        if job is None:
            return None
        if job.state not in TERMINAL and wait_ms > 0:
            try:
                await asyncio.wait_for(job.done.wait(), timeout=min(wait_ms, MAX_WAIT_MS) / 1000)
            except asyncio.TimeoutError:
                pass
        return job

    # ---------------------------------------------------------- history ----
    def _sid(self) -> str | None:
        return self.session.session_id

    def _prune(self) -> None:
        sid = self._sid()
        for d in (self.history, self.baseline):
            for k in [k for k in d if k != sid]:
                d.pop(k)

    def _add_history(self, job: Job) -> None:
        if job.superseded_by is not None:
            return
        self._prune()
        res = job.result or {}
        main = res if job.kind == "estimate" else (res.get("specs") or [{}])[-1]
        pt = main.get("pretrend_test") or {}
        entry = {
            "seq": next(self._seq), "job_id": job.job_id, "kind": job.kind, "at": time.strftime("%H:%M:%S"),
            "epoch": job.epoch,
            "spec": job.spec,
            "roles": {k: job.args.get(k) for k in ROLE_KEYS},
            "open_id": job.open_id, "allow_underidentified": bool(job.args.get("allow_underidentified")),
            "N": main.get("N"), "N_clust": main.get("N_clust"),
            "pretrend_p": pt.get("p"), "identification": (main.get("identification") or {}).get("status"),
            "withheld": main.get("withheld"),
            "sample_hash": (res.get("sample") or {}).get("hash"),
        }
        job.history_seq = entry["seq"]
        self.history.setdefault(job.session_id or "", []).append(entry)

    def pin(self, job_id: str) -> dict:
        self._prune()
        job = self.jobs.get(job_id)
        if job is None or job.state != "done" or job.kind != "estimate":
            raise ValueError("only a finished single-spec estimate can be pinned as the baseline")
        if job.session_id != self._sid():
            raise ValueError("this result belongs to an older session; the session was reset")
        if (job.result or {}).get("withheld") or (job.result or {}).get("exploratory"):
            raise ValueError("an under-identified result cannot be the baseline")
        entry = next((e for e in self.history.get(job.session_id or "", []) if e["job_id"] == job_id), None)
        bl = {"job_id": job_id, "entry": entry, "spec": job.spec, "args": dict(job.args), "epoch": job.epoch,
              "result": job.result, "pinned_at": time.strftime("%H:%M:%S")}
        self.baseline[job.session_id or ""] = bl
        self.counters["pin"] += 1
        return bl

    def opened(self, cfg: dict) -> None:
        """A new Event Study Lab was opened (possibly on other data): a pinned baseline no longer applies."""
        self.open_config = cfg
        self.panel_context = None
        self.unpin()

    def unpin(self) -> None:
        self.baseline.pop(self._sid() or "", None)

    def get_baseline(self) -> dict | None:
        self._prune()
        return self.baseline.get(self._sid() or "")

    def get_history(self) -> list[dict]:
        self._prune()
        return list(self.history.get(self._sid() or "", []))

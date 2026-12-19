"""Main-process side of the Stata worker: spawn, IPC, health, session id, epoch.

The main process never imports PyStata. One ``StataSession`` owns at most one
worker process at a time. All requests go through a single-thread executor,
i.e. a serial FIFO queue: AI commands are never dropped or reordered.

Session semantics
-----------------
* ``session_id`` is a fresh random id each time a worker is started.
* ``epoch`` starts at 0 for a new session and is incremented by every
  ``stata_run`` (successful or not, including timeouts).
* If the worker dies (crash, kill, timeout), the next request is NOT executed:
  it returns a ``SessionReset`` error naming the old and new session ids, and
  a new worker is started. Stata state (data, e(), frames ...) is lost.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import os
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from multiprocessing import Pipe
from typing import Any

from .jobobject import KillOnCloseJob

log = logging.getLogger("stata_apps.session")

INIT_TIMEOUT_S = 120


class WorkerError(Exception):
    """The worker reported an error for this request (Stata state intact)."""

    def __init__(self, message: str, kind: str = "error", detail: Any = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.detail = detail


class StaleRequest(Exception):
    """The request was built for an older (session id, epoch); it was not executed."""

    def __init__(self, req_sid, req_epoch, sid, epoch) -> None:
        super().__init__(f"stale request: built for session {req_sid} epoch {req_epoch}, "
                         f"current is session {sid} epoch {epoch}")
        self.req_sid, self.req_epoch, self.sid, self.epoch = req_sid, req_epoch, sid, epoch


class SessionReset(Exception):
    """The worker died; the request was not executed and the session was reset."""

    def __init__(self, message: str, old_session: str | None, new_session: str | None) -> None:
        super().__init__(message)
        self.old_session = old_session
        self.new_session = new_session


@dataclass
class _Worker:
    proc: subprocess.Popen
    conn: Any
    session_id: str
    started_at: float
    info: dict = field(default_factory=dict)


class StataSession:
    def __init__(self) -> None:
        self._job = KillOnCloseJob() if sys.platform == "win32" else None
        self._exec = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="stata-ipc")
        self._w: _Worker | None = None
        self._lock = threading.Lock()
        self._next_id = 1
        self.epoch = 0
        self.resets = 0
        self.last_reset_reason: str | None = None
        self.requests = 0

    # ---------------------------------------------------------- public ----
    @property
    def session_id(self) -> str | None:
        return self._w.session_id if self._w else None

    @property
    def worker_pid(self) -> int | None:
        return self._w.proc.pid if self._w else None

    def alive(self) -> bool:
        return self._w is not None and self._w.proc.poll() is None

    async def call(self, op: str, args: dict | None = None, *, timeout: float | None = None,
                   bump_epoch: bool = False, expect: tuple[str | None, int | None] | None = None,
                   ) -> tuple[dict, str, int]:
        """Run one op on the worker. Returns (result, session_id, epoch).

        ``expect=(session_id, epoch)``: checked when the request reaches the head
        of the serial queue (not when it is submitted); a mismatch raises
        StaleRequest and the op is not run. ``None`` members are not checked.
        """
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._exec, self._call_sync, op, args or {}, timeout, bump_epoch, expect)

    async def status(self) -> dict:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._exec, self._status_sync)

    async def restart(self, reason: str) -> dict:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._exec, self._restart_sync, reason)

    def shutdown(self) -> None:
        self._kill_worker()

    # ----------------------------------------------------- serial-queue ----
    def _status_sync(self) -> dict:
        dead = self._w is not None and self._w.proc.poll() is not None
        return {
            "session_id": self.session_id,
            "epoch": self.epoch,
            "worker_started": self._w is not None,
            "worker_alive": self.alive(),
            "worker_dead_pending_reset": dead,
            "worker_pid": self.worker_pid,
            "worker_exit_code": self._w.proc.poll() if dead else None,
            "resets": self.resets,
            "last_reset_reason": self.last_reset_reason,
            "requests": self.requests,
            "stata": dict(self._w.info) if self._w else None,
            "main_pid": os.getpid(),
            "job_object": bool(self._job and self._job.handle),
        }

    def _restart_sync(self, reason: str) -> dict:
        old = self.session_id
        self._kill_worker()
        self._start_worker()
        self.resets += 1
        self.last_reset_reason = reason
        return {"old_session_id": old, "session_id": self.session_id, "epoch": self.epoch}

    def _call_sync(self, op: str, args: dict, timeout: float | None, bump_epoch: bool,
                   expect: tuple[str | None, int | None] | None = None) -> tuple[dict, str, int]:
        self.requests += 1
        if expect is not None:
            req_sid, req_epoch = expect
            dead = self._w is not None and self._w.proc.poll() is not None
            if ((req_sid is not None and (req_sid != self.session_id or dead))
                    or (req_epoch is not None and req_epoch != self.epoch)):
                raise StaleRequest(req_sid, req_epoch, self.session_id, self.epoch)
        if self._w is not None and self._w.proc.poll() is not None:
            code = self._w.proc.returncode
            self._reset_after_death(f"Stata worker exited unexpectedly (exit code {code})")
        if self._w is None:
            self._start_worker()
        w = self._w
        assert w is not None
        rid = self._next_id
        self._next_id += 1
        if bump_epoch:
            # Count the attempt even if it fails or times out: the data may have changed.
            self.epoch += 1
        epoch = self.epoch
        try:
            w.conn.send({"id": rid, "op": op, "args": args, "epoch": epoch})
            reply = self._recv(w, timeout)
        except TimeoutError:
            self._reset_after_death(f"request timed out after {timeout:.0f}s; Stata worker was killed", already_reported=False)
            raise SessionReset(
                f"Stata did not finish within {timeout:.0f}s, so the worker was killed and the session was reset. "
                f"All data, variables, frames and stored results are lost. New session id: {self.session_id}.",
                w.session_id, self.session_id) from None
        except (EOFError, OSError, BrokenPipeError):
            code = w.proc.wait(timeout=5) if w.proc.poll() is None else w.proc.returncode
            self._reset_after_death(f"Stata worker died during the request (exit code {code})", already_reported=False)
            raise SessionReset(
                f"The Stata worker crashed while running this request (exit code {code}). The session was reset: "
                f"all data, variables, frames and stored results are lost. New session id: {self.session_id}.",
                w.session_id, self.session_id) from None
        if reply.get("id") != rid:
            raise WorkerError(f"IPC desync: expected reply {rid}, got {reply.get('id')}", "protocol")
        if not reply.get("ok"):
            raise WorkerError(reply.get("error", "unknown worker error"), reply.get("kind", "error"), reply.get("detail"))
        return reply["result"], w.session_id, epoch

    # -------------------------------------------------------- internals ----
    def _reset_after_death(self, reason: str, already_reported: bool = True) -> None:
        old = self.session_id
        log.warning("session %s reset: %s", old, reason)
        self._kill_worker()
        self.resets += 1
        self.last_reset_reason = reason
        self._start_worker()
        if already_reported:
            raise SessionReset(
                f"The Stata session was reset because the previous worker died ({reason}). "
                f"This request was NOT executed. All data, variables, frames and stored results from session "
                f"{old} are lost; reload your data. New session id: {self.session_id} (epoch 0).",
                old, self.session_id)

    def _recv(self, w: _Worker, timeout: float | None) -> dict:
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            wait = 0.5 if deadline is None else max(0.0, min(0.5, deadline - time.monotonic()))
            if w.conn.poll(wait):
                return w.conn.recv()
            if w.proc.poll() is not None:
                # Drain anything already written before raising.
                if w.conn.poll(0):
                    return w.conn.recv()
                raise EOFError("worker exited")
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError

    def _start_worker(self) -> None:
        parent, child = Pipe(duplex=True)
        child_handle = child.fileno()
        os.set_handle_inheritable(child_handle, True)
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
        si = subprocess.STARTUPINFO()
        si.lpAttributeList = {"handle_list": [child_handle]}
        creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        # stdout AND stderr of the worker go to our stderr: never to the MCP stdout.
        proc = subprocess.Popen(
            [sys.executable, "-m", "stata_apps.worker", str(child_handle)],
            stdin=subprocess.DEVNULL, stdout=sys.stderr.fileno() if _has_fd(sys.stderr) else subprocess.DEVNULL,
            stderr=subprocess.STDOUT, env=env, close_fds=True, startupinfo=si, creationflags=creationflags,
        )
        child.close()
        if self._job is not None:
            self._job.assign(proc._handle)  # type: ignore[attr-defined]
        session_id = uuid.uuid4().hex[:12]
        w = _Worker(proc=proc, conn=parent, session_id=session_id, started_at=time.time())
        try:
            hello = self._recv(w, INIT_TIMEOUT_S)
        except (TimeoutError, EOFError, OSError) as exc:
            with _suppress():
                proc.kill()
            raise WorkerError(f"Stata worker failed to start: {type(exc).__name__}", "init") from None
        if not hello.get("ok"):
            with _suppress():
                proc.kill()
            raise WorkerError(hello.get("error", "Stata init failed"), "init")
        w.info = hello["result"]
        self._w = w
        self.epoch = 0
        log.info("worker pid %d started, session %s, stata %s", proc.pid, session_id, w.info.get("stata_version"))

    def _kill_worker(self) -> None:
        w, self._w = self._w, None
        if w is None:
            return
        with _suppress():
            w.conn.close()
        if w.proc.poll() is None:
            with _suppress():
                w.proc.kill()
            with _suppress():
                w.proc.wait(timeout=10)


class _suppress:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return True


def _has_fd(stream) -> bool:
    try:
        stream.fileno()
        return True
    except (AttributeError, OSError, ValueError):
        return False

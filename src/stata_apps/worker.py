"""Stata worker subprocess: the only process that imports PyStata / SFI.

Started by the main process as ``python -m stata_apps.worker <pipe-handle>``.
It talks to the main process over a private duplex pipe (multiprocessing
PipeConnection whose handle is inherited). Messages are dicts:

    request : {"id": int, "op": str, "args": dict}
    response: {"id": int, "ok": bool, "result": dict} | {"id", "ok": False, "error": str, "kind": str}

Isolation of output:
  * the worker's stdout/stderr are wired by the parent to the parent's stderr
    (never the MCP stdout);
  * additionally, at start-up we point fd 1 and the Win32 STD_OUTPUT_HANDLE at
    fd 2, and set sys.stdout = sys.stderr, so nothing can reach the original
    fd 1 whatever the parent wired it to;
  * Stata output for each request is captured into a bounded buffer.

The worker is single-threaded: Stata is initialised and used on the main
thread only, and requests are handled strictly one at a time.
"""

from __future__ import annotations

import contextlib
import io
import logging
import os
import re
import sys
import time
import traceback
from typing import Any

from .config import find_stata, setup_logging

log = logging.getLogger("stata_apps.worker")


def _isolate_stdout() -> None:
    sys.stdout.flush()
    os.dup2(2, 1)
    if sys.platform == "win32":
        import ctypes
        import msvcrt

        ctypes.windll.kernel32.SetStdHandle(-11, msvcrt.get_osfhandle(2))
    sys.stdout = sys.stderr


class BoundedBuffer(io.TextIOBase):
    """Keeps the first ``head`` and last ``tail`` characters of what is written.

    With ``spill_path``, the complete output is also written to that file as soon as it exceeds the
    limit (nothing is written for short outputs), so the full text can be read back page by page.
    """

    def __init__(self, limit: int, spill_path: str | None = None) -> None:
        self.head_limit = max(limit * 2 // 5, 0)
        self.tail_limit = max(limit - self.head_limit, 0)
        self.head: list[str] = []
        self.head_len = 0
        self.tail = ""
        self.total = 0
        self.limit = limit
        self.spill_path = spill_path
        self._pending: list[str] | None = [] if spill_path else None
        self._fh = None
        self.spilled = False

    def writable(self) -> bool:
        return True

    def write(self, s: str) -> int:
        n = len(s)
        self.total += n
        if self._pending is not None:
            self._pending.append(s)
            if self.total > self.limit:
                try:
                    self._fh = open(self.spill_path, "w", encoding="utf-8", newline="\n")  # noqa: SIM115
                    self._fh.write("".join(self._pending))
                    self.spilled = True
                except OSError:
                    self._fh = None
                self._pending = None
        elif self._fh is not None:
            self._fh.write(s)
        if self.head_len < self.head_limit:
            take = s[: self.head_limit - self.head_len]
            self.head.append(take)
            self.head_len += len(take)
            s = s[len(take):]
        if s and self.tail_limit:
            self.tail = (self.tail + s)[-self.tail_limit:]
        return n

    def close_spill(self) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None

    def render(self) -> tuple[str, bool]:
        self.close_spill()
        head = "".join(self.head)
        truncated = self.total > self.head_len + len(self.tail)
        if not truncated:
            return head + self.tail, False
        omitted = self.total - self.head_len - len(self.tail)
        return f"{head}\n\n... [{omitted} characters of output omitted by stata-apps] ...\n\n{self.tail}", True


_RC_RE = re.compile(r"r\((\d+)\);")


def _decode_msg(msg: str) -> str:
    """pystata sometimes puts the repr of a bytes object in the SystemError (``b'\n. cmd\n...'``)."""
    m = msg.strip()
    if len(m) > 3 and m[0] == "b" and m[1] in "'\"" and m[-1] == m[1]:
        import ast

        try:
            return ast.literal_eval(m).decode("utf-8", "replace")
        except (ValueError, SyntaxError, UnicodeDecodeError):
            return msg
    return msg


class StataWorker:
    def __init__(self) -> None:
        self.versions: dict[str, dict] = {}
        self.stata = None
        self.info: dict[str, Any] = {}

    # ------------------------------------------------------------- init ----
    def init(self) -> dict[str, Any]:
        loc = find_stata()
        if loc.path is None or loc.edition is None:
            raise RuntimeError("; ".join(loc.problems) or "Stata not found")
        t0 = time.perf_counter()
        with contextlib.redirect_stdout(io.StringIO()) as banner:
            sys.path.insert(0, str(loc.path / "utilities"))
            import stata_setup  # type: ignore[import-not-found]

            stata_setup.config(str(loc.path), loc.edition, splash=False)
            from pystata import config as pconfig  # type: ignore[import-not-found]
            from pystata import stata  # type: ignore[import-not-found]

            with contextlib.suppress(Exception):
                pconfig.set_graph_show(False)
            # Synchronous output (perm=False: the user's saved preference is not touched). In the default
            # streaming mode pystata prints from a background thread that swaps sys.stdout back and forth,
            # which races with our redirect: about 1 call in 300 came back with *empty* output.
            pconfig.set_streaming_output_mode("off")
        self.stata = stata
        from sfi import SFIToolkit  # type: ignore[import-not-found]

        self.info = {
            "stata_dir": str(loc.path),
            "edition": loc.edition,
            "stata_version": SFIToolkit.macroExpand("`c(stata_version)'"),
            "born_date": SFIToolkit.macroExpand("`c(born_date)'"),
            "init_seconds": round(time.perf_counter() - t0, 3),
            "pid": os.getpid(),
            "python": sys.version.split()[0],
        }
        log.info("Stata ready: %s (%s chars of banner suppressed)", self.info, len(banner.getvalue()))
        return self.info

    # ------------------------------------------------------- primitives ----
    def run_capture(self, code: str, *, echo: bool = True, limit: int = 20000,
                    spill_path: str | None = None) -> dict[str, Any]:
        """Run Stata code; capture (bounded) output; never raise on Stata errors."""
        buf = BoundedBuffer(limit, spill_path)
        t0 = time.perf_counter()
        rc = 0
        err = None
        try:
            with contextlib.redirect_stdout(buf):
                self.stata.run(code, echo=echo)
        except SystemError as exc:  # pystata reports Stata errors as SystemError
            msg = _decode_msg(str(exc))
            buf.write(msg if msg.endswith("\n") else msg + "\n")
            codes = _RC_RE.findall(msg)
            rc = int(codes[-1]) if codes else 1
            lines = [ln for ln in msg.strip().splitlines() if ln.strip() and not _RC_RE.fullmatch(ln.strip())]
            err = lines[-1] if lines else msg.strip()
        except KeyboardInterrupt:
            rc, err = 1, "interrupted"
        output, truncated = buf.render()
        return {
            "rc": rc,
            "error": err,
            "output": output,
            "truncated": truncated,
            "output_chars_total": buf.total,
            "full_output_path": spill_path if buf.spilled else None,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    def q(self, code: str) -> None:
        """Run internal Stata code quietly; raise RuntimeError on failure."""
        r = self.run_capture(code, echo=False, limit=4000)
        if r["rc"]:
            raise StataCommandError(r["rc"], r["error"] or "", code)

    # --------------------------------------------------------------- ops ----
    def op_ping(self, args: dict) -> dict:
        return {"pid": os.getpid()}

    def op_info(self, args: dict) -> dict:
        return self.info

    def op_run(self, args: dict) -> dict:
        from . import core_ops

        return core_ops.run(self, args)

    def op_inspect(self, args: dict) -> dict:
        from . import inspect_ops

        return inspect_ops.inspect(self, args)

    def op_es_estimate(self, args: dict) -> dict:
        from . import event_study

        return event_study.estimate(self, args)

    def op_es_fixed_sample(self, args: dict) -> dict:
        from . import event_study

        return event_study.fixed_sample(self, args)

    def op_es_open(self, args: dict) -> dict:
        from . import event_study

        return event_study.open_check(self, args)

    def op_es_critical_value(self, args: dict) -> dict:
        from . import event_study

        return event_study.critical_value(self, args)

    def op_es_export_meta(self, args: dict) -> dict:
        from . import export_ops

        return export_ops.meta(self, args)

    def op_es_figure_pdf(self, args: dict) -> dict:
        from . import export_ops

        return export_ops.figure_pdf(self, args)

    def op_kit(self, args: dict) -> dict:
        from .kit import ops

        return ops.run(self, args)

    def op_graph(self, args: dict) -> dict:
        from . import core_ops

        return core_ops.graph(self, args)

    def op_crash(self, args: dict) -> dict:  # test hook: simulate a hard crash
        os._exit(int(args.get("code", 3)))


class StataCommandError(RuntimeError):
    def __init__(self, rc: int, message: str, code: str) -> None:
        super().__init__(f"Stata error r({rc}): {message}")
        self.rc = rc
        self.stata_message = message
        self.code = code


def _macro(expr: str) -> str:
    from sfi import SFIToolkit  # type: ignore[import-not-found]

    return SFIToolkit.macroExpand(expr)


def serve(conn) -> None:
    worker = StataWorker()
    try:
        info = worker.init()
        conn.send({"id": 0, "ok": True, "result": info})
    except Exception as exc:  # noqa: BLE001
        log.exception("Stata init failed")
        conn.send({"id": 0, "ok": False, "error": f"Stata init failed: {exc}", "kind": "init"})
        return
    while True:
        try:
            msg = conn.recv()
        except (EOFError, OSError):
            log.info("parent pipe closed; worker exiting")
            return
        rid = msg.get("id")
        op = msg.get("op", "")
        fn = getattr(worker, f"op_{op}", None)
        if fn is None:
            conn.send({"id": rid, "ok": False, "error": f"unknown op {op!r}", "kind": "protocol"})
            continue
        try:
            args = msg.get("args") or {}
            if op == "run":
                args["epoch"] = msg.get("epoch")
            elif op in ("es_estimate", "es_fixed_sample"):
                worker.versions.pop(".", None)
            result = fn(args)
            reply = {"id": rid, "ok": True, "result": result}
        except Exception as exc:  # noqa: BLE001
            if op == "run":
                worker.versions = {}
            log.warning("op %s failed: %s", op, exc)
            reply = {"id": rid, "ok": False, "error": str(exc), "kind": type(exc).__name__,
                     "detail": getattr(exc, "detail", None)}
            if not isinstance(exc, (ValueError, StataCommandError)):  # KitInputError is a ValueError
                reply["traceback"] = traceback.format_exc(limit=5)
        try:
            conn.send(reply)
        except (EOFError, OSError):
            return


def main() -> None:
    _isolate_stdout()
    setup_logging("stata-worker")
    from multiprocessing.connection import PipeConnection  # type: ignore[attr-defined]

    handle = int(sys.argv[1])
    conn = PipeConnection(handle)
    serve(conn)


if __name__ == "__main__":
    main()

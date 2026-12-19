"""Stata Core operations that run inside the worker: stata_run details (errors, help), graphs."""

from __future__ import annotations

import logging
import os
import re
import uuid
from typing import Any

from .inspect_ops import _mx

_RC_LINE = re.compile(r"^r\((\d+)\);\s*$")
_ECHO_TOP = re.compile(r"^\. (.*)$")            # ". command"
_ECHO_CONT = re.compile(r"^> (.*)$")            # "> continued line"
_ECHO_BLOCK = re.compile(r"^\s+\d+\.\s(.*)$")   # "  3.   command inside a loop/program"
_HELP = re.compile(r"^\s*h(?:e(?:lp?)?)?\s+(.+?)\s*$")
_HELP_RC = re.compile(r"^r\((\d+)\)$")

# Short, actionable hints for the most common return codes (the full text is Stata's own message).
HINTS = {
    4: "the data in memory has unsaved changes: add `, clear` (e.g. `use file, clear`) or `clear` first",
    100: "a variable list or expression is missing",
    101: "this command does not allow `if`/`in` or weights in that place",
    109: "type mismatch: string vs numeric (use destring/tostring or quotes)",
    110: "the variable already exists: use `replace`, or `capture drop` it first",
    111: "a variable does not exist: check names with stata_inspect what='data'",
    119: "statement out of context (e.g. `}` or `else` without a block)",
    198: "invalid syntax: check commas, options and parentheses",
    199: "unrecognized command: a typo, or a user-written package that is not installed (stata-apps does not install packages)",
    301: "the last estimates were not found: run the estimation (again) first",
    459: "something that should be true of the data is not (e.g. `merge` keys do not uniquely identify observations)",
    601: "file not found: check the path (forward slashes work on Windows)",
    603: "file could not be opened: check the folder exists and the file is not open elsewhere",
    602: "file already exists: add `, replace`",
    2000: "no observations",
    9: "an `assert` was false",
}


def error_info(output: str, code: str | None, rc: int, err: str | None) -> dict[str, Any]:
    """Locate the failing command in echoed output and the line of ``code`` it came from."""
    lines = output.splitlines()
    e_idx = next((j for j, ln in enumerate(lines) if _RC_LINE.match(ln.strip())), len(lines))
    msg: list[str] = []
    j = e_idx - 1
    # Stata's error message is the line right above r(#) (earlier lines can be the command's own output)
    while j >= 0 and lines[j].strip() and not (_ECHO_TOP.match(lines[j]) or _ECHO_CONT.match(lines[j])
                                                or _ECHO_BLOCK.match(lines[j])) and len(msg) < 1:
        msg.insert(0, lines[j].strip())
        j -= 1
    # last top-level echoed command before the error (+ its continuation lines); remember echoes in order
    tops: list[tuple[int, str]] = []
    k = 0
    while k < e_idx:
        m = _ECHO_TOP.match(lines[k])
        if m:
            text = m.group(1)
            start = k
            while k + 1 < e_idx and _ECHO_CONT.match(lines[k + 1]):
                k += 1
                text += _ECHO_CONT.match(lines[k]).group(1)
            tops.append((start, text))
        k += 1
    command = tops[-1][1].strip() if tops else None
    in_block = bool(tops) and any(_ECHO_BLOCK.match(ln) for ln in lines[tops[-1][0]:e_idx])
    line_no = None
    if code and command:
        code_lines = [c.strip() for c in code.splitlines()]
        pos = 0
        for _, t in tops:  # sequential match keeps repeated commands apart
            t = t.strip()
            for q in range(pos, len(code_lines)):
                cl = code_lines[q].removesuffix("///").strip()
                if cl and (cl == t or (code_lines[q].endswith("///") and t.startswith(cl))):
                    line_no, pos = q + 1, q + 1
                    break
        if line_no is None and len(code_lines) == 1:
            line_no = 1
    if code and command is None and len([c for c in code.splitlines() if c.strip()]) == 1:
        command = code.strip()
        line_no = 1
    message = " ".join(msg) or (err or "").strip() or standard_message(rc)
    return {"rc": rc, "message": message, "command": command, "line": line_no, "in_block": in_block,
            "hint": HINTS.get(rc), "standard_message": standard_message(rc)}


def standard_message(rc: int) -> str | None:
    """Stata's own text for a return code (``error N``), e.g. 'variable not found'."""
    if not rc:
        return None
    from pystata import stata  # type: ignore[import-not-found]
    import contextlib
    import io

    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            stata.run(f"error {int(rc)}", echo=False)
    except SystemError as exc:
        from .worker import _decode_msg

        buf.write(_decode_msg(str(exc)))
    text = [ln.strip() for ln in buf.getvalue().splitlines() if ln.strip() and not _RC_LINE.match(ln.strip())]
    return " ".join(text) or None


def run(worker, args: dict) -> dict:
    code = args.get("code")
    dofile = args.get("dofile")
    limit = int(args.get("max_output_chars", 20000))
    spill = args.get("spill_path")
    notes: list[str] = []
    src = code
    if dofile:
        code = f'do "{dofile}"'
        try:
            with open(dofile, encoding="utf-8", errors="replace") as fh:
                src = fh.read()
        except OSError:
            src = None
    else:
        m = _HELP.match(code or "") if code and "\n" not in code.strip() else None
        if m:
            topic = m.group(1)
            rcm = _HELP_RC.match(topic)
            if rcm:  # `help r(111)` has no help file: answer with Stata's message for that code
                n = int(rcm.group(1))
                text = f". help {topic}\nr({n}): {standard_message(n) or '(no message)'}"
                if HINTS.get(n):
                    text += f"\nhint: {HINTS[n]}"
                return {"rc": 0, "error": None, "output": text, "truncated": False, "output_chars_total": len(text),
                        "full_output_path": None, "elapsed_ms": 0.0, "frame": _mx("`c(frame)'"), "help": True,
                        "notes": notes}
    res = worker.run_capture(code, echo=bool(args.get("echo", True)), limit=limit, spill_path=spill)
    if not _HELP.match(code):
        try:
            from .kit.versions import update
            update(worker, src, res, args.get("epoch"))
        except Exception:
            # Never fail a completed user command or reuse stale evidence.
            worker.versions = {}
            logging.getLogger(__name__).exception("Estimate version tracking unavailable")
    res["frame"] = _mx("`c(frame)'")
    if code and _HELP.match(code) and "\n" not in code.strip():
        res["help"] = True
        if re.search(r"^help for .+ not found", res["output"], re.M):
            notes.append(f"no help file for {_HELP.match(code).group(1)!r}; try `search {_HELP.match(code).group(1)}`")
    if res["rc"]:
        res["error_info"] = error_info(res["output"], src, res["rc"], res["error"])
        if res["error_info"]["message"]:
            res["error"] = res["error_info"]["message"]
    res["notes"] = notes
    return res


# ------------------------------------------------------------------------------------ graphs ----
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,31}$")
FORMATS = ("png", "svg", "pdf")


def graph_list(worker, describe: str | None = None) -> dict:
    """Graph names and the current one; with ``describe``, also the command that drew that graph (r(command) of
    graph describe), so the Graph Viewer can point at the Chart Kit kind that draws the same chart."""
    hold = "__sa_gr_" + uuid.uuid4().hex[:8]
    current = None
    command = None
    worker.q(f"_return hold {hold}")  # the user's r() survives both queries
    try:
        worker.q("quietly graph dir, memory")
        names = _mx("`r(list)'").split()
        r = worker.run_capture("quietly graph describe", echo=False, limit=4000)
        if not r["rc"]:
            current = _mx("`r(fn)'") or None  # graph describe returns the name in r(fn) (not r(name))
        if describe == ".":
            describe = current
        if describe and describe in names and _NAME.fullmatch(describe):
            r = worker.run_capture(f"quietly graph describe {describe}", echo=False, limit=4000)
            if not r["rc"]:
                command = _mx("`r(command)'") or None
    finally:
        worker.q(f"_return restore {hold}")
    out = {"graphs": names, "current": current if current in names else (names[-1] if names else None)}
    if describe:
        out["command"] = command
    return out


def graph(worker, args: dict) -> dict:
    action = args.get("action", "list")
    if action == "list":
        return graph_list(worker, args.get("describe"))
    if action != "export":
        raise ValueError("action must be 'list' or 'export'")
    listing = graph_list(worker)
    if not listing["graphs"]:
        raise ValueError("there is no graph in memory; draw one first (e.g. scatter y x, name(g1))")
    name = args.get("name") or listing["current"]
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ValueError(f"invalid graph name {name!r}")
    if name not in listing["graphs"]:
        raise ValueError(f"graph {name!r} is not in memory; graphs: {', '.join(listing['graphs'])}")
    path = args["path"]
    fmt = args["format"]
    if fmt not in FORMATS:
        raise ValueError("format must be png, svg or pdf")
    if any(c in path for c in '"`$'):
        raise ValueError("path must not contain quotes, backquotes or $")
    width = args.get("width")
    # pystata (graphs not shown): export works on the displayed graph, so display it (quietly) first
    opts = f"as({fmt}) replace"
    if fmt == "png" and width:
        opts += f" width({int(width)})"
    hold = "__sa_gx_" + uuid.uuid4().hex[:8]
    worker.q(f"_return hold {hold}")
    try:
        worker.q(f"quietly graph display {name}")
        r = worker.run_capture(f'graph export "{path}", {opts}', echo=False, limit=4000)
        if r["rc"]:
            raise ValueError(f"graph export failed r({r['rc']}): {r['error']}")
        out = {"name": name, "path": path, "format": fmt, "bytes": os.path.getsize(path), "graphs": listing["graphs"]}
        prev = args.get("preview_path")
        if prev:
            if fmt == "png" and not width:
                out["preview_path"] = path
            else:
                r = worker.run_capture(f'graph export "{prev}", as(png) replace width(1000)',
                                       echo=False, limit=4000)
                if not r["rc"]:
                    out["preview_path"] = prev
        # Graph Viewer: showing / exporting a graph must not change which graph is current
        cur = listing["current"]
        if args.get("restore_current") and cur and cur != name:
            worker.run_capture(f"quietly graph display {cur}", echo=False, limit=4000)
    finally:
        worker.q(f"_return restore {hold}")
    return out

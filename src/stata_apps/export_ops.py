"""Worker side of the do-file export: provenance of the data in memory, package versions, data snapshot.

Runs inside the worker (imports SFI). The do-file text itself is built in the main process
(:mod:`stata_apps.dofile`), so it can be unit-tested without Stata.
"""

from __future__ import annotations

import os
import re
import uuid
from typing import Any

from .inspect_ops import _mx, data_filename, datasignature

_VERSION_RE = re.compile(r"^\*!\s*(.*)$", re.M)


def _which_version(worker, cmd: str) -> str | None:
    """First ``*!`` line of ``which <cmd>`` (e.g. 'version 6.12.3 08aug2023'), or None if not installed."""
    r = worker.run_capture(f"which {cmd}", echo=False, limit=4000)
    if r["rc"]:
        return None
    m = _VERSION_RE.search(r["output"])
    return m.group(1).strip() if m else "installed (no version line)"


def meta(worker, args: dict) -> dict:
    """Provenance of the current data + versions; optionally save a snapshot of ``vars`` to ``snapshot_path``.

    The snapshot is written from a temporary frame (``frame put``), so the user's frame, its sort order,
    ``c(filename)`` and ``c(changed)`` are untouched. r() is held around everything.
    """
    from sfi import Data  # type: ignore[import-not-found]

    tag = uuid.uuid4().hex[:10]
    rhold = f"__sa_xr_{tag}"
    worker.q(f"_return hold {rhold}")
    try:
        out: dict[str, Any] = {
            "stata_version": _mx("`c(stata_version)'"),
            "edition": _mx("`c(edition_real)'"),
            "born_date": _mx("`c(born_date)'"),
            "reghdfe": _which_version(worker, "reghdfe"),
            "ftools": _which_version(worker, "ftools"),
            "frame": _mx("`c(frame)'"),
            "filename": data_filename(),
            "changed": _mx("`c(changed)'") == "1",
            "N": int(Data.getObsTotal()),
            "datasignature": datasignature(worker),
            "snapshot": None,
        }
        path = args.get("snapshot_path")
        if path:
            vars_ = [v for v in (args.get("vars") or []) if isinstance(v, str)]
            if not vars_:
                raise ValueError("snapshot: no variables given")
            if '"' in path or "`" in path or "$" in path:
                raise ValueError("snapshot path must not contain quotes, backquotes or $")
            if os.path.exists(path) and not args.get("overwrite"):
                raise ValueError(f"{path} already exists (set overwrite to replace it)")
            fr = f"__sa_snap_{tag}"
            worker.q(f"frame put {' '.join(vars_)}, into({fr})")
            try:
                worker.q(f'frame {fr}: quietly save "{path}", replace')
                sig = None
                r = worker.run_capture(f"frame {fr}: quietly datasignature", echo=False, limit=2000)
                if not r["rc"]:
                    sig = _mx("`r(datasignature)'")
            finally:
                worker.run_capture(f"capture frame drop {fr}", echo=False, limit=2000)
            out["snapshot"] = {"path": path, "vars": vars_, "N": out["N"], "datasignature": sig}
        return out
    finally:
        worker.run_capture(f"_return restore {rhold}", echo=False, limit=2000)


def figure_pdf(worker, args: dict) -> dict:
    """Run the panel figure code (stata_apps.figure.standalone, ends with ``graph export``) from a temporary
    do-file. Everything it creates (a frame and a graph with unique names) is dropped again; r() is held."""
    import tempfile

    frame, gname, path = str(args["frame"]), str(args["gname"]), str(args["path"])
    for name in (frame, gname):
        if not re.fullmatch(r"__sa_fig_[0-9a-f]{8}", name):
            raise ValueError(f"bad temporary name {name}")
    if '"' in path or "`" in path or "$" in path:
        raise ValueError("path must not contain quotes, backquotes or $")
    tag = uuid.uuid4().hex[:10]
    rhold = f"__sa_xf_{tag}"
    fd, tmp = tempfile.mkstemp(suffix=".do", prefix="stata_apps_fig_")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(str(args["code"]))
    worker.q(f"_return hold {rhold}")
    try:
        r = worker.run_capture(f'quietly do "{tmp}"', echo=False, limit=8000)
        if r["rc"]:
            raise ValueError(f"Stata could not draw / export the figure r({r['rc']}): {r['error']}")
    finally:
        worker.run_capture(f"capture frame drop {frame}", echo=False, limit=2000)
        worker.run_capture(f"capture graph drop {gname}", echo=False, limit=2000)
        worker.run_capture(f"_return restore {rhold}", echo=False, limit=2000)
        try:
            os.unlink(tmp)
        except OSError:
            pass
    return {"path": path, "exists": os.path.exists(path)}

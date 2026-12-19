"""Export an Event Study Lab result as a standalone do-file (main process).

* ``stata_event_study_export`` (model-visible): the do-file of what the user settled on in the panel (the
  latest result in the session history, or ``job_id``). Without ``path`` it only returns the code. With
  ``path`` it first returns a preview and writes nothing; the file is written only when called again with
  ``confirm=true`` (after the user agreed). Existing files are never replaced unless ``overwrite=true``.
* ``es_export_do`` (panel-only): the same for the panel's "复制 Stata 代码" / "保存 .do" buttons. The panel
  asks the user to confirm the path before it calls with ``write=true``.

Data loading: when the data in memory was not read from a .dta file or has unsaved changes (e.g. after
``import delimited`` and cleaning), saving the do-file also saves a snapshot of the variables it uses next
to it (``<name>_data.dta``), so the do-file reproduces the panel exactly. The copied code (no file written)
uses the original .dta when it is unchanged, otherwise a clearly marked placeholder.
"""

from __future__ import annotations

import logging
import os
import re
import time
from pathlib import Path
from typing import Annotated, Any

from mcp_types import CallToolResult
from pydantic import Field

from .publication import publish, stage
from . import dofile
from . import event_study as es
from .jobs import ROLE_KEYS
from .server import ENGINE, ES_UI_URI, _core_tool, _result, apps, jobs, session
from .session import SessionReset, WorkerError

log = logging.getLogger("stata_apps.export")


class ExportError(ValueError):
    pass


def _pick_job(job_id: str | None):
    if job_id:
        job = jobs.jobs.get(job_id)
        if job is None:
            raise ExportError(f"unknown job {job_id} (the server may have restarted)")
    else:
        hist = jobs.get_history()
        if not hist:
            raise ExportError("the Event Study Lab has no result in this session yet")
        job = jobs.jobs.get(hist[-1]["job_id"])
        if job is None:
            raise ExportError("the latest result is no longer available; re-run it in the panel")
    if job.state != "done" or not job.result:
        raise ExportError(f"job {job.job_id} has no result (state {job.state})")
    return job


def _specs_of(job) -> tuple[dict, list[dict], list[dict | None]]:
    roles = {k: job.args.get(k) for k in ROLE_KEYS}
    if job.kind == "estimate":
        p = es.validate(job.args)
        p["label"] = "current"
        return roles, [p], [job.result]
    _, specs = es.validate_fixed(job.args)
    return roles, specs, list(job.result.get("specs") or [None] * len(specs))


def _project_dirs(meta: dict | None) -> list[Path]:
    out: list[Path] = []
    for d in (os.environ.get("STATA_APPS_PROJECT_DIR") or "").split(os.pathsep):
        if d.strip():
            out.append(Path(d.strip()))
    fn = (meta or {}).get("filename")
    if fn:
        out.append(Path(fn).parent)
    cwd = Path.cwd()
    windir = Path(os.environ.get("SystemRoot", "C:/Windows"))
    if cwd != Path(cwd.anchor) and windir not in (cwd, *cwd.parents):
        out.append(cwd)
    out.append(Path.home() / "Documents")
    return [p for p in out if p.is_dir()]


def _suggest(meta: dict | None, roles: dict) -> str:
    dirs = _project_dirs(meta)
    base = dirs[0] if dirs else Path.home()
    stem = re.sub(r"[^A-Za-z0-9_]", "_", f"event_study_{roles['outcome']}")
    return str(base / f"{stem}_{time.strftime('%Y%m%d_%H%M%S')}.do")


def _check_path(path: str, overwrite: bool, ext: str = ".do") -> Path:
    p = Path(path)
    if not p.is_absolute():
        raise ExportError(f"path must be absolute: {path}")
    if p.suffix.lower() != ext:
        raise ExportError(f"path must end with {ext}")
    if any(c in path for c in '"`$'):
        raise ExportError("path must not contain quotes, backquotes or $")
    if not p.parent.is_dir():
        raise ExportError(f"folder does not exist: {p.parent}")
    if p.exists() and not overwrite:
        raise ExportError(f"{p} already exists (set overwrite to replace it)")
    return p


def _snapshot_path(p: Path) -> Path:
    return p.with_name(p.stem + "_data.dta")


async def _meta(vars_: list[str], expect, snapshot: Path | None = None, overwrite: bool = False) -> dict | None:
    if ENGINE == "mock":
        return None
    args: dict[str, Any] = {"vars": vars_}
    if snapshot is not None:
        args.update(snapshot_path=str(snapshot), overwrite=overwrite)
    res, _, _ = await session.call("es_export_meta", args, timeout=300, expect=expect)
    return res


def _default_dir(meta: dict | None) -> str | None:
    from .pick_tools import default_dir

    dirs = _project_dirs(meta)
    return default_dir(dirs[0] if dirs else None)


@publish
async def export(job_id: str | None, path: str | None, *, write: bool, overwrite: bool = False,
                 snapshot: bool = True) -> dict:
    """Build (and optionally write) the do-file. Raises ExportError / SessionReset / WorkerError."""
    job = _pick_job(job_id)
    roles, specs, results = _specs_of(job)
    same_data = job.session_id == session.session_id and job.epoch == session.epoch
    vars_ = dofile.needed_vars(roles, specs)
    expect = (job.session_id, job.epoch)
    if not same_data and write and snapshot:
        raise ExportError("Session or epoch changed. Recreate result / 请重新生成结果再保存快照")
    meta = await _meta(vars_, expect) if same_data else None
    target = _check_path(path, overwrite) if path else None
    src = dofile.data_source(meta, None, epoch_ok=same_data)
    snap: Path | None = None
    notes: list[str] = []
    if ENGINE == "mock":
        notes.append("Mock engine: the do-file is real Stata code, but the data has to be loaded by hand.")
    snapshot_needed = src["kind"] == "placeholder" and same_data and ENGINE != "mock"
    if not snapshot and snapshot_needed:
        notes.append("不保存快照时，这个 .do 只有在原始数据不变时才能复现 / without the data snapshot this do-file "
                     "reproduces the result only if the original data is unchanged")
    if target is not None and snapshot_needed and snapshot:
        snap = _snapshot_path(target)
        if snap.exists() and not overwrite:
            raise ExportError(f"{snap} already exists (set overwrite to replace it)")
    if target is not None and not same_data:
        notes.append(f"commands ran since this result, data equality unconfirmed (epoch {job.epoch} -> {session.epoch}); no snapshot was "
                     "saved, load the data used for the estimate by hand")
    if write and target is not None and snap is not None:
        meta = await _meta(vars_, expect, stage(snap), False)
        src = dofile.data_source(meta, str(snap))
    elif snap is not None:
        src = {"kind": "snapshot", "path": str(snap)}
    origin = {"session_id": job.session_id, "epoch": job.epoch, "job_id": job.job_id}
    code = dofile.build(kind=job.kind, roles=roles, specs=specs, results=results, meta=meta, source=src,
                        origin=origin, no_snapshot=not snapshot and snapshot_needed)
    written = False
    if write:
        if target is None:
            raise ExportError("write needs a path")
        stage(target).write_text(code, encoding="utf-8")
        written = True
        log.info("do-file written: %s (snapshot %s)", target, snap)

    return {"job_id": job.job_id, "kind": job.kind, "code": code, "path": str(target) if target else None,
            "written": written, "snapshot_path": str(snap) if snap else None, "data_source": src,
            "same_data": same_data, "meta": meta, "suggested_path": _suggest(meta, roles), "notes": notes,
            "roles": roles, "specs": specs, "default_dir": _default_dir(meta),
            "suggested_name": re.sub(r"[^A-Za-z0-9_]", "_", f"event_study_{roles['outcome']}"),
            "snapshot_needed": snapshot_needed, "snapshot_vars": len(vars_),
            "snapshot_N": (meta or {}).get("N")}


def _err(exc: Exception) -> CallToolResult:
    if isinstance(exc, SessionReset):
        msg = f"SESSION RESET: {exc}"
    elif isinstance(exc, WorkerError):
        msg = f"export failed ({exc.kind}): {exc}"
    else:
        msg = f"export failed: {exc}"
    return _result(msg, {"status": "error", "message": msg}, is_error=True)


def _summary(r: dict) -> str:
    src = r["data_source"]
    how = {"snapshot": f"data snapshot {r['snapshot_path']}", "file": f"use {src.get('path')}",
           "placeholder": f"placeholder (load the data by hand: {src.get('why')})"}[src["kind"]]
    return f"job {r['job_id']} ({'fixed sample' if r['kind'] == 'fixed' else 'dynamic sample'}); data: {how}"


@_core_tool(
    name="stata_event_study_export",
    description=(
        "Export what the user settled on in the Event Study Lab (the latest result, or job_id) as a readable, "
        "standalone Stata do-file: data loading, event time and dummies (bin/trim), sample restriction / common "
        "sample, the full reghdfe command, the joint pre-trend test and version notes. Without `path` the code "
        "is only returned. With `path` (absolute, .do, in the user's project folder) the first call writes "
        "NOTHING and returns a preview: ask the user, then call again with confirm=true to write it. When the "
        "data in memory is not an unchanged .dta file, a snapshot <name>_data.dta of the variables used is "
        "saved next to the do-file so it reproduces the result exactly. Never overwrites unless overwrite=true."
    ),
)
async def stata_event_study_export(
    path: Annotated[str | None, Field(description="Absolute path of the .do file to write (optional).")] = None,
    confirm: Annotated[bool, Field(description="True only after the user agreed to write to `path`.")] = False,
    overwrite: bool = False,
    job_id: Annotated[str | None, Field(description="A specific panel result (default: the latest).")] = None,
) -> CallToolResult:
    try:
        r = await export(job_id, path, write=bool(path and confirm), overwrite=overwrite)
    except (ExportError, es.ESInputError, SessionReset, WorkerError) as exc:
        return _err(exc)
    sc = {"status": "ok" if (r["written"] or not path) else "needs_confirmation",
          **{k: r[k] for k in ("job_id", "kind", "path", "written", "snapshot_path", "data_source", "same_data",
                               "suggested_path", "notes")}}
    notes = "".join(f"\nNote: {n}" for n in r["notes"])
    if not path:
        txt = f"Stata do-file for {_summary(r)}:{notes}\n\n{r['code']}"
    elif r["written"]:
        txt = (f"Written: {r['path']}" + (f"\nData snapshot: {r['snapshot_path']}" if r["snapshot_path"] else "")
               + f"\n{_summary(r)}{notes}\nRun it in a fresh Stata with: do \"{r['path']}\"")
    else:
        lines = r["code"].splitlines()
        txt = (f"NOT written yet. Will write {r['path']}"
               + (f" and the data snapshot {r['snapshot_path']}" if r["snapshot_path"] else "")
               + f".\n{_summary(r)}{notes}\nAsk the user to confirm, then call stata_event_study_export again with "
               f"the same path and confirm=true.\n\nPreview (first 30 of {len(lines)} lines):\n"
               + "\n".join(lines[:30]))
    return _result(txt, sc)


@apps.tool(
    resource_uri=ES_UI_URI, visibility=["app"], name="es_export_do",
    description="(App-only) Do-file of a panel result (job_id). write=false: code only (plus a suggested folder "
                "and name); write=true writes to `path` after the user confirmed it in the panel. snapshot=false "
                "skips the data snapshot (the do-file header then says it needs the unchanged original data).",
)
async def es_export_do(job_id: str, path: str | None = None, write: bool = False,
                       overwrite: bool = False, snapshot: bool = True) -> CallToolResult:
    try:
        r = await export(job_id, path, write=write, overwrite=overwrite, snapshot=snapshot)
    except (ExportError, es.ESInputError, SessionReset, WorkerError) as exc:
        return _err(exc)
    sc = {"status": "ok", **{k: r[k] for k in ("job_id", "kind", "code", "path", "written", "snapshot_path",
                                                "data_source", "same_data", "suggested_path", "notes",
                                                "default_dir", "suggested_name", "snapshot_needed", "snapshot_vars",
                                                "snapshot_N")}}
    head = f"written: {r['path']}" if r["written"] else "do-file ready"
    return _result(f"{head} ({_summary(r)})", sc)

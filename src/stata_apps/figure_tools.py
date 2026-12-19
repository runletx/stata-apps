"""Save the publication figure of an Event Study Lab result (panel-only tool ``es_figure``, main process).

* SVG / PNG are drawn by the panel itself (``frontend/src/figure.ts``) and sent here as text / base64 only to be
  written to the path the user confirmed in the panel (sandboxed hosts may block browser downloads).
* PDF is drawn by real Stata from the finished result (:func:`stata_apps.figure.standalone`: coefficients typed
  into a temporary frame, same drawing rules), in the worker, then ``graph export``. The user's data, frames,
  estimates and r() are untouched; the temporary frame and graph are dropped again. The Mock engine has no
  Stata, so it offers no PDF.

Same path rules as the do-file export: absolute, the folder exists, the right extension, no quotes /
backquotes / $, never overwrites unless ``overwrite``; ``write=false`` only returns a suggested path.
"""

from __future__ import annotations

import base64
import logging
import uuid
from pathlib import Path

from mcp_types import CallToolResult

from .publication import publish, stage
from . import figure
from .export_tools import ExportError, _check_path, _err, _meta, _pick_job, _project_dirs, _specs_of
from .server import ENGINE, ES_UI_URI, _result, apps, jobs, session
from .session import SessionReset, WorkerError

log = logging.getLogger("stata_apps.figure")

FORMATS = {"svg": ".svg", "png": ".png", "pdf": ".pdf"}
MAX_BYTES = 8 * 1024 * 1024
MOCK_NO_PDF = ("Mock 模式没有运行 Stata：PDF 只能由真 Stata 生成（graph export），所以演示模式不提供。"
               "SVG（矢量）可以直接放进论文，或在装了 Stata 的电脑上运行导出的 do-file 生成 PDF。")


def _fits(job, baseline_job_id: str | None) -> list[tuple[str, dict]]:
    """Current first, then the baseline (fixed sample: both on the common sample)."""
    if job.kind == "fixed":
        specs = job.result.get("specs") or []
        cur = next((s for s in specs if s.get("label") == "current"), None)
        base = next((s for s in specs if s.get("label") == "baseline"), None)
        if cur is None:
            raise ExportError("fixed-sample result has no current specification")
        return [("current", cur)] + ([("baseline", base)] if base else [])
    out = [("current", job.result)]
    if baseline_job_id and baseline_job_id != job.job_id:
        b = jobs.jobs.get(baseline_job_id)
        if b is None or b.state != "done" or not b.result or b.kind != "estimate":
            raise ExportError(f"baseline {baseline_job_id} is not available")
        if (b.session_id, b.epoch) != (job.session_id, job.epoch):
            raise ExportError("the baseline was estimated on other data (session / epoch); it is not overlaid")
        out.append(("baseline", b.result))
    return out


def _suggest(job, fmt: str, meta: dict | None) -> str:
    from .export_tools import _suggest as suggest_do

    roles, _, _ = _specs_of(job)
    return str(Path(suggest_do(meta, roles)).with_suffix(FORMATS[fmt])).replace("event_study_", "event_study_fig_", 1)


@publish
async def save(*, job_id: str, fmt: str, path: str | None, write: bool, overwrite: bool, content: str | None,
               level: float, range_min: int | None, range_max: int | None, size: str,
               baseline_job_id: str | None) -> dict:
    if fmt not in FORMATS:
        raise ExportError(f"format must be one of {sorted(FORMATS)}")
    if fmt == "pdf" and ENGINE == "mock":
        raise ExportError(MOCK_NO_PDF)
    job = _pick_job(job_id)
    fits = _fits(job, baseline_job_id)
    figure.series_of(fits)  # refuses under-identified results before anything is written
    meta = None
    if ENGINE != "mock":
        roles, specs, _ = _specs_of(job)
        from . import dofile

        meta = await _meta(dofile.needed_vars(roles, specs), (job.session_id, job.epoch))
    from .export_tools import _default_dir

    out = {"job_id": job.job_id, "format": fmt, "path": None, "written": False, "bytes": 0,
           "default_dir": _default_dir(meta),
           "suggested_path": _suggest(job, fmt, meta) if ENGINE != "mock" else str(
               (_project_dirs(None) or [Path.home()])[0] / f"event_study_fig{FORMATS[fmt]}")}
    if not write:
        return out
    if not path:
        raise ExportError("write needs a path")
    target = _check_path(path, overwrite, FORMATS[fmt])
    if fmt == "svg":
        data = (content or "").encode("utf-8")
        if not data.lstrip().startswith(b"<svg") and not data.lstrip().startswith(b"<?xml"):
            raise ExportError("content is not an SVG document")
    elif fmt == "png":
        try:
            data = base64.b64decode(content or "", validate=True)
        except ValueError:
            raise ExportError("content is not base64") from None
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ExportError("content is not a PNG image")
    else:
        tag = uuid.uuid4().hex[:8]
        rng = (range_min, range_max) if range_min is not None and range_max is not None else None
        tmp = stage(target)
        code = figure.standalone(fits, level=level, rng=rng, size=size, frame=f"__sa_fig_{tag}",
                                 gname=f"__sa_fig_{tag}", export=tmp.as_posix())
        await session.call("es_figure_pdf", {"code": code, "frame": f"__sa_fig_{tag}", "gname": f"__sa_fig_{tag}",
                                             "path": str(tmp)}, timeout=120, expect=(job.session_id, job.epoch))
        if not tmp.exists():
            raise ExportError("Stata did not write the PDF")
        out.update(path=str(target), written=True, bytes=tmp.stat().st_size)
        log.info("figure PDF written: %s", target)

        return out
    if len(data) > MAX_BYTES:
        raise ExportError("figure too large")
    stage(target).write_bytes(data)
    log.info("figure %s written: %s", fmt, target)

    out.update(path=str(target), written=True, bytes=len(data))
    return out


@apps.tool(
    resource_uri=ES_UI_URI, visibility=["app"], name="es_figure",
    description="(App-only) Publication figure of a panel result. format svg/png: the panel's drawing (content) is "
                "written to `path`; format pdf: drawn by Stata from the result and exported. write=false: only a "
                "suggested path. Writes only after the user confirmed the path in the panel; never overwrites.",
)
async def es_figure(job_id: str, format: str, path: str | None = None, write: bool = False,
                    overwrite: bool = False, content: str | None = None, level: float = 95,
                    range_min: int | None = None, range_max: int | None = None, size: str = "single",
                    baseline_job_id: str | None = None) -> CallToolResult:
    try:
        r = await save(job_id=job_id, fmt=format, path=path, write=write, overwrite=overwrite, content=content,
                       level=level, range_min=range_min, range_max=range_max, size=size,
                       baseline_job_id=baseline_job_id)
    except (ExportError, figure.FigureError, SessionReset, WorkerError) as exc:
        return _err(exc)
    head = f"figure written: {r['path']} ({r['bytes']} bytes)" if r["written"] else "figure: suggested path"
    return _result(head, {"status": "ok", **r})

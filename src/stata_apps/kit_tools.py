"""Kit tools: ``stata_table`` and ``stata_chart`` (model) and the panel-only ``kit_*`` tools.

Imported at the bottom of ``server.py`` (before ``MCPServer`` is built). One panel, ``ui://stata-apps/chart.html``,
shows every Kit spec and dispatches on ``spec.kind`` (``table.grid`` / ``table.matrix`` / ``table.models``;
``chart.xy`` / ``chart.point_interval``).

Numbers only come from Stata: ``stata_table`` / ``stata_chart`` take *what* to tabulate or draw (variables,
statistics, options from a whitelist, stored estimates), run a read-only recipe (:mod:`stata_apps.kit.ops`,
:mod:`stata_apps.kit.chart_ops`) and return a spec; the model never passes numbers.

Two server processes: every ``kit_*`` call carries the panel's ``session_id``. A process
without a Stata session answers ``status: "no_session"`` (the panel then explains it and suggests the browser
mode); :func:`forward_to_owner` is the hook for the planned "session owner + forwarding" and does
nothing yet.
"""

from __future__ import annotations

import base64
import logging
import os
import re
import tempfile
import time
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Annotated, Any, Literal

from .publication import publish, stage
from . import client_ui
from mcp.server.mcpserver import Context
from mcp_types import CallToolResult, ImageContent, TextContent
from pydantic import Field

from . import dofile as es_dofile
from .config import DEFAULT_TIMEOUT_S
from .kit import chart_guide, dofile as kdofile
from .kit import chart_export, chart_guard, charts, exporters, guard, layout, specs
from .server import ENGINE, _reset_result, _result, _worker_error_result, apps, session
from .session import SessionReset, WorkerError

log = logging.getLogger("stata_apps.kit")

KIT_UI_URI = "ui://stata-apps/chart.html"
KIT_UI_FILE = Path(__file__).with_name("ui") / "chart.html"
FORMATS = {"docx": ".docx", "xlsx": ".xlsx", "tex": ".tex", "md": ".md", "csv": ".csv", "do": ".do"}
CHART_FORMATS = {"svg": ".svg", "png": ".png", "pdf": ".pdf", "csv": ".csv", "do": ".do"}
MAX_FIGURE_BYTES = 12 * 1024 * 1024


def load_kit_ui() -> str:
    try:
        return KIT_UI_FILE.read_text(encoding="utf-8")
    except OSError:
        log.warning("Kit panel HTML missing: %s", KIT_UI_FILE)
        return ("<!doctype html><html><head><meta charset='utf-8'><title>stata-apps Kit</title></head><body><p>"
                "The Kit panel was not found in the package (src/stata_apps/ui/chart.html). Rebuild it with "
                "`npm run build` in frontend/.</p></body></html>")


class KitStore:
    """Specs made in this process (by id), with what is needed to refetch / export them."""

    KEEP = 60

    def __init__(self) -> None:
        self.items: OrderedDict[str, dict] = OrderedDict()
        self.current: str | None = None
        self.opened_at: float | None = None

    def put(self, spec: dict, rs: dict | None, recipe_args: dict, *, opened: bool = False,
            raw: dict | None = None) -> None:
        self.items[spec["id"]] = {"spec": spec, "rs": rs, "args": recipe_args, "raw": raw,
                                  "session_id": spec["provenance"]["session_id"], "epoch": spec["provenance"]["epoch"]}
        while len(self.items) > self.KEEP:
            self.items.popitem(last=False)
        if opened:
            self.current = spec["id"]
            self.opened_at = time.time()

    def get(self, spec_id: str) -> dict | None:
        return self.items.get(spec_id)


store = KitStore()


def _state() -> dict:
    return {"session_id": session.session_id, "epoch": session.epoch, "worker_alive": session.alive(),
            "engine": ENGINE}


def forward_to_owner(tool: str, args: dict) -> CallToolResult | None:
    """Hook for a later change (the process that owns the Stata session answers for the others). Not done yet:
    always None, so the caller reports ``no_session``."""
    return None


def _gate(tool: str, session_id: str | None, args: dict, *, need_worker: bool = True) -> CallToolResult | None:
    """None when this process may answer; else the result to return (no session here / session was reset)."""
    sid = session.session_id
    if need_worker and (sid is None or not session.alive()):
        fw = forward_to_owner(tool, args)
        if fw is not None:
            return fw
        return _result("This stata-apps process has no Stata session (the panel's request reached another server "
                       "process, or the server restarted). Open the table with mode='browser' to continue.",
                       {"status": "no_session", "request_session_id": session_id, **_state()}, is_error=True)
    if session_id and sid and session_id != sid:
        return _result(f"The Stata session changed ({session_id} -> {sid}); the data and stored estimates of the old "
                       "session are gone.", {"status": "session_reset", "request_session_id": session_id, **_state()},
                       is_error=True)
    return None


def _input_error(exc: Exception) -> CallToolResult:
    zh = getattr(exc, "zh", None)
    return _result(f"Not made: {exc}", {"status": "invalid_arguments", "message": str(exc),
                                        **({"message_zh": zh} if zh else {}), **_state()}, is_error=True)


RECIPE_KEYS = guard.RECIPE_KEYS
_validate = guard.validate_recipe


async def make_table(recipe: str, args: dict, *, opened: bool = False) -> tuple[dict, dict | None]:
    a = _validate(recipe, args)
    call = {k: v for k, v in a.items() if k != "labels"}
    raw, sid, ep = await session.call("kit", {"recipe": recipe, **call}, timeout=float(DEFAULT_TIMEOUT_S))
    if recipe == "summary":
        spec, rs = specs.summary_spec(raw, session_id=sid, epoch=ep), None
    elif recipe == "correlation":
        spec, rs = specs.correlation_spec(raw, session_id=sid, epoch=ep), None
    else:
        spec, rs = specs.models_spec(raw, session_id=sid, epoch=ep, labels=a.get("labels"))
    if ENGINE == "mock":
        spec["warnings"].insert(0, specs.W("mock", "Mock engine: recorded real-Stata results on a bundled demo "
                                                   "dataset, not a live result on your data.",
                                           "模拟引擎：这是事先用真实 Stata 在内置演示数据上录制的结果，不是你的数据的实时结果。"))
    store.put(spec, rs, a, opened=opened)
    return spec, rs


MOCK_WARNING = specs.W("mock", "Mock engine: recorded real-Stata results on a bundled demo dataset, not a live result on "
                              "your data.", "模拟引擎：这是事先用真实 Stata 在内置演示数据上录制的结果，不是你的数据的实时结果。")


async def make_chart(kind: str, args: dict, *, opened: bool = False) -> tuple[dict, dict | None]:
    o = chart_guard.validate_chart(kind, {k: v for k, v in args.items() if k != "kind"})
    raw, sid, ep = await session.call("kit", {"recipe": "chart", **o}, timeout=float(DEFAULT_TIMEOUT_S))
    try:
        spec, rs = charts.chart_spec(raw, session_id=sid, epoch=ep)
    except ValueError as exc:
        raise guard.KitInputError(str(exc)) from None
    if ENGINE == "mock":
        spec["warnings"].insert(0, dict(MOCK_WARNING))
    store.put(spec, rs, o, opened=opened, raw=raw)
    return spec, rs


def is_chart(spec: dict) -> bool:
    return str(spec.get("kind", "")).startswith("chart.")


def text_reply(spec: dict, view: dict | None = None) -> str:
    if is_chart(spec):
        return charts.text_summary(spec)
    lay = layout.layout(spec, view, "en")
    pv = spec["provenance"]
    head = (f"[stata-apps session {pv['session_id']} | data epoch {pv['epoch']}] {lay['title']} "
            f"({spec['kind']}, from Stata {pv['source']}; table id {spec['id']})")
    warn = "".join(f"\n{'INFO' if w['code'] == 'version_unknown' else 'WARNING'} [{w['code']}]: {w['en']}" for w in spec.get("warnings") or [])
    return (f"{head}{warn}\n\n{layout.to_markdown(lay)}\nAll numbers were computed by Stata. The panel lets the user "
            "change decimals, stars, the statistic in brackets, order and names, and export Word / Excel / LaTeX / "
            "Markdown / CSV / do-file. Do not restate numbers that are not in this table.")


# ------------------------------------------------------------------------ model tool ----
@apps.tool(
    resource_uri=KIT_UI_URI,
    name="stata_table",
    description=(
        "Make a publication-style table from the Stata session and show it in an interactive panel (browse view "
        "and black-and-white three-line paper table; Word / Excel / LaTeX / Markdown / CSV / do-file export). "
        "Read-only: it never changes data, e() or r() and never fits models. kind='summary': descriptive "
        "statistics of `vars` (statistics from n mean sd min max p1 p5 p10 p25 p50 p75 p90 p95 p99 sum var cv "
        "semean skewness kurtosis iqr range; optional `by` group variable; sample per-variable or listwise). "
        "kind='correlation': Pearson or Spearman matrix of `vars` with p-values and N (sample pairwise or "
        "listwise; correction none / bonferroni / sidak). kind='regression': one column per stored estimate in "
        "`estimates` (names from `estimates store`; omit for the active e()); fit models with stata_run first. "
        "Estimation samples are compared row by row (e(sample)); differences are flagged, never fixed silently. "
        "`if_` accepts only simple conditions (variables, numbers, quoted text, comparisons, & | ! and "
        "parentheses); build a marker variable with stata_run for anything else. The reply includes the table as "
        "Markdown for clients without the panel."
    ),
)
async def stata_table(
    kind: Literal["summary", "correlation", "regression"],
    ctx: Context,
    vars: Annotated[list[str] | None, Field(description="summary / correlation: variable names (no wildcards).")] = None,  # noqa: A002
    by: Annotated[str | None, Field(description="summary: group variable (statistics per group + total).")] = None,
    stats: Annotated[list[str] | None, Field(description="summary: statistic columns in order "
                                                         "(default n mean sd min max).")] = None,
    method: Literal["pearson", "spearman"] = "pearson",
    sample: Annotated[Literal["pairwise", "listwise", "per-variable"] | None, Field(
        description="correlation: pairwise (default) or listwise; summary: per-variable (default) or listwise."
    )] = None,
    correction: Literal["none", "bonferroni", "sidak"] = "none",
    estimates: Annotated[list[str] | None, Field(description="regression: stored estimates names, one column "
                                                             "each (default: the active e()).")] = None,
    model_labels: Annotated[list[str] | None, Field(description="regression: column titles.")] = None,
    if_: Annotated[str | None, Field(description="Restricted if condition, e.g. 'foreign == 1 & year >= 2010'.")] = None,
    level: Annotated[float, Field(description="regression: confidence level for CIs.", ge=10, le=99.99)] = 95,
    view: Annotated[dict | None, Field(description="Initial view: mode browse|paper, decimals 0-6, paren "
                                                   "se|t|p|ci|none, stars {on, thresholds}, triangle "
                                                   "lower|upper|full, matrix_view table|heatmap.")] = None,
    mode: Annotated[Literal["auto", "panel", "browser"], Field(
        description="auto: panel when the client supports MCP Apps, else a local browser link; browser: always "
                    "a local browser link.")] = "auto",
) -> CallToolResult:
    recipe = kind
    args: dict[str, Any] = {"vars": vars, "by": by, "stats": stats, "method": method, "correction": correction,
                            "estimates": estimates, "labels": model_labels, "if_": if_, "level": level,
                            "sample": sample if not (kind == "summary" and sample == "pairwise") else None}
    if kind == "correlation" and sample == "per-variable":
        args["sample"] = "pairwise"
    try:
        spec, _ = await make_table(recipe, args, opened=True)
    except guard.KitInputError as exc:
        return _input_error(exc)
    except SessionReset as exc:
        return _reset_result(exc)
    except WorkerError as exc:
        if exc.kind in ("KitInputError", "ValueError"):
            return _input_error(exc)
        return _worker_error_result(exc, "stata_table")
    where, support = client_ui.route(ctx, mode, "stata_table")
    sc: dict[str, Any] = {"status": "ok", "spec": spec, "view": view or {}, **_state(),
                          "mock": session.mock_info() if ENGINE == "mock" else None}
    text = text_reply(spec, view)
    if where == "browser":
        try:
            from .panel_tools import browser_server

            b = await browser_server()
            link = b.issue_link("/kit", spec["id"])
            sc["browser"] = {"url": link["url"], "expires_in_s": link["expires_in_s"]}
            how = client_ui.handoff(b, link, "table", "stata_table", support, mode)
            sc = client_ui.lead(sc, "open_in_browser", how)
            text = how + "\n\n" + text
        except Exception as exc:  # noqa: BLE001
            log.exception("companion browser server failed")
            text += f"\n(The local browser link could not be created: {exc})"
    elif where == "panel+hint":
        text += "\n" + client_ui.hint_line("stata_table")
        sc = client_ui.lead(sc, "panel_hint", client_ui.hint_line("stata_table"))
    return _result(text, sc)


# ------------------------------------------------------------------------ panel tools ----
_SID = Annotated[str | None, Field(description="The panel's Stata session id (checked on every call).",
                                   max_length=64)]


@apps.tool(resource_uri=KIT_UI_URI, visibility=["app"], name="kit_data",
           description="(App-only) Re-run the table's read-only recipe with changed recipe options (variables, "
                       "statistics, group, method, sample, correction, estimates, labels, level); returns a new spec.")
async def kit_data(spec_id: str, session_id: _SID = None, patch: dict | None = None) -> CallToolResult:
    gate = _gate("kit_data", session_id, {"spec_id": spec_id, "patch": patch})
    if gate:
        return gate
    ent = store.get(spec_id)
    if ent is None:
        return _result(f"Result expired / 结果已失效，请重新生成 {spec_id} (the server may have restarted)",
                       {"status": "not_found", **_state()}, is_error=True)
    if is_graph(ent["spec"]):
        bad = sorted(set(patch or {}) - {"name"})
        if bad:
            return _input_error(guard.KitInputError(f"cannot change {', '.join(bad)} of a graph view"))
        try:
            spec = await graph_spec((patch or {}).get("name", ent["spec"]["name"]), opened=store.current == spec_id)
        except guard.KitInputError as exc:
            return _input_error(exc)
        except SessionReset as exc:
            return _reset_result(exc)
        except WorkerError as exc:
            return _worker_error_result(exc, "kit_data")
        return _result(f"graph view {spec['id']} (replaces {spec_id})", {"status": "ok", "spec": spec,
                                                                        "replaces": spec_id, **_state()})
    recipe = ent["spec"]["recipe"]
    chart = is_chart(ent["spec"])
    if chart and recipe in chart_guard.NO_RERUN:
        return _input_error(guard.KitInputError("this chart cannot be re-run from the panel; ask Claude to draw it again"))
    allowed = chart_guard.CHART_KEYS[recipe] if chart else RECIPE_KEYS[recipe]
    if chart and recipe == "mediation":
        # the panel may re-fit a mediation diagram with the same fixed sem template;
        # only variable roles, the level and the restricted if can change (validated again by chart_guard)
        allowed = chart_guard.MEDIATION_PATCH
    bad = sorted(set(patch or {}) - set(allowed))
    if bad:
        return _input_error(guard.KitInputError(f"cannot change {', '.join(bad)} of a {recipe} "
                                                f"{'chart' if chart else 'table'}"))
    args = {**ent["args"], **(patch or {})}
    try:
        if chart:
            spec, _ = await make_chart(recipe, args, opened=store.current == spec_id)
        else:
            spec, _ = await make_table(recipe, args, opened=store.current == spec_id)
    except guard.KitInputError as exc:
        return _input_error(exc)
    except SessionReset as exc:
        return _reset_result(exc)
    except WorkerError as exc:
        if exc.kind in ("KitInputError", "ValueError", "MockError", "MockUnsupported"):
            return _input_error(exc)
        return _worker_error_result(exc, "kit_data")
    return _result(f"table {spec['id']} (replaces {spec_id})", {"status": "ok", "spec": spec, "replaces": spec_id,
                                                                 **_state()})


@apps.tool(resource_uri=KIT_UI_URI, visibility=["app"], name="kit_spec",
           description="(App-only) A stored spec by id, or the table opened last (spec_id omitted).")
async def kit_spec(spec_id: str | None = None, session_id: _SID = None) -> CallToolResult:
    gate = _gate("kit_spec", session_id, {"spec_id": spec_id}, need_worker=False)
    if gate:
        return gate
    sid = spec_id or store.current
    ent = store.get(sid) if sid else None
    if ent is None:
        if session.session_id is None:
            return _result("no table in this process", {"status": "no_session", **_state()}, is_error=True)
        return _result("no table has been opened" if not spec_id else f"Result expired / 结果已失效，请重新生成 {spec_id}",
                       {"status": "not_found", "spec": None, **_state()})
    return _result(f"table {sid}", {"status": "ok", "spec": ent["spec"], "current": store.current,
                                    "opened_at": store.opened_at, **_state()})


@apps.tool(resource_uri=KIT_UI_URI, visibility=["app"], name="kit_vars",
           description="(App-only) Variables in memory (name, label, string or numeric, value label) for pickers.")
async def kit_vars(session_id: _SID = None) -> CallToolResult:
    gate = _gate("kit_vars", session_id, {})
    if gate:
        return gate
    try:
        res, _, _ = await session.call("kit", {"recipe": "vars"}, timeout=60)
    except SessionReset as exc:
        return _reset_result(exc)
    except WorkerError as exc:
        return _worker_error_result(exc, "kit_vars")
    return _result(f"{len(res['vars'])} variables", {"status": "ok", **res, **_state()})


@apps.tool(resource_uri=KIT_UI_URI, visibility=["app"], name="kit_estimates",
           description="(App-only) Names of stored estimates (estimates dir) and the active e(cmd).")
async def kit_estimates(session_id: _SID = None) -> CallToolResult:
    gate = _gate("kit_estimates", session_id, {})
    if gate:
        return gate
    try:
        res, _, _ = await session.call("kit", {"recipe": "estimates"}, timeout=60)
    except SessionReset as exc:
        return _reset_result(exc)
    except WorkerError as exc:
        return _worker_error_result(exc, "kit_estimates")
    return _result(f"stored estimates: {' '.join(res['names']) or 'none'}", {"status": "ok", **res, **_state()})


def _name_for(spec: dict) -> str:
    if is_chart(spec):
        base = f"chart_{spec.get('recipe')}"
    else:
        base = {"summary": "summary_statistics", "correlation": "correlation_matrix",
                "regression": "regression_table"}.get(spec.get("recipe"), "table")
    return f"{base}_{time.strftime('%Y%m%d_%H%M')}"


async def _do_source(ent: dict, vars_: list[str] | None, out: dict, target, snapshot: bool, overwrite: bool,
                     write: bool):
    """Data source of a do-file export (shared by tables and charts): snapshot / unchanged .dta / placeholder."""
    from .export_tools import ExportError, _snapshot_path

    same_data = ent["session_id"] == session.session_id and ent["epoch"] == session.epoch
    meta = None
    expect = (ent["session_id"], ent["epoch"])
    if not same_data and write and snapshot:
        raise ExportError("Session or epoch changed. Recreate result / 请重新生成结果再保存快照")
    if same_data and ENGINE != "mock":
        if vars_ is None:
            vres, _, _ = await session.call("kit", {"recipe": "vars"}, timeout=60, expect=expect)
            vars_ = [v["name"] for v in vres["vars"]]
        meta, _, _ = await session.call("es_export_meta", {"vars": vars_}, timeout=300, expect=expect)
    src = es_dofile.data_source(meta, None, epoch_ok=same_data)
    needed = src["kind"] == "placeholder" and same_data and ENGINE != "mock"
    out["snapshot_needed"] = needed
    out["snapshot_vars"] = len(vars_ or [])
    out["snapshot_N"] = (meta or {}).get("N")
    out["data_source"] = src
    if not same_data:
        out["notes"].append(f"commands ran since this result, data equality unconfirmed (epoch {ent['epoch']} -> {session.epoch}); "
                            "load the data used for it by hand")
    snap = None
    if target is not None and needed and snapshot:
        snap = _snapshot_path(target)
        if snap.exists() and not overwrite:
            raise ExportError(f"{snap} already exists (set overwrite to replace it)")
    if write and target is not None and snap is not None:
        meta, _, _ = await session.call("es_export_meta", {"vars": vars_, "snapshot_path": str(stage(snap)),
                                                           "overwrite": overwrite}, timeout=300, expect=expect)
        src = es_dofile.data_source(meta, str(snap))
        out["snapshot_path"] = str(snap)
    return meta, src, needed


@publish
async def export(spec_id: str, *, view: dict | None, fmt: str, lang: str, path: str | None, write: bool,
                 overwrite: bool, snapshot: bool, content: bool, siunitx: bool, figure: str | None = None,
                 size: str = "single") -> dict:
    from .export_tools import ExportError, _check_path, _default_dir

    ent = store.get(spec_id)
    if ent is None:
        raise ExportError(f"unknown table or chart {spec_id} (the server may have restarted)")
    spec = ent["spec"]
    if is_graph(spec):
        return await graph_export(spec_id, spec, fmt=fmt, path=path, write=write, overwrite=overwrite, content=content)
    chart = is_chart(spec)
    fmts = CHART_FORMATS if chart else FORMATS
    if fmt not in fmts:
        raise ExportError(f"format {fmt!r} is not available for this {'chart' if chart else 'table'}")
    if size not in ("single", "double"):
        raise ExportError("size must be single or double")
    target = _check_path(path, overwrite, fmts[fmt]) if path else None
    out: dict[str, Any] = {"format": fmt, "spec_id": spec_id, "suggested_name": _name_for(spec), "written": False,
                           "path": None, "snapshot_path": None, "snapshot_needed": False, "notes": []}
    data: bytes
    origin = {"session_id": ent["session_id"], "epoch": ent["epoch"]}
    if fmt == "do":
        vars_ = chart_export.needed_vars(spec) if chart else kdofile.needed_vars(spec)
        meta, src, needed = await _do_source(ent, vars_, out, target, snapshot, overwrite, write)
        if chart:
            code = chart_export.dofile(spec, raw=ent.get("raw"), rs=ent["rs"], meta=meta, source=src, origin=origin,
                                       no_snapshot=needed and not snapshot, size=size, lang=lang,
                                       view=view if isinstance(view, dict) else None)
        else:
            code = kdofile.build(spec, rs=ent["rs"], meta=meta, source=src, origin=origin,
                                 no_snapshot=needed and not snapshot)
        out["text"] = code
        data = code.encode("utf-8")
        out["default_dir"] = _default_dir(meta)
    elif chart and fmt in ("svg", "png"):
        out["default_dir"] = _default_dir(None)
        if not write:
            out["bytes"] = 0
            return out
        if fmt == "svg":
            data = (figure or "").encode("utf-8")
            if not data.lstrip().startswith(b"<svg"):
                raise ExportError("figure is not an SVG document")
        else:
            try:
                data = base64.b64decode(figure or "", validate=True)
            except ValueError:
                raise ExportError("figure is not base64") from None
            if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ExportError("figure is not a PNG image")
        if len(data) > MAX_FIGURE_BYTES:
            raise ExportError("figure too large")
    elif chart and fmt == "pdf":
        out["default_dir"] = _default_dir(None)
        if ENGINE == "mock":
            raise ExportError("The Mock engine runs no Stata, so it cannot draw the PDF (graph export). Export SVG or "
                              "PNG, or run the do-file in Stata.")
        if not write:
            out["bytes"] = 0
            return out
        if target is None:
            raise ExportError("write needs a path")
        import uuid

        tag = f"__sa_fig_{uuid.uuid4().hex[:8]}"
        tmp = stage(target)
        code = chart_export.figure_code(spec, size=size, lang=lang, frame=tag, gname=tag, export=tmp.as_posix(),
                                        view=view if isinstance(view, dict) else None)
        await session.call("es_figure_pdf", {"code": code, "frame": tag, "gname": tag, "path": str(tmp)},
                           timeout=180, expect=(ent["session_id"], ent["epoch"]))
        if not tmp.exists():
            raise ExportError("Stata did not write the PDF")
        out.update(written=True, path=str(target), bytes=tmp.stat().st_size)
        return out
    elif chart:  # csv
        out["text"] = chart_export.chart_csv(spec)
        data = out["text"].encode("utf-8")
        out["default_dir"] = _default_dir(None)
    else:
        lay = layout.layout(spec, view, lang)
        if fmt == "docx":
            data = exporters.to_docx(lay)
        elif fmt == "xlsx":
            data = exporters.to_xlsx(lay, exporters.data_rows(spec))
        elif fmt == "tex":
            out["text"] = exporters.to_latex(lay, siunitx=siunitx)
            data = out["text"].encode("utf-8")
        elif fmt == "md":
            out["text"] = exporters.to_md(lay)
            data = out["text"].encode("utf-8")
        else:
            out["text"] = exporters.to_csv(spec)
            data = out["text"].encode("utf-8")
        out["default_dir"] = _default_dir(None)
    if content and fmt in ("docx", "xlsx"):
        out["content_b64"] = base64.b64encode(data).decode("ascii")
    out["bytes"] = len(data)
    if write:
        if target is None:
            raise ExportError("write needs a path")
        stage(target).write_bytes(data)
        out.update(written=True, path=str(target))
        log.info("%s exported as %s: %s", spec_id, fmt, target)
    return out


@apps.tool(resource_uri=KIT_UI_URI, visibility=["app"], name="kit_export",
           description="(App-only) Export a table (docx / xlsx / tex / md / csv / do) or a chart (svg / png drawn "
                       "by the panel and passed as `figure`; pdf drawn by Stata; csv = chart data; do = paper-figure "
                       "do-file) or a Stata graph of the Graph Viewer (png / svg / pdf by graph export). write=false: suggested folder and name (+ text / content for a download); "
                       "write=true writes to `path` after the user confirmed it in the export dialog. Never "
                       "overwrites unless overwrite=true.")
async def kit_export(
    spec_id: str,
    format: Literal["docx", "xlsx", "tex", "md", "csv", "do", "svg", "png", "pdf"],  # noqa: A002
    session_id: _SID = None,
    view: dict | None = None,
    lang: Literal["en", "zh"] = "en",
    path: str | None = None,
    write: bool = False,
    overwrite: bool = False,
    snapshot: bool = True,
    content: bool = False,
    siunitx: bool = False,
    figure: Annotated[str | None, Field(description="svg / png: the panel's figure (SVG text or PNG base64).",
                                        max_length=MAX_FIGURE_BYTES * 2)] = None,
    size: Literal["single", "double"] = "single",
) -> CallToolResult:
    from .export_tools import ExportError

    ent0 = store.get(spec_id)
    gate = _gate("kit_export", session_id, {"spec_id": spec_id}, need_worker=format in ("do", "pdf") or ent0 is None
                 or is_graph(ent0["spec"]))
    if gate:
        return gate
    try:
        r = await export(spec_id, view=view, fmt=format, lang=lang, path=path, write=write, overwrite=overwrite,
                         snapshot=snapshot, content=content, siunitx=siunitx, figure=figure, size=size)
    except (ExportError, guard.KitInputError) as exc:
        return _result(f"export failed: {exc}", {"status": "error", "message": str(exc), **_state()}, is_error=True)
    except SessionReset as exc:
        return _reset_result(exc)
    except WorkerError as exc:
        return _worker_error_result(exc, "kit_export")
    head = f"written: {r['path']}" if r["written"] else f"{format} ready ({r['bytes']} bytes)"
    return _result(head, {"status": "ok", **r, **_state()})


# ------------------------------------------------------------------------ Chart Kit ----
@apps.tool(
    resource_uri=KIT_UI_URI,
    name="stata_chart",
    description=(
        "Draw a chart for the user from the Stata session in an interactive panel: the FIRST CHOICE for every chart "
        "request (line, scatter, bar, histogram, density, coefficient plot, box plot, interval band, stacked area, "
        "spike, step / Kaplan-Meier survival, heatmap, pie, small multiples / scatter matrix, mediation diagram, "
        "SEM / gsem path diagram, network). Do not draw these yourself with stata_run graph commands + "
        "stata_graph_view: this tool's panel has the options the user expects (orientation, step / outline, "
        "confidence level, standardized coefficients, sampling notice, warnings), redraws without calling you, "
        "and exports SVG / PNG / PDF / chart-data CSV / a paper-figure do-file. Every number is computed by Stata "
        "(you say what to draw, never pass numbers). Read-only: data, variables, stored estimates, e() and r() "
        "are not changed (only kind='mediation' fits one sem, recorded, and restores the active estimates). "
        "Kinds and typical requests: " + chart_guide.index_text() + " "
        "Details. kind='line': y (1-4 variables, or one with `over`) against x; stat none|mean|sum|median per x "
        "value; optional fit on the full sample: linear|quadratic (turning point -b1/(2*b2) with a delta-method CI "
        "by nlcom)|spline (restricted cubic, options.knots 3-7)|lpoly (options degree, kernel, bwidth)|lowess, "
        "drawn with Stata's confidence band. kind='scatter': y vs x (optional over, fit); more than 20,000 points "
        "are sampled by Stata and the chart says so. kind='bar': stat mean|sum|count|median of y (1-4) by `over` "
        "(<= 40 categories), options.ci for means. kind='histogram': bins|width, start, scale "
        "density|fraction|frequency|percent, discrete, normal (Stata's twoway__histogram_gen = what histogram "
        "uses). kind='density': kdensity of y (1-4 or one with over), kernel, bwidth, n, normal. "
        "kind='point_interval': source='estimates' = coefficient plot of 1-4 stored estimates (names from "
        "`estimates store`; omit for the active e()), keep / drop terms, cons; source='data' = means of y with CIs "
        "by `over`. kind='box': y (1-4, or one with over <= 20 groups), quartiles and adjacent values as graph "
        "box. kind='band': interval band from data columns x, options lo + hi (+ y centre line, over <= 4 bands; "
        "missing lo/hi break the band). kind='area': stacked sum|mean of y by x and over (options.percent for "
        "shares). kind='spike' / kind='step': y vs x (stat none|mean|sum|count|median); kind='step' with "
        "options.source='km' (no y/x) = Kaplan-Meier survival of stset data by over with the CI band (sts "
        "generate; options.level). kind='heatmap': options.source='correlation' with y = 2-12 variables, or "
        "source='table' with options rows, cols and stat count|row_pct|col_pct|cell_pct|mean (mean needs y). "
        "kind='pie': shares of observations (or of sum of y) by over (<= 12). kind='facet': options.of = "
        "scatter|line|histogram|density + options.by (<= 9 panels, shared axes) with that kind's keys, or "
        "of='matrix' with y = 2-5 variables (scatter matrix). kind='mediation': y, x, options.mediators (1-3) and "
        "controls (0-6): fits sem now with a fixed template (recorded; the panel can re-fit it with other variables, same template), direct / indirect / total effects "
        "by estat teffects (delta method). kind='path': path diagram of a stored sem or gsem result (estimates = "
        "one name; options.standardized for sem). kind='network': options from, to (edge list variables), "
        "weight, directed; degrees by Stata, <= 150 nodes / 600 ties. One variable cannot take two roles (e.g. y "
        "and over). `if_` accepts only simple conditions (variables, numbers, quoted text, comparisons, & | ! and "
        "parentheses). stata_graph_view is only for showing a graph that already exists in Stata (one the user "
        "drew, or a Stata command the user asked for by name)."
    ),
)
async def stata_chart(
    kind: Annotated[Literal["line", "scatter", "bar", "histogram", "density", "point_interval", "box", "band", "area", "heatmap",
                  "pie", "spike", "step", "facet", "mediation", "path", "network"], Field(
        description="box = box plot (箱线图); band = interval band (区间带); area = stacked area (堆叠面积图); spike = "
                    "lollipop / needle (针状图); step = step chart or Kaplan-Meier survival with options.source='km' "
                    "(生存曲线); heatmap = correlation or two-way table heatmap (热力图); pie (饼图); facet = small "
                    "multiples or scatter matrix with options.of='matrix' (分面 / 散点矩阵); mediation (中介效应图); "
                    "path = sem / gsem path diagram (路径图); network (网络图); point_interval = coefficient plot "
                    "(系数图).")],
    ctx: Context,
    y: Annotated[list[str] | str | None, Field(description="Variable name(s) to draw (no wildcards).")] = None,
    x: Annotated[str | None, Field(description="line / scatter: the x variable.")] = None,
    over: Annotated[str | None, Field(description="Group variable: series (line / scatter / density, <= 4 integer "
                                                  "codes) or categories (bar / point_interval data).")] = None,
    stat: Annotated[Literal["none", "mean", "sum", "count", "median"] | None, Field(
        description="line: none|mean|sum|median per x value; bar: mean|sum|count|median.")] = None,
    fit: Annotated[str | dict | None, Field(description="line / scatter: none|linear|quadratic|spline|lpoly|lowess, "
                                                        "or {method, knots, degree, kernel, bwidth, n, level}.")] = None,
    options: Annotated[dict | None, Field(description="Other whitelisted options of the kind: bins, width, start, "
                                                      "scale, discrete, normal (histogram); kernel, bwidth, n, normal "
                                                      "(density); ci, level (bar); max_points (scatter); source, "
                                                      "keep, drop, cons, level (point_interval); lo, hi (band); "
                                                      "percent (area); source='km', level (step); source, rows, "
                                                      "cols (heatmap); of, by, cols (facet); mediators, controls, "
                                                      "level (mediation); standardized, level (path); from, to, "
                                                      "weight, directed (network).")] = None,
    estimates: Annotated[list[str] | str | None, Field(description="point_interval: stored estimates names (1-4; "
                                                                   "default the active e()); path: one sem / gsem "
                                                                   "result.")] = None,
    if_: Annotated[str | None, Field(description="Restricted if condition, e.g. 'soe == 1 & year >= 2018'.")] = None,
    view: Annotated[dict | None, Field(description="Initial view: orientation h|v (point_interval), ci true|false, "
                                                   "points true|false.")] = None,
    mode: Annotated[Literal["auto", "panel", "browser"], Field(
        description="auto: panel when the client supports MCP Apps, else a local browser link; browser: always "
                    "a local browser link.")] = "auto",
) -> CallToolResult:
    args: dict[str, Any] = {"y": y, "x": x, "over": over, "stat": stat, "fit": fit, "estimates": estimates,
                            "if_": if_}
    for k, v in (options or {}).items():
        if k in args and args[k] is not None:
            return _input_error(guard.KitInputError(f"option {k} is given twice"))
        args[k] = v
    args = {k: v for k, v in args.items() if v is not None}
    try:
        spec, _ = await make_chart(kind, args, opened=True)
    except guard.KitInputError as exc:
        return _input_error(exc)
    except SessionReset as exc:
        return _reset_result(exc)
    except WorkerError as exc:
        if exc.kind in ("KitInputError", "ValueError", "MockError", "MockUnsupported"):
            return _input_error(exc)
        return _worker_error_result(exc, "stata_chart")
    where, support = client_ui.route(ctx, mode, "stata_chart")
    sc: dict[str, Any] = {"status": "ok", "spec": spec, "view": view or {}, **_state(),
                          "mock": session.mock_info() if ENGINE == "mock" else None}
    text = charts.text_summary(spec) + "\n(" + chart_guide.kinds_line() + ")"
    sc["chart_kinds"] = list(guard_kinds())
    if where == "browser":
        try:
            from .panel_tools import browser_server

            b = await browser_server()
            link = b.issue_link("/kit", spec["id"])
            sc["browser"] = {"url": link["url"], "expires_in_s": link["expires_in_s"]}
            how = client_ui.handoff(b, link, "chart", "stata_chart", support, mode)
            sc = client_ui.lead(sc, "open_in_browser", how)
            text = how + "\n\n" + text
        except Exception as exc:  # noqa: BLE001
            log.exception("companion browser server failed")
            text += f"\n(The local browser link could not be created: {exc})"
    elif where == "panel+hint":
        text += "\n" + client_ui.hint_line("stata_chart")
        sc = client_ui.lead(sc, "panel_hint", client_ui.hint_line("stata_chart"))
    return _result(text, sc)


def guard_kinds() -> tuple[str, ...]:
    return chart_guard.CHART_KINDS


# ---------------------------------------------------------------------- Graph Viewer ----
# Shows a graph exactly as Stata drew it (graph export; nothing is redrawn). Same panel as the
# Kit (kind "graph.native"), so the export dialog, theme, language and session gate are shared; the image is an
# <img> with a data: URL (scripts inside the SVG never run). r() and the current graph are kept.
GRAPH_FORMATS = {"png": ".png", "svg": ".svg", "pdf": ".pdf"}
GRAPH_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,31}$")
MAX_RENDER_BYTES = 12 * 1024 * 1024


def is_graph(spec: dict) -> bool:
    return spec.get("kind") == "graph.native"


def _gv_tmp(fmt: str) -> Path:
    d = Path(tempfile.gettempdir()) / "stata-apps" / f"gv-{os.getpid()}"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{uuid.uuid4().hex[:12]}.{fmt}"


def _check_graph_name(name) -> str | None:
    if name is None:
        return None
    if not isinstance(name, str) or not GRAPH_NAME.fullmatch(name):
        raise guard.KitInputError(f"invalid graph name {name!r}")
    return name


async def graph_spec(name: str | None, *, opened: bool = False) -> dict:
    name = _check_graph_name(name)
    res, sid, ep = await session.call("graph", {"action": "list", "describe": name or "."}, timeout=60)
    names, cur = res["graphs"], res["current"]
    if name is not None and name not in names:
        raise guard.KitInputError(f"graph {name!r} is not in memory" + (f"; graphs: {', '.join(names)}" if names else
                                                                        "; there is no graph in memory yet"))
    target = name or cur
    spec = {"spec_version": specs.SPEC_VERSION, "kind": "graph.native", "id": specs.new_id("gv"), "recipe": "graph",
            "title": specs.T(f"Graph {target}", f"图 {target}") if target else specs.T("No graph yet", "还没有图"),
            "subtitle": None, "warnings": [],
            "notes": [specs.T("Drawn by Stata itself and shown as is (graph export); nothing is redrawn.",
                              "由 Stata 自己画出，原样显示（graph export），没有重画。")] if target else [],
            "provenance": {"session_id": sid, "epoch": ep, "stata_version": None, "data": {},
                           "commands": [f"graph display {target}", "graph export"] if target else [],
                           "source": "graph export", "sample": {"rule": None, "n": None, "n_range": None}},
            "args": {"name": name}, "results_id": None, "name": target, "graphs": names, "current": cur,
            "command": res.get("command") if (name is None or name == target) else None}
    if ENGINE == "mock":
        spec["warnings"].append(dict(MOCK_WARNING))
    store.put(spec, None, {"name": name}, opened=opened)
    return spec


async def render_graph(name: str, fmt: str, *, width: int | None = None, path: Path | None = None, expect=None) -> Path:
    """graph export of ``name`` to ``path`` (default: a temporary file); r() and the current graph are kept."""
    target = path or _gv_tmp(fmt)
    await session.call("graph", {"action": "export", "name": name, "path": str(target), "format": fmt,
                                 "width": width, "restore_current": True}, timeout=120, expect=expect)
    if not target.exists():
        raise guard.KitInputError("Stata did not write the graph")
    return target


async def graph_export(spec_id: str, spec: dict, *, fmt: str, path: str | None, write: bool, overwrite: bool,
                       content: bool) -> dict:
    from .export_tools import ExportError, _check_path, _default_dir

    if fmt not in GRAPH_FORMATS:
        raise ExportError(f"format {fmt!r} is not available for a Stata graph (png / svg / pdf)")
    name = spec.get("name")
    if not name:
        raise ExportError("there is no graph to export")
    target = _check_path(path, overwrite, GRAPH_FORMATS[fmt]) if path else None
    out: dict[str, Any] = {"format": fmt, "spec_id": spec_id, "suggested_name": f"{name}_{time.strftime('%Y%m%d_%H%M')}",
                           "written": False, "path": None, "snapshot_path": None, "snapshot_needed": False, "notes": [],
                           "default_dir": _default_dir(None)}
    if content and not write:
        tmp = await render_graph(name, fmt, width=2000 if fmt == "png" else None)
        data = tmp.read_bytes()
        tmp.unlink(missing_ok=True)
        out.update(content_b64=base64.b64encode(data).decode("ascii"), bytes=len(data))
        if fmt == "svg":
            out["text"] = data.decode("utf-8", errors="replace")
        return out
    if not write:
        out["bytes"] = 0
        return out
    if target is None:
        raise ExportError("write needs a path")
    tmp = stage(target)
    await render_graph(name, fmt, width=2000 if fmt == "png" else None, path=tmp,
                       expect=(spec["provenance"]["session_id"], spec["provenance"]["epoch"]))
    out.update(written=True, path=str(target), bytes=tmp.stat().st_size)
    log.info("graph %s exported as %s: %s", name, fmt, target)
    return out


@apps.tool(
    resource_uri=KIT_UI_URI,
    name="stata_graph_view",
    description=(
        "Show a graph that ALREADY EXISTS in Stata's memory (one the user drew, a do-file drew, or a Stata graph "
        "command the user asked for by name) in a panel: fit to width / 100% / 200%, drag, full screen, switch "
        "between graphs, export PNG / SVG / PDF by Stata's graph export. Not the way to make a new chart: for a "
        "new chart call stata_chart, which draws line, scatter (+ fits), bar, histogram, density, coefficient "
        "plots, box plots, interval bands, stacked areas, spikes, step / Kaplan-Meier curves, heatmaps "
        "(correlation, row / column %), pies, small multiples, scatter matrices, mediation diagrams, sem / gsem "
        "path diagrams and networks with panel options and exports. Use stata_graph to save a Stata graph to a "
        "file yourself. name: the graph name (default: the current graph). Clients without the panel get a PNG "
        "preview. Nothing is redrawn and r() / the current graph are not changed."
    ),
)
async def stata_graph_view(
    ctx: Context,
    name: Annotated[str | None, Field(description="Graph name in memory (default: the current graph).")] = None,
    mode: Annotated[Literal["auto", "panel", "browser"], Field(
        description="auto: panel when the client supports MCP Apps, else a local browser link; browser: always a "
                    "local browser link.")] = "auto",
) -> CallToolResult:
    try:
        spec = await graph_spec(name, opened=True)
    except guard.KitInputError as exc:
        return _input_error(exc)
    except SessionReset as exc:
        return _reset_result(exc)
    except WorkerError as exc:
        if exc.kind in ("ValueError", "MockError", "MockUnsupported"):
            return _input_error(exc)
        return _worker_error_result(exc, "stata_graph_view")
    pv = spec["provenance"]
    head = f"[stata-apps session {pv['session_id']} | data epoch {pv['epoch']}]"
    sc_hint = None
    if not spec["name"]:
        text = (f"{head} No graph in memory yet. To make a chart for the user, call stata_chart (it draws the chart "
                "in its own panel); stata_graph_view only shows graphs Stata already has.")
    else:
        text = (f"{head} Showing Stata graph {spec['name']} (graphs in memory: {', '.join(spec['graphs'])}). The "
                "user can zoom, switch graphs and export PNG / SVG / PDF in the panel.")
        kind = chart_guide.hint_for_command(spec.get("command"))
        if kind:
            text += (f"\nNote: this graph was drawn with `{(spec.get('command') or '')[:80]}`. For a chart you make "
                     f"for the user, stata_chart kind {kind} draws it in its own panel (options, warnings, exports) "
                     "without stata_run; use that next time unless the user asked for this Stata command.")
            sc_hint = kind
        else:
            sc_hint = None
    where, support = client_ui.route(ctx, mode, "stata_graph_view")
    sc: dict[str, Any] = {"status": "ok", "spec": spec, **_state()}
    if spec["name"] and sc_hint:
        sc["chart_kit_hint"] = {"kind": sc_hint, "command": spec.get("command")}
    content: list[Any] = []
    if where == "browser":
        try:
            from .panel_tools import browser_server

            b = await browser_server()
            link = b.issue_link("/kit", spec["id"])
            sc["browser"] = {"url": link["url"], "expires_in_s": link["expires_in_s"]}
            how = client_ui.handoff(b, link, "graph", "stata_graph_view", support, mode)
            sc = client_ui.lead(sc, "open_in_browser", how)
            text = how + "\n\n" + text
        except Exception as exc:  # noqa: BLE001
            log.exception("companion browser server failed")
            text += f"\n(The local browser link could not be created: {exc})"
    elif where == "panel+hint":
        text += "\n" + client_ui.hint_line("stata_graph_view")
        sc = client_ui.lead(sc, "panel_hint", client_ui.hint_line("stata_graph_view"))
    if spec["name"] and support != "yes":  # clients that may lack the panel still see the graph
        try:
            p = await render_graph(spec["name"], "png", width=1000)
            data = p.read_bytes()
            p.unlink(missing_ok=True)
            if len(data) <= 4_000_000:
                content.append(ImageContent(type="image", data=base64.b64encode(data).decode("ascii"),
                                            mime_type="image/png"))
        except Exception as exc:  # noqa: BLE001
            log.warning("graph preview failed: %s", exc)
    sc["preview_included"] = bool(content)
    return CallToolResult(content=[TextContent(type="text", text=text), *content], structured_content=sc)


@apps.tool(resource_uri=KIT_UI_URI, visibility=["app"], name="gv_render",
           description="(App-only) Graph Viewer: graph `name` as SVG text (lossless zoom) or a 2000 px PNG (base64), by "
                       "Stata's graph export; r() and the current graph are kept.")
async def gv_render(name: str, format: Literal["svg", "png"] = "svg", session_id: _SID = None) -> CallToolResult:  # noqa: A002
    gate = _gate("gv_render", session_id, {"name": name})
    if gate:
        return gate
    try:
        _check_graph_name(name)
        p = await render_graph(name, format, width=2000 if format == "png" else None)
        data = p.read_bytes()
        p.unlink(missing_ok=True)
    except guard.KitInputError as exc:
        return _input_error(exc)
    except SessionReset as exc:
        return _reset_result(exc)
    except WorkerError as exc:
        if exc.kind in ("ValueError", "MockError", "MockUnsupported"):
            return _input_error(exc)
        return _worker_error_result(exc, "gv_render")
    if len(data) > MAX_RENDER_BYTES:
        return _input_error(guard.KitInputError("the graph is too large to show"))
    return _result(f"graph {name} as {format} ({len(data)} bytes)",
                   {"status": "ok", "name": name, "format": format, "bytes": len(data),
                    "data_b64": base64.b64encode(data).decode("ascii"), **_state()})


@apps.tool(resource_uri=KIT_UI_URI, visibility=["app"], name="gv_list",
           description="(App-only) Graph Viewer: names of the graphs in memory and the current one.")
async def gv_list(session_id: _SID = None) -> CallToolResult:
    gate = _gate("gv_list", session_id, {})
    if gate:
        return gate
    try:
        res, _, _ = await session.call("graph", {"action": "list"}, timeout=60)
    except SessionReset as exc:
        return _reset_result(exc)
    except WorkerError as exc:
        return _worker_error_result(exc, "gv_list")
    return _result(f"{len(res['graphs'])} graph(s)", {"status": "ok", **res, **_state()})


def api_routes() -> dict[str, Any]:
    """Companion browser endpoints of the Kit panel (/api/kit/<op>): the same coroutines as the tools."""
    from . import panel_tools as pt
    from . import pick_tools as pk

    return {"data": kit_data, "spec": kit_spec, "vars": kit_vars, "estimates": kit_estimates, "export": kit_export,
            "gv_render": gv_render, "gv_list": gv_list,
            "prefs": pt.es_prefs, "pick_folder": pk.sa_pick_folder, "reveal": pk.sa_reveal}


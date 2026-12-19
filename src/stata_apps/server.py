"""stdio MCP server (main process). Never imports PyStata.

All Stata work is delegated to the worker subprocess through ``StataSession``.
NOTE (lesson learned): do not replace ``sys.stdout`` here. The SDK's
``stdio_server()`` itself moves the real stdout to a private fd and points
fd 1 at stderr while serving; replacing sys.stdout would make it serve
JSON-RPC on stderr.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp.server.apps import Apps
from mcp.server.mcpserver import MCPServer
from mcp_types import CallToolResult, ImageContent, TextContent
from pydantic import Field

from . import __version__
from . import event_study as es
from .config import DEFAULT_TIMEOUT_S, MAX_OUTPUT_CHARS
from .kit.chart_guard import CHART_KINDS
from .jobs import JobManager
from .session import SessionReset, StaleRequest, StataSession, WorkerError

log = logging.getLogger("stata_apps.server")

# STATA_APPS_DEV=1 registers the developer-only tools (es_estimate, es_fixed_sample) and allows `serve --http`.
DEV_MODE = os.environ.get("STATA_APPS_DEV") == "1"

ES_UI_URI = "ui://stata-apps/event-study.html"
ES_UI_FILE = Path(__file__).with_name("ui") / "event_study.html"
_PLACEHOLDER_HTML = (
    "<!doctype html><html><head><meta charset='utf-8'><title>Event Study Lab</title></head>"
    "<body><p>stata-apps v" + __version__ + ": the Event Study Lab panel was not found in the package "
    "(src/stata_apps/ui/event_study.html). Rebuild it with `npm run build` in frontend/.</p></body></html>"
)


def _load_ui() -> str:
    try:
        return ES_UI_FILE.read_text(encoding="utf-8")
    except OSError:
        log.warning("panel HTML missing: %s", ES_UI_FILE)
        return _PLACEHOLDER_HTML


ENGINE = os.environ.get("STATA_APPS_ENGINE", "stata").strip().lower()
if ENGINE == "mock":
    # No Stata: recorded real-Stata snapshots behind the same interface (see mock_engine.py).
    from .mock_engine import MockSession

    session: Any = MockSession()
else:
    ENGINE = "stata"
    session = StataSession()
jobs = JobManager(session)


# ----------------------------------------------------------------- helpers ----
def _result(text: str, structured: dict, *, is_error: bool = False) -> CallToolResult:
    if not text.strip():
        text = "(no output)"
    return CallToolResult(content=[TextContent(type="text", text=text)], structured_content=structured, is_error=is_error)


def _session_header(sid: str | None, epoch: int | None) -> str:
    return f"[stata-apps session {sid} | data epoch {epoch}]"


def _reset_result(exc: SessionReset) -> CallToolResult:
    return _result(
        f"SESSION RESET: {exc}",
        {"status": "session_reset", "old_session_id": exc.old_session, "session_id": exc.new_session,
         "epoch": session.epoch, "message": str(exc)},
        is_error=True,
    )


def _worker_error_result(exc: WorkerError, what: str) -> CallToolResult:
    return _result(
        f"{_session_header(session.session_id, session.epoch)}\n{what} failed ({exc.kind}): {exc}",
        {"status": "error", "kind": exc.kind, "message": str(exc), "detail": exc.detail,
         "session_id": session.session_id, "epoch": session.epoch},
        is_error=True,
    )


def _compact(obj: Any, limit: int = 6000) -> str:
    s = json.dumps(obj, ensure_ascii=False, indent=1, default=str)
    return s if len(s) <= limit else s[:limit] + f"\n... [{len(s) - limit} more characters in structuredContent]"


class OutputStore:
    """Full text of long stata_run outputs (written by the worker only when it exceeds the budget)."""

    KEEP = 20

    def __init__(self) -> None:
        self.dir = Path(tempfile.gettempdir()) / "stata-apps" / f"out-{os.getpid()}"
        self._n = 0
        self._lock = threading.Lock()
        self.files: dict[str, tuple[Path, int]] = {}

    def new(self) -> tuple[str, Path]:
        with self._lock:
            self._n += 1
            n = self._n
        self.dir.mkdir(parents=True, exist_ok=True)
        return f"o{n}", self.dir / f"o{n}.log"

    def keep(self, out_id: str, path: str, total: int) -> None:
        self.files[out_id] = (Path(path), total)
        while len(self.files) > self.KEEP:
            old = next(iter(self.files))
            p, _ = self.files.pop(old)
            p.unlink(missing_ok=True)

    def read(self, out_id: str, offset: int, n: int) -> tuple[str, int]:
        p, _ = self.files[out_id]
        text = p.read_text(encoding="utf-8", errors="replace")
        return text[offset:offset + n], len(text)

    def cleanup(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)


outputs = OutputStore()


# ------------------------------------------------------------------- tools ----
apps = Apps()
# The Apps extension is consumed when MCPServer is constructed, so app tools are
# registered first and MCPServer is created at the bottom of this module.
_core_tools = []


def _core_tool(**kw):
    def deco(fn):
        _core_tools.append((fn, kw))
        return fn
    return deco



_HELP_RE = re.compile(r"^\s*h(?:e(?:lp?)?)?\s+\S")


@_core_tool(
    name="stata_run",
    description=(
        "Run Stata code in the persistent Stata session (one command, several lines, or a do-file). "
        "State (data, variables, frames, stored results) persists between calls. This is trusted local "
        "code execution, exactly like typing into Stata. Returns the Stata output, the return code, the "
        "session id and the data epoch (incremented by every stata_run, also failed ones; not by `help`). "
        "On an error: r() code, Stata's message, the failing command and its line in `code`, and a hint. "
        "Long output is cut in the middle; the full text is kept and can be read with stata_output. "
        "`help <command>` returns the help file as plain text. To make a chart or table for the user, use "
        "stata_chart / stata_table instead of graph commands here (they open an interactive panel); write graph "
        "commands with stata_run only when the user asks for a Stata graph command or a do-file."
    ),
)
async def stata_run(
    code: Annotated[str | None, Field(description="Stata code; may span several lines.")] = None,
    dofile: Annotated[str | None, Field(description="Path of a .do file to run instead of code.")] = None,
    timeout_s: Annotated[int | None, Field(description="Kill and reset the session after this many seconds.")] = None,
    max_output_chars: Annotated[int | None, Field(description="Output budget (default 20000, max 200000); the "
                                                              "middle is cut when exceeded.")] = None,
) -> CallToolResult:
    if bool(code) == bool(dofile):
        return _result("Give exactly one of `code` or `dofile`.", {"status": "invalid_arguments"}, is_error=True)
    if dofile is not None:
        p = Path(dofile)
        if '"' in dofile or not p.is_file():
            return _result(f"do-file not found: {dofile}", {"status": "invalid_arguments"}, is_error=True)
        dofile = str(p.resolve())
    limit = max(500, min(int(max_output_chars or MAX_OUTPUT_CHARS), 200_000))
    is_help = bool(code) and "\n" not in code.strip() and bool(_HELP_RE.match(code))
    out_id, spill = outputs.new()
    try:
        res, sid, epoch = await session.call(
            "run", {"code": code, "dofile": dofile, "max_output_chars": limit, "spill_path": str(spill)},
            timeout=float(timeout_s or DEFAULT_TIMEOUT_S), bump_epoch=not is_help)
    except SessionReset as exc:
        return _reset_result(exc)
    except WorkerError as exc:
        return _worker_error_result(exc, "stata_run")
    status = "ok" if res["rc"] == 0 else "stata_error"
    head = _session_header(sid, epoch)
    ei = res.get("error_info")
    if res["rc"]:
        where = ""
        if ei and ei.get("command"):
            where = (f" at line {ei['line']}" if ei.get("line") else "") + f": `{ei['command']}`"
            if ei.get("in_block"):
                where += " (inside this block)"
        head += f"\nStata error r({res['rc']}){where}\n  message: {res['error']}"
        if ei and ei.get("hint"):
            head += f"\n  hint: {ei['hint']}"
    if res["truncated"]:
        if res.get("full_output_path"):
            outputs.keep(out_id, res["full_output_path"], res["output_chars_total"])
            head += (f"\n(output truncated: {res['output_chars_total']} characters in total, the middle is cut below. "
                     f"Full text: stata_output(output_id='{out_id}', offset=0, max_chars=20000), or rerun with a "
                     "larger max_output_chars.)")
        else:
            head += f"\n(output truncated: {res['output_chars_total']} characters in total)"
    for n in res.get("notes") or []:
        head += f"\nnote: {n}"
    structured = {"status": status, "session_id": sid, "epoch": epoch, **res,
                  "output_id": out_id if res.get("full_output_path") else None}
    structured.pop("full_output_path", None)
    return _result(f"{head}\n{res['output']}", structured, is_error=bool(res["rc"]))


@_core_tool(
    name="stata_output",
    description=(
        "Read the full text of a long stata_run output that was truncated (stata_run says output_id when it "
        "cut something). Page through it with offset and max_chars. Does not run Stata."
    ),
)
async def stata_output(
    output_id: str,
    offset: Annotated[int, Field(description="Character offset to start from.")] = 0,
    max_chars: Annotated[int, Field(description="Characters to return (max 100000).")] = 20000,
) -> CallToolResult:
    try:
        text, total = outputs.read(output_id, max(0, int(offset)), max(1, min(int(max_chars), 100_000)))
    except KeyError:
        return _result(f"unknown output_id {output_id!r} (only the last {OutputStore.KEEP} long outputs are kept)",
                       {"status": "not_found"}, is_error=True)
    end = offset + len(text)
    more = (f"\n... [{total - end} more characters: stata_output(output_id='{output_id}', offset={end})]"
            if end < total else "\n[end of output]")
    return _result(f"[output {output_id}: characters {offset}-{end} of {total}]\n{text}{more}",
                   {"status": "ok", "output_id": output_id, "offset": offset, "end": end, "total": total})


@_core_tool(
    name="stata_graph",
    description=(
        "Stata graphs in memory. action='list': the graph names (and the current one). action='export': save "
        "graph `name` (default: the current graph) as PNG, SVG or PDF to `path` (absolute; default: a temporary "
        "folder) and return the path; a PNG preview is returned as an image so it can be shown in the chat. "
        "Existing files are kept unless replace=true. For a new chart for the user, call stata_chart (all common "
        "kinds incl. box, band, area, spike, Kaplan-Meier, heatmap, pie, facet / scatter matrix, mediation, path, "
        "network); this tool is for graphs Stata already has."
    ),
)
async def stata_graph(
    action: Literal["list", "export"] = "list",
    name: Annotated[str | None, Field(description="Graph name (default: the current graph).")] = None,
    path: Annotated[str | None, Field(description="Absolute output path; the extension must match format.")] = None,
    format: Annotated[Literal["png", "svg", "pdf"] | None, Field(  # noqa: A002
        description="Output format (default: from the path's extension, else png).")] = None,
    width: Annotated[int | None, Field(description="PNG width in pixels (default: Stata's).", ge=100, le=8000)] = None,
    replace: bool = False,
    preview: Annotated[bool, Field(description="Return a PNG preview as image content.")] = True,
) -> CallToolResult:
    if action == "list":
        try:
            res, sid, epoch = await session.call("graph", {"action": "list"}, timeout=60)
        except SessionReset as exc:
            return _reset_result(exc)
        except WorkerError as exc:
            return _worker_error_result(exc, "stata_graph")
        names = res["graphs"]
        txt = (f"{len(names)} graph(s) in memory: {', '.join(names)} (current: {res['current']})" if names
               else "No graphs in memory. Draw one with stata_run, e.g. `scatter y x, name(g1)`.")
        return _result(f"{_session_header(sid, epoch)}\n{txt}", {"status": "ok", "session_id": sid, "epoch": epoch, **res})
    fmt = format
    if path:
        ext = Path(path).suffix.lower().lstrip(".")
        if fmt is None:
            fmt = ext if ext in ("png", "svg", "pdf") else None
        if fmt is None or ext != fmt:
            return _result("path must end with .png, .svg or .pdf matching `format`",
                           {"status": "invalid_arguments"}, is_error=True)
        p = Path(path)
        if not p.is_absolute() or not p.parent.is_dir():
            return _result(f"path must be absolute and its folder must exist: {path}",
                           {"status": "invalid_arguments"}, is_error=True)
        if p.exists() and not replace:
            return _result(f"{p} already exists (set replace=true to overwrite it)",
                           {"status": "invalid_arguments"}, is_error=True)
    else:
        fmt = fmt or "png"
        gdir = Path(tempfile.gettempdir()) / "stata-apps" / f"graphs-{os.getpid()}"
        gdir.mkdir(parents=True, exist_ok=True)
        p = gdir / f"{name or 'graph'}-{len(list(gdir.iterdir())) + 1}.{fmt}"
    prev = None
    if preview:
        pdir = Path(tempfile.gettempdir()) / "stata-apps" / f"graphs-{os.getpid()}"
        pdir.mkdir(parents=True, exist_ok=True)
        prev = pdir / f"preview-{len(list(pdir.iterdir())) + 1}.png"
    args = {"action": "export", "name": name, "path": str(p), "format": fmt, "width": width,
            "preview_path": str(prev) if prev else None}
    try:
        res, sid, epoch = await session.call("graph", args, timeout=120)
    except SessionReset as exc:
        return _reset_result(exc)
    except WorkerError as exc:
        return _worker_error_result(exc, "stata_graph")
    txt = (f"{_session_header(sid, epoch)}\nExported graph {res['name']} as {fmt.upper()} to {res['path']} "
           f"({res['bytes']} bytes)." + ("" if path else " (No path was given: this is a temporary file; pass "
                                                        "`path` to save it in the project.)"))
    content: list[Any] = [TextContent(type="text", text=txt)]
    pp = res.get("preview_path")
    if pp and Path(pp).is_file():
        data = Path(pp).read_bytes()
        if len(data) <= 4_000_000:
            content.append(ImageContent(type="image", data=base64.b64encode(data).decode("ascii"),
                                        mime_type="image/png"))
    structured = {"status": "ok", "session_id": sid, "epoch": epoch, **res, "preview_included": len(content) > 1}
    return CallToolResult(content=content, structured_content=structured)


@_core_tool(
    name="stata_inspect",
    description=(
        "Read-only structured view of the Stata session: what='data' (current frame, N, variables, "
        "sort order, datasignature), 'variables' (details for `names`), 'e' or 'r' (stored results "
        "with scalars, macros and matrices). Does not change data, e() or r() and does not bump the epoch."
    ),
)
async def stata_inspect(
    what: Literal["data", "variables", "e", "r"] = "data",
    names: Annotated[list[str] | None, Field(description="Variable names for what='variables'.")] = None,
) -> CallToolResult:
    try:
        res, sid, epoch = await session.call("inspect", {"what": what, "names": names or []}, timeout=120)
    except SessionReset as exc:
        return _reset_result(exc)
    except WorkerError as exc:
        return _worker_error_result(exc, "stata_inspect")
    structured = {"status": "ok", "session_id": sid, "epoch": epoch, **res}
    return _result(f"{_session_header(sid, epoch)}\n{_summarize_inspect(res)}", structured)


def _summarize_inspect(res: dict) -> str:
    what = res.get("what")
    if what == "data":
        vs = ", ".join(v["name"] for v in res["variables"][:60])
        more = " ..." if len(res["variables"]) > 60 or res.get("variables_truncated") else ""
        return (f"frame {res['frame']} (frames: {' '.join(res['frames'] or [])}); N={res['N']}, k={res['k']}; "
                f"sorted by: {' '.join(res['sortedby']) or '(not sorted)'}; datasignature={res.get('datasignature')}; "
                f"changed={res['changed']}\nvariables: {vs}{more}")
    if what in ("e", "r"):
        lines = [f"{what}() scalars: " + ", ".join(f"{k}={v}" for k, v in res["scalars"].items()),
                 f"{what}() macros: " + ", ".join(f"{k}={v!r}" for k, v in res["macros"].items()),
                 f"{what}() matrices: " + ", ".join(
                     f"{k}[{m.get('rows')}x{m.get('cols')}]" for k, m in res["matrices"].items())]
        if what == "e" and not res["macros"].get("cmd"):
            lines.insert(0, "(no estimation results in e())")
        return "\n".join(lines)
    return _compact(res)


@_core_tool(
    name="stata_session",
    description=(
        "Status of the Stata worker session (session id, data epoch, worker pid, Stata version), or "
        "action='reset' to kill the worker and start a fresh, empty Stata session (all data is lost)."
    ),
)
async def stata_session(action: Literal["status", "reset"] = "status") -> CallToolResult:
    if action == "reset":
        try:
            res = await session.restart("reset requested via stata_session")
        except WorkerError as exc:
            return _worker_error_result(exc, "reset")
        return _result(
            f"Stata session reset. Old session {res['old_session_id']} -> new session {res['session_id']} "
            f"(epoch {res['epoch']}). All data and stored results were cleared.",
            {"status": "reset", **res})
    st = await session.status()
    if st["worker_dead_pending_reset"]:
        txt = (f"The Stata worker of session {st['session_id']} has died (exit code {st['worker_exit_code']}). "
               "The next request will start a new session; all data is lost.")
    elif not st["worker_started"]:
        txt = "No Stata session yet: the worker starts on the first stata_run / stata_inspect call."
    else:
        info = st["stata"] or {}
        txt = (f"{_session_header(st['session_id'], st['epoch'])} worker pid {st['worker_pid']} alive; "
               f"Stata {info.get('stata_version')} ({info.get('edition')}); resets so far: {st['resets']}.")
    return _result(txt, {"status": "ok", **st})


def _stale_result(exc: StaleRequest) -> CallToolResult:
    # Built for older data: not run. The UI should refresh and resubmit.
    return _result(
        f"Stale request: built for session {exc.req_sid} epoch {exc.req_epoch}, but the current state is "
        f"session {exc.sid} epoch {exc.epoch}. The data may have changed; refresh and resubmit.",
        {"status": "stale", "request_session_id": exc.req_sid, "request_epoch": exc.req_epoch,
         "session_id": exc.sid, "epoch": exc.epoch}, is_error=True)


def _fmt_coefs(res: dict) -> list[str]:
    if res.get("withheld"):
        return ["  (estimates withheld: under-identified; extra normalised periods "
                f"{res['identification'].get('extra_normalized_periods')})"]
    tag = " [exploratory]" if res.get("exploratory") else ""
    return [f"  {c['rel_time']:>4}: " + (f"omitted ({c.get('omitted_reason')})" if c["omitted"] else
            f"{c['coef']:.6g} (se {c['se']:.4g}) [{c['ci_low']:.4g}, {c['ci_high']:.4g}]{tag}")
            for c in res["coefficients"]]


def _fmt_warnings(ws: list[dict]) -> str:
    return ("\nwarnings: " + " | ".join(f"[{w['code']}] {w['en']}" for w in ws)) if ws else ""


def _fmt_fit(res: dict) -> str:
    pt = res.get("pretrend_test")
    return (f"{res['command']}\nN={res['N']} clusters={res['N_clust']} singletons={res['num_singletons']} "
            f"df_r={res['df_r']} t_crit={res['t_crit']:.4f}\n" + "\n".join(_fmt_coefs(res))
            + (f"\npre-trend F={pt['F']:.4g} p={pt['p']:.4g}" if pt else ""))


_SPEC_DOC = ("Event window: lead_min..lag_max (default {lo}..{hi}), base period (default {base}); endpoints "
             "'bin' (default: D_lead_min = 1{{rel<=lead_min}}, D_lag_max = 1{{rel>=lag_max}}) or 'trim' (treated "
             "obs outside the window excluded). Never-treated units (first_treat missing) are always kept. "
             "Observations are identified by unit + time. Defaults: absorb unit+time, cluster by unit.").format(lo=es.DEFAULT_LEAD_MIN, hi=es.DEFAULT_LAG_MAX,
                                                                  base=es.DEFAULT_BASE)


_ALLOW_DOC = ("Advanced switch. Default false: when the fit is under-identified (event-time dummies dropped as "
              "collinear) the estimates are withheld and only reasons and remedies are returned. True releases "
              "the raw numbers, labelled exploratory (the panel never plots them).")


from . import panel_tools  # noqa: E402,F401  (registers stata_event_study and the panel-only job tools)
from . import export_tools  # noqa: E402,F401  (do-file export: stata_event_study_export, es_export_do)
from . import figure_tools  # noqa: E402,F401  (publication figure: es_figure)
from . import pick_tools  # noqa: E402,F401  (panel-only: sa_pick_folder, sa_reveal)
from . import kit_tools  # noqa: E402  (Kit: stata_table + panel-only kit_* tools, shared chart.html panel)

if DEV_MODE:  # early synchronous tools; tests only (the module is not shipped in the wheel)
    try:
        from . import dev_tools  # noqa: E402,F401
    except ImportError:
        log.warning("STATA_APPS_DEV=1 but the developer-only tools are not installed (source checkout only)")

apps.add_html_resource(ES_UI_URI, _load_ui(), name="event-study-lab", title="Event Study Lab", prefers_border=True)
apps.add_html_resource(kit_tools.KIT_UI_URI, kit_tools.load_kit_ui(), name="stata-apps-kit", title="stata-apps · Charts & Tables",
                       prefers_border=True)

INSTRUCTIONS = (
    "Stata through MCP. Charts: call stata_chart for every chart the user asks for (" + ", ".join(CHART_KINDS) + "; "
    "box plots, Kaplan-Meier curves, heatmaps, pies, scatter matrices, mediation and sem / gsem path diagrams "
    "included); do not draw them with stata_run graph commands + stata_graph_view. Tables: stata_table. "
    "stata_graph_view only shows graphs that already exist in Stata. If a tool's description you hold looks older "
    "than this list, trust this list: the server was updated."
)
mcp = MCPServer("stata-apps", version=__version__, instructions=INSTRUCTIONS, extensions=[apps])
for _fn, _kw in _core_tools:
    mcp.tool(**_kw)(_fn)


def serve(http_port: int | None = None) -> None:
    """stdio by default. ``http_port`` is only for browser-host tests (ext-apps basic-host): loopback, CORS
    limited to the basic-host origin. It is not the companion-browser mode."""
    try:
        if http_port is None:
            from .buildinfo import describe as _build

            log.info("stata-apps %s serving MCP on stdio (pid %d)", _build(), os.getpid())
            mcp.run("stdio")
        else:
            import uvicorn
            from starlette.middleware.cors import CORSMiddleware

            origins = os.environ.get("STATA_APPS_TEST_ORIGINS", "http://localhost:8080").split(",")
            app = CORSMiddleware(mcp.streamable_http_app(), allow_origins=origins, allow_methods=["*"],
                                 allow_headers=["*"], expose_headers=["mcp-session-id", "mcp-protocol-version"])
            log.info("stata-apps %s serving MCP on http://127.0.0.1:%d/mcp (test mode, pid %d)", __version__,
                     http_port, os.getpid())
            uvicorn.run(app, host="127.0.0.1", port=http_port, log_level="warning")
    finally:
        session.shutdown()
        outputs.cleanup()

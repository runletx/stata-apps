"""Event Study Lab: the model-visible opener and the panel-only (``visibility: ["app"]``) job tools.

Imported at the bottom of ``server.py`` (after ``apps``/``session``/``jobs`` exist and before
``MCPServer`` is constructed, because the Apps extension is read at construction time).

Panel protocol (shared with the HTTP transport, same JSON shapes):

* ``stata_event_study`` (model) validates the panel definition in Stata and opens the panel
  (``_meta.ui.resourceUri``). Its structuredContent is the panel's open config.
* ``es_submit`` / ``es_submit_fixed`` return ``{job_id, state}`` at once.
* ``es_job`` returns the job state (and the result when done), plus the current session id, epoch and
  whether the worker is alive, so the panel can detect a reset.
* ``es_pin_baseline`` pins a finished estimate as the baseline (or unpins); ``es_history`` returns the
  linear in-session spec history, the baseline and the open config.
* ``es_critical_value`` is the fallback when the panel cannot compute a t critical value itself.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context
from mcp_types import CallToolResult
from pydantic import Field

from . import client_ui
from . import event_study as es
from .config import DEFAULT_TIMEOUT_S
from .jobs import ROLE_KEYS, SPEC_KEYS
from .server import (ENGINE, ES_UI_URI, _core_tool, _load_ui, _reset_result, _result, _worker_error_result, apps, jobs, session)
from .session import SessionReset, WorkerError

log = logging.getLogger("stata_apps.panel")
_browser = None  # BrowserServer, started on first use (same process, same event loop, same worker)


def engine_name() -> str:
    return ENGINE


async def browser_server(port: int = 0):
    """The companion HTTP server of this MCP process (started lazily, loopback, random port)."""
    global _browser
    from .browser import BrowserServer, api_routes

    if _browser is None:
        from . import kit_tools

        _browser = BrowserServer(_load_ui, api_routes(), engine=ENGINE,
                                 pages={"/kit": (kit_tools.load_kit_ui, kit_tools.api_routes())})
    await _browser.ensure_started(port)
    return _browser

_REQ = "Request bookkeeping: panel instance id, request version (Latest-Wins), session id and data epoch."


def _state() -> dict:
    return {"session_id": session.session_id, "epoch": session.epoch, "worker_alive": session.alive(),
            "engine": ENGINE}


# --------------------------------------------------------------- opener ----
@apps.tool(
    resource_uri=ES_UI_URI,
    name="stata_event_study",
    description=(
        "Open the interactive Event Study Lab (TWFE event study with reghdfe) on the data currently in the "
        "Stata session. Give the outcome, unit id, time and first-treatment-time variables (first_treat is "
        "missing for never-treated units); optionally a 0/1 treatment indicator `treat` (used only to check "
        "that treatment is absorbing), a candidate set of control variables, and extra fixed-effect / "
        "cluster candidates. The variables are checked first; then the user explores specifications in the "
        "panel (controls, fixed effects, clustering, window, bin/trim endpoints, fixed vs dynamic sample, "
        "baseline pinning). Panel interactions do not come back to you as messages; the panel updates your "
        "context with a short summary of the specification the user settled on."
    ),
)
async def stata_event_study(
    outcome: str,
    id: str,  # noqa: A002
    time: str,  # noqa: A002 - shadows the module only inside this function
    first_treat: Annotated[str, Field(description="First treatment time; missing for never-treated units.")],
    ctx: Context,
    treat: Annotated[str | None, Field(description="Optional 0/1 treatment indicator (absorbing check).")] = None,
    controls: Annotated[list[str] | None, Field(
        description="Candidate control variables shown as checkboxes (default: numeric variables in the data, "
                    f"at most {es.MAX_AUTO_CONTROL_CANDIDATES}). None is selected initially.")] = None,
    fe_candidates: Annotated[list[str] | None, Field(
        description="Extra fixed-effect variables offered besides unit and time.")] = None,
    cluster_candidates: Annotated[list[str] | None, Field(
        description="Extra clustering variables offered besides the unit id.")] = None,
    mode: Annotated[Literal["auto", "panel", "browser"], Field(
        description="auto (default): embedded panel when the client supports MCP Apps, otherwise a local browser "
                    "link; browser: always return a local browser link (for clients without embedded UI); "
                    "panel: embedded panel only.")] = "auto",
) -> CallToolResult:
    args = {"outcome": outcome, "id": id, "time": time, "first_treat": first_treat, "treat": treat,
            "controls": controls, "fe_candidates": fe_candidates, "cluster_candidates": cluster_candidates}
    where, support = client_ui.route(ctx, mode, "stata_event_study")
    use_browser = where == "browser"
    res = await open_lab(args)
    if isinstance(res, CallToolResult):
        return res
    cfg, lines = res
    if use_browser:
        try:
            b = await browser_server()
            link = b.issue_link()
        except Exception as exc:  # noqa: BLE001
            log.exception("companion browser server failed")
            lines.append(f"(The local browser link could not be created: {exc})")
        else:
            cfg = {**cfg, "browser": {"url": link["url"], "expires_in_s": link["expires_in_s"]}}
            how = (client_ui.handoff(b, link, "Event Study Lab", "stata_event_study", support, mode)
                   + "\nIn the browser the user's selections do not come back to you automatically: call "
                     "stata_event_study_status to read what the user has settled on.")
            lines.insert(0, how)
            cfg = client_ui.lead(cfg, "open_in_browser", how)
    elif where == "panel+hint" or mode == "auto":
        # "unknown" adds the hint; a client that declared MCP Apps keeps the line it always had
        lines.append(client_ui.hint_line("stata_event_study"))
        if where == "panel+hint":
            cfg = client_ui.lead(cfg, "panel_hint", client_ui.hint_line("stata_event_study"))
    return _result("\n".join(lines), cfg)


async def open_lab(args: dict) -> tuple[dict, list[str]] | CallToolResult:
    """Validate the panel definition in Stata and register it as the current open config."""
    treat = args.get("treat")
    try:
        es.validate({k: args[k] for k in ROLE_KEYS})  # format check before starting Stata
        res, sid, ep = await session.call("es_open", args, timeout=float(DEFAULT_TIMEOUT_S))
    except es.ESInputError as exc:
        return _result(f"Event Study Lab not opened: {exc}", {"status": "invalid_arguments", "message": str(exc)},
                       is_error=True)
    except SessionReset as exc:
        return _reset_result(exc)
    except WorkerError as exc:
        if exc.kind == "ESInputError":
            return _result(f"Event Study Lab not opened: {exc}",
                           {"status": "invalid_arguments", "message": str(exc)}, is_error=True)
        return _worker_error_result(exc, "stata_event_study")
    cfg = {"status": "ok", "session_id": sid, "epoch": ep, **res, "open_id": "o-" + uuid.uuid4().hex[:10],
           "engine": ENGINE, "mock": session.mock_info() if ENGINE == "mock" else None}
    jobs.opened(cfg)
    r, pn = res["roles"], res["panel"]
    never = pn["n_units_never_treated"]
    lines = [
        f"Event Study Lab opened for {r['outcome']} (unit {r['id']}, time {r['time']}, first treatment "
        f"{r['first_treat']}) on frame {res['frame']}: {res['N']} obs, {pn['n_units_treated']} treated units in "
        f"{len(pn['cohorts'])} cohort(s), {never} never-treated units. Session {sid}, data epoch {ep}.",
        f"Defaults: window {es.DEFAULT_LEAD_MIN}..{es.DEFAULT_LAG_MAX} (endpoints binned), base "
        f"{es.DEFAULT_BASE}, unit + time FE, clustered by unit, 95% CI. The panel estimates the default "
        "specification now; the user adjusts it there.",
    ]
    if ENGINE == "mock":
        lines.insert(0, "MOCK ENGINE: no Stata is running. Results are snapshots recorded earlier with real Stata "
                        "on a bundled test dataset; they are not live results on the user's data.")
    if res["control_candidates"]:
        lines.append("Control candidates: " + ", ".join(res["control_candidates"]) + ".")
    notes = []
    if not treat:
        notes.append("no treat indicator: absorbing treatment is assumed and reversals cannot be checked")
    if never == 0:
        notes.append("no never-treated units")
    if not res["unit_time_unique"]:
        notes.append(f"{r['id']} {r['time']} is not unique (fixed-sample mode will refuse)")
    if notes:
        lines.append("Notes: " + "; ".join(notes) + ".")
    lines.append("Do not describe estimates you have not seen; the panel will update your context with a summary.")
    return cfg, lines


@_core_tool(
    name="stata_event_study_status",
    description=(
        "What the user currently has in the Event Study Lab (embedded panel or browser): the last summary the "
        "panel pushed (specification, N, pre-trend test, coefficients), the in-session specification history "
        "and the pinned baseline. Read-only; does not run Stata. Use it in browser mode, where the panel cannot "
        "update your context by itself."
    ),
)
async def stata_event_study_status() -> CallToolResult:
    hist = jobs.get_history()
    bl = jobs.get_baseline()
    ctx = jobs.panel_context
    lines = []
    if jobs.open_config is None:
        lines.append("No Event Study Lab has been opened in this session.")
    if ctx:
        lines.append(f"Last panel summary ({ctx['at']}, via {ctx['source']}):\n{ctx['text']}")
    elif jobs.open_config is not None:
        lines.append("The panel has not reported a result yet.")
    if hist:
        lines.append(f"Specification history ({len(hist)}): " + "; ".join(
            f"#{h['seq']} controls={','.join(h['spec'].get('controls') or []) or 'none'} "
            f"window={h['spec'].get('lead_min')}..{h['spec'].get('lag_max')} ({h['spec'].get('endpoints')}) "
            f"N={h['N']}" for h in hist[-8:]))
    if bl:
        lines.append(f"Pinned baseline: job {bl['job_id']} (N={(bl.get('result') or {}).get('N')}).")
    if ENGINE == "mock":
        lines.append("(Mock engine: recorded snapshots, not live Stata results.)")
    hist_small = [{k: v for k, v in h.items()} for h in hist]
    return _result("\n".join(lines), {"status": "ok", "panel_context": ctx, "history": hist_small,
                                      "baseline": ({k: bl[k] for k in ("job_id", "spec", "epoch", "pinned_at")}
                                                   if bl else None),
                                      "open_config": jobs.open_config, **_state()})


@_core_tool(
    name="stata_open_panel",
    description=(
        "Open a stata-apps panel in the user's default web browser on this computer. Use it when a panel tool "
        "(stata_table, stata_chart, stata_graph_view, stata_event_study) returned a local browser link and you "
        "have no browser tool of your own, or when the user says the link was already used or expired. url: the "
        "link the tool returned (default: the last one). Only links issued by this stata-apps server are opened; "
        "a used or expired link is replaced by a fresh single-use link for the same panel. Does not run Stata."
    ),
)
async def stata_open_panel(
    url: Annotated[str | None, Field(description="The http://127.0.0.1:<port>/... link a panel tool returned "
                                                 "(default: the last one).", max_length=400)] = None,
) -> CallToolResult:
    b = await browser_server()
    target = url or client_ui._last.get("url")
    if not target:
        return _result("No panel link has been issued in this session yet: call stata_table, stata_chart, "
                       "stata_graph_view or stata_event_study first.", {"status": "no_link"}, is_error=True)
    state, path = b.link_state(target)
    if state == "foreign":
        client_ui._append_routing_log("stata_open_panel: refused a link this server did not issue")
        return _result("Refused: only links issued by this stata-apps server (http://127.0.0.1:<its port>/lab or "
                       "/kit with its own single-use token) can be opened. Call the panel tool again for a link.",
                       {"status": "refused"}, is_error=True)
    fresh = state != "unused"
    if fresh:
        link = b.issue_link(path, b.link_spec(target))
        target = link["url"]
        client_ui._last.update(url=target, at=time.strftime("%H:%M:%S"), browser=b)
    opened = client_ui.open_in_default_browser(target, "stata_open_panel")
    sc = {"status": "opened" if opened else "not_opened", "fresh_link": fresh, "previous_state": state,
          "browser": {"url": target}}
    if not opened:
        text = ("The default browser could not be opened on this computer. Give the user this link to open "
                f"themselves (single-use, 10 minutes, 127.0.0.1 only):\n{target}")
        return _result(text, client_ui.lead(sc, "open_in_browser", text))
    text = ("Opened the panel in the user's default browser" + (
        f" with a fresh link (the previous one was {state})" if fresh else "") + ". Tell the user it is open "
            "there; do not open the link yourself as well (it is single-use).")
    return _result(text, client_ui.lead(sc, "message", text))


@apps.tool(
    resource_uri=ES_UI_URI, visibility=["app"], name="es_panel_context",
    description="(App-only) The panel stores a short summary of what the user settled on (read back by "
                "stata_event_study_status).",
)
async def es_panel_context(text: Annotated[str, Field(max_length=20000)],
                           source: Literal["browser", "mcp-apps"] = "mcp-apps") -> CallToolResult:
    jobs.panel_context = {"text": text, "source": source, "at": time.strftime("%H:%M:%S")}
    return _result("panel context stored", {"status": "ok", **_state()})


async def mock_open(dataset: Literal["main", "dgp", "no_never"]) -> CallToolResult:
    """Mock engine only (HTTP, not an MCP tool): switch the preset dataset and open the lab on it."""
    if ENGINE != "mock":
        return _result("not available", {"status": "error", "message": "mock engine only"}, is_error=True)
    from .mock_engine import load_snapshot

    await session.call("run", {"code": f"mock use {dataset}"}, bump_epoch=True)
    oa = load_snapshot(dataset)["open_args"]
    res = await open_lab(dict(oa))
    if isinstance(res, CallToolResult):
        return res
    cfg, lines = res
    return _result("\n".join(lines), cfg)


# ------------------------------------------------------------- submits ----
def _bookkeeping_ok(panel_id: Any, req_version: Any) -> str | None:
    if not isinstance(panel_id, str) or not (4 <= len(panel_id) <= 64):
        return "panel_id must be a string of 4-64 characters"
    if not isinstance(req_version, int) or req_version < 0:
        return "req_version must be a non-negative integer"
    return None


def _job_result(job, text: str) -> CallToolResult:
    return _result(text, {"status": "ok", **job.public(with_result=False), **_state()})


@apps.tool(
    resource_uri=ES_UI_URI, visibility=["app"], name="es_submit",
    description="(App-only) Submit one event-study estimate as an asynchronous job; returns job_id at once. "
                + _REQ,
)
async def es_submit(
    outcome: str,
    id: str,  # noqa: A002
    time: str,
    first_treat: str,
    panel_id: str,
    req_version: int,
    session_id: str,
    epoch: int,
    treat: str | None = None,
    controls: list[str] | None = None,
    absorb: list[str] | None = None,
    cluster: list[str] | None = None,
    lead_min: int = es.DEFAULT_LEAD_MIN,
    lag_max: int = es.DEFAULT_LAG_MAX,
    base: int = es.DEFAULT_BASE,
    endpoints: Literal["bin", "trim"] = es.DEFAULT_ENDPOINTS,
    allow_underidentified: bool = es.DEFAULT_ALLOW_UNDERIDENTIFIED,
    open_id: Annotated[str | None, Field(max_length=64)] = None,
) -> CallToolResult:
    bad = _bookkeeping_ok(panel_id, req_version)
    args = {"outcome": outcome, "id": id, "time": time, "first_treat": first_treat, "treat": treat,
            "controls": controls or [], "absorb": absorb, "cluster": cluster, "lead_min": lead_min,
            "lag_max": lag_max, "base": base, "endpoints": endpoints, "level": es.DEFAULT_LEVEL,
            "allow_underidentified": allow_underidentified}
    try:
        if bad:
            raise es.ESInputError(bad)
        es.validate(args)
    except es.ESInputError as exc:
        return _result(f"invalid request: {exc}", {"status": "invalid_arguments", "message": str(exc), **_state()},
                       is_error=True)
    job = jobs.submit("estimate", panel_id, req_version, args, session_id, epoch, open_id=open_id)
    return _job_result(job, f"job {job.job_id} {job.state} (panel {panel_id} v{req_version})")


@apps.tool(
    resource_uri=ES_UI_URI, visibility=["app"], name="es_submit_fixed",
    description="(App-only) Fixed-sample comparison of the pinned baseline and the given specification on one "
                "common sample (observations identified by unit + time); asynchronous job. " + _REQ,
)
async def es_submit_fixed(
    outcome: str,
    id: str,  # noqa: A002
    time: str,
    first_treat: str,
    panel_id: str,
    req_version: int,
    session_id: str,
    epoch: int,
    treat: str | None = None,
    controls: list[str] | None = None,
    absorb: list[str] | None = None,
    cluster: list[str] | None = None,
    lead_min: int = es.DEFAULT_LEAD_MIN,
    lag_max: int = es.DEFAULT_LAG_MAX,
    base: int = es.DEFAULT_BASE,
    endpoints: Literal["bin", "trim"] = es.DEFAULT_ENDPOINTS,
    allow_underidentified: bool = es.DEFAULT_ALLOW_UNDERIDENTIFIED,
    open_id: Annotated[str | None, Field(max_length=64)] = None,
) -> CallToolResult:
    bad = _bookkeeping_ok(panel_id, req_version)
    cur = {"controls": controls or [], "absorb": absorb, "cluster": cluster, "lead_min": lead_min,
           "lag_max": lag_max, "base": base, "endpoints": endpoints, "level": es.DEFAULT_LEVEL}
    roles = {"outcome": outcome, "id": id, "time": time, "first_treat": first_treat, "treat": treat}
    try:
        if bad:
            raise es.ESInputError(bad)
        es.validate({**roles, **cur})
        bl = jobs.get_baseline()
        if bl is None:
            raise es.ESInputError("fixed-sample mode compares with the pinned baseline: pin a baseline first")
        if {k: bl["args"].get(k) for k in ROLE_KEYS} != roles:
            raise es.ESInputError("the baseline was estimated with different outcome/unit/time/treatment variables")
        if bl.get("epoch") != epoch:
            raise es.ESInputError(f"the baseline was estimated on older data (epoch {bl.get('epoch')}, now {epoch}); "
                                  "pin a new baseline")
    except es.ESInputError as exc:
        return _result(f"invalid request: {exc}", {"status": "invalid_arguments", "message": str(exc), **_state()},
                       is_error=True)
    base_spec = {k: bl["args"].get(k) for k in SPEC_KEYS}
    args = {**roles, "allow_underidentified": allow_underidentified,
            "specs": [{**base_spec, "level": es.DEFAULT_LEVEL, "label": "baseline"}, {**cur, "label": "current"}]}
    job = jobs.submit("fixed", panel_id, req_version, args, session_id, epoch, spec={k: cur[k] for k in SPEC_KEYS},
                      open_id=open_id)
    return _job_result(job, f"fixed-sample job {job.job_id} {job.state} (panel {panel_id} v{req_version})")


# --------------------------------------------------------------- status ----
@apps.tool(
    resource_uri=ES_UI_URI, visibility=["app"], name="es_job",
    description="(App-only) State of an estimation job (waits up to wait_ms for it to finish); includes the "
                "result when done and the current session id / epoch / worker liveness.",
)
async def es_job(job_id: str, wait_ms: int = 1500) -> CallToolResult:
    job = await jobs.wait(job_id, max(0, int(wait_ms)))
    if job is None:
        return _result(f"unknown job {job_id} (the server may have restarted)",
                       {"status": "ok", "job_id": job_id, "state": "unknown", **_state()})
    return _result(f"job {job.job_id}: {job.state}", {"status": "ok", **job.public(), **_state()})


# ------------------------------------------------------ baseline/history ----
@apps.tool(
    resource_uri=ES_UI_URI, visibility=["app"], name="es_pin_baseline",
    description="(App-only) Pin a finished estimate (job_id) as the baseline of this session, or unpin "
                "(job_id omitted).",
)
async def es_pin_baseline(job_id: str | None = None) -> CallToolResult:
    if job_id is None:
        jobs.unpin()
        return _result("baseline cleared", {"status": "ok", "baseline": None, **_state()})
    try:
        bl = jobs.pin(job_id)
    except ValueError as exc:
        return _result(str(exc), {"status": "error", "message": str(exc), **_state()}, is_error=True)
    return _result(f"baseline pinned: job {job_id}", {"status": "ok", "baseline": bl, **_state()})


@apps.tool(
    resource_uri=ES_UI_URI, visibility=["app"], name="es_history",
    description="(App-only) Linear in-session specification history, the pinned baseline, the panel's open "
                "config and the current session id / epoch.",
)
async def es_history() -> CallToolResult:
    hist = jobs.get_history()
    return _result(f"{len(hist)} specification(s) in this session",
                   {"status": "ok", "history": hist, "baseline": jobs.get_baseline(),
                    "open_config": jobs.open_config, "counters": dict(jobs.counters), **_state()})


@apps.tool(
    resource_uri=ES_UI_URI, visibility=["app"], name="es_critical_value",
    description="(App-only) t critical value invttail(df, (1-level/100)/2) from Stata; fallback for the panel.",
)
async def es_critical_value(df: float, level: float) -> CallToolResult:
    try:
        res, sid, ep = await session.call("es_critical_value", {"df": df, "level": level}, timeout=60)
    except SessionReset as exc:
        return _reset_result(exc)
    except WorkerError as exc:
        return _worker_error_result(exc, "es_critical_value")
    return _result(f"t({df}) critical value at {level}%: {res['t_crit']}", {"status": "ok", **res, **_state()})


@apps.tool(
    resource_uri=ES_UI_URI, visibility=["app"], name="es_prefs",
    description="(App-only) Read or update the panel's user preferences (interface language ui_lang: auto / en / "
                "zh; paper-figure language figure_lang: en / zh). Stored in a local file; never runs Stata.",
)
async def es_prefs(ui_lang: Literal["auto", "en", "zh"] | None = None,
                   figure_lang: Literal["en", "zh"] | None = None) -> CallToolResult:
    from . import prefs

    try:
        cur = prefs.update({"ui_lang": ui_lang, "figure_lang": figure_lang})
    except OSError as exc:
        return _result(f"preferences not saved: {exc}", {"status": "error", "message": str(exc),
                                                          "prefs": prefs.load()}, is_error=True)
    return _result(f"preferences: {cur}", {"status": "ok", "prefs": cur})

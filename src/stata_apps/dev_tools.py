"""Developer-only tools, registered only when ``STATA_APPS_DEV=1``.

``es_estimate`` and ``es_fixed_sample`` are the synchronous entry points. The panel uses the async jobs
(``es_submit`` / ``es_job``); these stay for the test suites and are never exposed by a normal install.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp_types import CallToolResult
from pydantic import Field

from . import event_study as es
from .config import DEFAULT_TIMEOUT_S
from .server import (ES_UI_URI, _ALLOW_DOC, _SPEC_DOC, _fmt_fit, _fmt_warnings, _reset_result, _result,
                     _session_header, _stale_result, _worker_error_result, apps, session)
from .session import SessionReset, StaleRequest, WorkerError


@apps.tool(
    resource_uri=ES_UI_URI,
    visibility=["app"],
    name="es_estimate",
    description=(
        "(App-only) TWFE event-study estimation with reghdfe on the current data, computed in a "
        "temporary frame; the user's data, current frame and e()/r() are preserved. " + _SPEC_DOC
    ),
)
async def es_estimate(
    outcome: str,
    id: str,  # noqa: A002 - Stata vocabulary
    time: str,
    first_treat: str,
    treat: Annotated[str | None, Field(description="Optional 0/1 treatment indicator, checked to be absorbing "
                                                   "and consistent with first_treat.")] = None,
    controls: list[str] | None = None,
    absorb: list[str] | None = None,
    cluster: list[str] | None = None,
    lead_min: int = es.DEFAULT_LEAD_MIN,
    lag_max: int = es.DEFAULT_LAG_MAX,
    base: int = es.DEFAULT_BASE,
    endpoints: Literal["bin", "trim"] = es.DEFAULT_ENDPOINTS,
    level: float = es.DEFAULT_LEVEL,
    allow_underidentified: Annotated[bool, Field(description=_ALLOW_DOC)] = es.DEFAULT_ALLOW_UNDERIDENTIFIED,
    session_id: Annotated[str | None, Field(description="Session the request was built for.")] = None,
    epoch: Annotated[int | None, Field(description="Data epoch the request was built for.")] = None,
) -> CallToolResult:
    args = {"outcome": outcome, "id": id, "time": time, "first_treat": first_treat, "treat": treat,
            "controls": controls, "absorb": absorb, "cluster": cluster, "lead_min": lead_min, "lag_max": lag_max,
            "base": base, "endpoints": endpoints, "level": level, "allow_underidentified": allow_underidentified}
    try:
        expect = (session_id, epoch) if (session_id is not None or epoch is not None) else None
        res, sid, ep = await session.call("es_estimate", args, timeout=float(DEFAULT_TIMEOUT_S), expect=expect)
    except StaleRequest as exc:
        return _stale_result(exc)
    except SessionReset as exc:
        return _reset_result(exc)
    except WorkerError as exc:
        return _worker_error_result(exc, "es_estimate")
    txt = f"{_session_header(sid, ep)}\n{_fmt_fit(res)}{_fmt_warnings(res['warnings'])}"
    return _result(txt, {"status": "ok", "session_id": sid, "epoch": ep, **res})


@apps.tool(
    resource_uri=ES_UI_URI,
    visibility=["app"],
    name="es_fixed_sample",
    description=(
        "(App-only) Fixed-sample comparison of 2-8 event-study specifications: each spec is estimated, the "
        "common sample is the intersection of their e(sample) by observation id, every spec is re-estimated on "
        "it (singletons are still dropped; the common sample is shrunk iteratively until all e(sample) agree, "
        "otherwise the result is flagged 'fixed sample NOT achieved'). id/time/first_treat/treat are shared; "
        "each spec may set outcome, controls, absorb, cluster, lead_min, lag_max, base, endpoints, level, label."
    ),
)
async def es_fixed_sample(
    id: str,  # noqa: A002
    time: str,
    first_treat: str,
    specs: list[dict[str, Any]],
    outcome: str | None = None,
    treat: str | None = None,
    allow_underidentified: Annotated[bool, Field(description=_ALLOW_DOC)] = es.DEFAULT_ALLOW_UNDERIDENTIFIED,
    session_id: Annotated[str | None, Field(description="Session the request was built for.")] = None,
    epoch: Annotated[int | None, Field(description="Data epoch the request was built for.")] = None,
) -> CallToolResult:
    args = {"id": id, "time": time, "first_treat": first_treat, "treat": treat, "outcome": outcome, "specs": specs,
            "allow_underidentified": allow_underidentified}
    try:
        expect = (session_id, epoch) if (session_id is not None or epoch is not None) else None
        res, sid, ep = await session.call("es_fixed_sample", args, timeout=float(DEFAULT_TIMEOUT_S), expect=expect)
    except StaleRequest as exc:
        return _stale_result(exc)
    except SessionReset as exc:
        return _reset_result(exc)
    except WorkerError as exc:
        return _worker_error_result(exc, "es_fixed_sample")
    parts = [f"{_session_header(sid, ep)}\n{res['status_text']}: candidate N={res['candidate_N']}, "
             f"final common N={res['final_common_N']}, iterations={len(res['iterations'])}, e(N)={res['e_N']}"]
    for r in res["specs"]:
        parts.append(f"--- {r['label']}\n{_fmt_fit(r)}")
    ws = list(res["warnings"]) + [w for r in res["specs"] for w in r["warnings"]]
    seen, uniq = set(), []
    for w in ws:
        if w["code"] not in seen:
            seen.add(w["code"])
            uniq.append(w)
    return _result("\n".join(parts) + _fmt_warnings(uniq), {"status": "ok", "session_id": sid, "epoch": ep, **res})

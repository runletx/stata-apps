"""one contract, two engines.

The same request sequence (MCP tools over real stdio: opener, panel job tools, es_estimate, status) is sent
to the real engine (Stata 18) and to the Mock engine (recorded snapshots, CI). Every
response's *schema* (keys, nesting, JSON types) must be identical, and the Mock must also pass every
behavioural assertion of the contract (Latest-Wins, stale epoch, baseline / fixed sample, under-identified
gate, input validation).

``tests/contract/shapes.json`` is the reference schema written from a real-Stata run
(``STATA_APPS_UPDATE_SHAPES=1``); CI compares the Mock against it.
"""

from __future__ import annotations

import asyncio
import json
import os
import re

import pytest

from helpers import ARTIFACTS, ROOT, call, engine_env, mcp_client, text_of

DATA = (ROOT / "tests" / "data").as_posix()
SHAPES = ROOT / "tests" / "contract" / "shapes.json"
MAIN = {"outcome": "y", "id": "id", "time": "year", "first_treat": "g"}
NO_NEVER = {"outcome": "y", "id": "id", "time": "time", "first_treat": "g"}
ID_RE = re.compile(r"^([0-9a-f]{12}|mock-[0-9a-f]{7}|o-[0-9a-f]{10})$")


# ------------------------------------------------------------------------------------------ schema ----
def shape(v, key: str | None = None):
    """JSON schema of a value: dict -> {key: shape}, list -> sorted union of element shapes, scalars -> type.

    Dynamic dict keys (job ids used as keys of sample.compare) are normalised to "<id>". The one field that
    differs by engine on purpose is ``mock`` (null on the real engine, the Mock's notice/provenance object on
    the Mock); it is compared as the declared type "MockInfo|null"."""
    if key == "mock":
        return "MockInfo|null"
    if isinstance(v, dict):
        out = {}
        for k, x in v.items():
            kk = "<id>" if ID_RE.match(str(k)) else str(k)
            out[kk] = shape(x, kk)
        return out
    if isinstance(v, list):
        shapes = {json.dumps(shape(x), sort_keys=True) for x in v}
        return {"[]": sorted(json.loads(s) if s.startswith("{") else json.loads(s) for s in shapes)
                if len(shapes) <= 1 else sorted(shapes)}
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, (int, float)):
        return "number"
    if v is None:
        return "null"
    return "string"


def diff(a, b, path="$") -> list[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            if k not in a:
                out.append(f"{path}.{k}: only in second")
            elif k not in b:
                out.append(f"{path}.{k}: only in first")
            else:
                out += diff(a[k], b[k], f"{path}.{k}")
        return out
    return [] if a == b else [f"{path}: {json.dumps(a)[:120]} != {json.dumps(b)[:120]}"]


# ---------------------------------------------------------------------------------------- scenario ----
async def _wait(client, job_id: str) -> dict:
    for _ in range(400):
        _, j = await call(client, "es_job", {"job_id": job_id, "wait_ms": 1500})
        if j["state"] not in ("queued", "running"):
            return j
    raise TimeoutError(job_id)


def _sub(roles, st, panel, v, open_id=None, **spec):
    return {**roles, "panel_id": panel, "req_version": v, "session_id": st["session_id"], "epoch": st["epoch"],
            "absorb": [roles["id"], roles["time"]], "cluster": [roles["id"]], "open_id": open_id, **spec}


async def _load(client, engine: str, name: str) -> None:
    if engine == "mock":
        res, sc = await call(client, "stata_run", {"code": f"mock use {name}"})
    else:
        res, sc = await call(client, "stata_run", {
            "code": f'clear all\nimport delimited using "{DATA}/es_{name}.csv", clear asdouble'})
    assert sc["status"] == "ok", text_of(res)


async def contract(client, engine: str) -> dict:
    """The shared contract. Returns {step: structuredContent} for the schema comparison."""
    out: dict = {}
    await _load(client, engine, "main")
    res, cfg = await call(client, "stata_event_study", {**MAIN, "controls": ["x", "z"],
                                                       "cluster_candidates": ["state"], "mode": "panel"})
    assert not res.is_error, text_of(res)
    assert cfg["engine"] == engine and cfg["open_id"] and cfg["N"] == 3390
    assert (cfg["mock"] is None) == (engine == "stata")
    out["open"] = cfg
    oid = cfg["open_id"]
    st = {"session_id": cfg["session_id"], "epoch": cfg["epoch"]}

    _, ack = await call(client, "es_submit", _sub(MAIN, st, "p-contract", 1, oid))
    assert ack["state"] in ("queued", "running") and ack["engine"] == engine
    out["submit_ack"] = ack
    j = await _wait(client, ack["job_id"])
    assert j["state"] == "done" and j["result"]["N"] == 3388 and j["result"]["plot_allowed"]
    out["job_done"] = j
    _, pin = await call(client, "es_pin_baseline", {"job_id": ack["job_id"]})
    out["pin"] = pin

    _, ack = await call(client, "es_submit", _sub(MAIN, st, "p-contract", 2, oid, controls=["x"]))
    j = await _wait(client, ack["job_id"])
    assert j["state"] == "done" and j["result"]["N"] == 3161
    cmp = j["result"]["sample"]["compare"][pin["baseline"]["job_id"]]
    assert cmp == {"available": True, "same": False, "n_ref": 3388, "only_here": 0, "only_ref": 227}, cmp
    out["job_compare"] = j

    _, ack = await call(client, "es_submit_fixed", _sub(MAIN, st, "p-contract", 3, oid, controls=["x", "z"]))
    j = await _wait(client, ack["job_id"])
    assert j["state"] == "done" and j["result"]["sample_mode"] == "fixed" and j["result"]["achieved"]
    assert j["result"]["final_common_N"] == 3034
    out["job_fixed"] = j

    # Latest-Wins on the server: 5 quick submits, only the last one is the panel's answer
    ids = []
    for v, ctl in enumerate([["z"], ["x"], ["z"], ["x", "z"], []], start=10):
        _, a = await call(client, "es_submit", _sub(MAIN, st, "p-contract", v, oid, controls=ctl))
        ids.append(a["job_id"])
    js = [await _wait(client, i) for i in ids]
    assert js[-1]["state"] == "done" and js[-1]["superseded_by"] is None
    assert sum(x["state"] == "superseded" for x in js[:-1]) >= 3, [x["state"] for x in js]
    out["job_superseded"] = next(x for x in js if x["state"] == "superseded")
    # an older version arriving late is superseded on arrival
    _, a = await call(client, "es_submit", _sub(MAIN, st, "p-contract", 5, oid))
    assert a["state"] == "superseded"

    _, hist = await call(client, "es_history")
    assert all(h["open_id"] == oid for h in hist["history"]) and hist["baseline"]["job_id"] == pin["baseline"]["job_id"]
    out["history"] = hist
    res, d = await call(client, "es_estimate", {**MAIN, "controls": ["x"]})
    assert not res.is_error and d["N"] == 3161
    out["es_estimate"] = d
    _, cv = await call(client, "es_critical_value", {"df": 240, "level": 90})
    assert abs(cv["t_crit"] - 1.6512274) < 1e-6
    out["critical_value"] = cv
    # invalid input: a variable that does not exist
    _, ack = await call(client, "es_submit", _sub(MAIN, st, "p-contract", 20, oid, controls=["nope"]))
    j = await _wait(client, ack["job_id"])
    assert j["state"] == "error" and "not found" in j["error"]["message"] and j["error"]["kind"] == "ESInputError"
    out["job_error"] = j
    res, bad = await call(client, "es_submit", _sub(MAIN, st, "p-contract", 21, oid, controls=["x;drop"]))
    assert res.is_error and bad["status"] == "invalid_arguments"
    out["submit_invalid"] = bad

    # the data changes (any stata_run bumps the epoch): a request built for the old epoch is not run
    await call(client, "stata_run", {"code": "display 1"})
    _, ack = await call(client, "es_submit", _sub(MAIN, st, "p-contract", 30, oid))
    j = await _wait(client, ack["job_id"])
    assert j["state"] == "stale" and j["epoch"] == st["epoch"] + 1
    out["job_stale"] = j

    # under-identified: no never-treated units and a window covering every relative period
    await _load(client, engine, "no_never")
    res, cfg2 = await call(client, "stata_event_study", {**NO_NEVER, "controls": ["x"], "mode": "panel"})
    assert not res.is_error and cfg2["panel"]["n_units_never_treated"] == 0
    st2 = {"session_id": cfg2["session_id"], "epoch": cfg2["epoch"]}
    _, ack = await call(client, "es_submit", _sub(NO_NEVER, st2, "p-contract2", 1, cfg2["open_id"],
                                                  lead_min=-9, lag_max=8))
    j = await _wait(client, ack["job_id"])
    r = j["result"]
    assert r["withheld"] and not r["plot_allowed"] and all(c["coef"] is None for c in r["coefficients"])
    assert r["identification"]["status"] == "underidentified" and r["identification"]["remedies"]
    out["job_withheld"] = j
    _, ack = await call(client, "es_submit", _sub(NO_NEVER, st2, "p-contract2", 2, cfg2["open_id"],
                                                  lead_min=-9, lag_max=8, allow_underidentified=True))
    j = await _wait(client, ack["job_id"])
    r = j["result"]
    assert r["exploratory"] and not r["plot_allowed"] and any(c["coef"] is not None for c in r["coefficients"])
    out["job_exploratory"] = j
    _, ack = await call(client, "es_submit", _sub(NO_NEVER, st2, "p-contract2", 3, cfg2["open_id"]))
    j = await _wait(client, ack["job_id"])
    codes = {w["code"] for w in j["result"]["warnings"]}
    assert j["result"]["plot_allowed"] and "NO_NEVER_TREATED" in codes
    out["job_binning"] = j

    res, status = await call(client, "stata_event_study_status")
    assert not res.is_error
    out["status"] = status
    return out


def _run(engine: str) -> dict:
    async def go():
        stray: list = []
        async with mcp_client(f"contract-{engine}", stray, env=engine_env(engine)) as client:
            res = await contract(client, engine)
        assert not stray, stray
        return res

    return asyncio.run(go())


def _shapes(res: dict) -> dict:
    return {k: shape(v) for k, v in res.items()}


@pytest.mark.mock
def test_mock_passes_the_contract_and_matches_reference_shapes():
    res = _run("mock")
    shp = _shapes(res)
    (ARTIFACTS / "contract-mock-shapes.json").write_text(json.dumps(shp, indent=1, sort_keys=True), encoding="utf-8")
    ref = json.loads(SHAPES.read_text(encoding="utf-8"))
    problems = {k: diff(ref[k], shp[k]) for k in ref}
    problems = {k: v for k, v in problems.items() if v}
    assert not problems, json.dumps(problems, indent=1)[:4000]
    assert set(shp) == set(ref)


@pytest.mark.real_stata
def test_real_and_mock_same_requests_same_schema():
    real = _run("stata")
    mock = _run("mock")
    rs, ms = _shapes(real), _shapes(mock)
    (ARTIFACTS / "contract-real-shapes.json").write_text(json.dumps(rs, indent=1, sort_keys=True), encoding="utf-8")
    problems = {k: diff(rs[k], ms[k]) for k in rs}
    problems = {k: v for k, v in problems.items() if v}
    assert not problems, json.dumps(problems, indent=1)[:4000]
    # beyond the schema: the recorded numbers are the real ones
    for step in ("job_done", "job_compare", "job_fixed", "es_estimate", "job_exploratory", "job_binning"):
        a, b = real[step], mock[step]
        ra, rb = a.get("result", a), b.get("result", b)
        if "specs" in ra:
            ra, rb = ra["specs"][-1], rb["specs"][-1]
        assert ra["N"] == rb["N"], step
        assert [(c["rel_time"], c["coef"], c["se"]) for c in ra["coefficients"]] == \
               [(c["rel_time"], c["coef"], c["se"]) for c in rb["coefficients"]], step
    if os.environ.get("STATA_APPS_UPDATE_SHAPES") == "1" or not SHAPES.exists():
        SHAPES.parent.mkdir(parents=True, exist_ok=True)
        SHAPES.write_text(json.dumps(rs, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    else:
        ref = json.loads(SHAPES.read_text(encoding="utf-8"))
        problems = {k: diff(ref.get(k), rs[k]) for k in rs}
        problems = {k: v for k, v in problems.items() if v}
        assert not problems, "real engine schema drifted from tests/contract/shapes.json: " + json.dumps(problems)[:3000]

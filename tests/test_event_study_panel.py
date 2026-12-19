"""stata_event_study + panel-only async job tools (needs local Stata).

Covers: tool visibility, open-time validation, async submit/poll, results identical to es_estimate,
Latest-Wins on the server (superseded queued jobs, out-of-order versions), stale epoch, session reset,
Pin Baseline + fixed sample (unit+time ids, duplicate check), history, under-identification gate,
the warning rules (pre-trend states, absorbing assumption), critical-value fallback.
"""

from __future__ import annotations

import asyncio
import json
import subprocess

import pytest

from es_reference import run
from helpers import ARTIFACTS, ROOT, call, mcp_client, text_of

pytestmark = pytest.mark.real_stata

DATA = (ROOT / "tests" / "data").as_posix()
ROLES = {"outcome": "y", "id": "id", "time": "year", "first_treat": "g"}


def load(name: str) -> str:
    return f'clear all\nimport delimited using "{DATA}/{name}", clear asdouble\nsort id'


def codes(res: dict) -> set[str]:
    return {w["code"] for w in res["warnings"]}


async def wait_job(client, job_id: str) -> dict:
    for _ in range(200):
        _, st = await call(client, "es_job", {"job_id": job_id, "wait_ms": 2000})
        if st["state"] not in ("queued", "running"):
            return st
    raise AssertionError("job did not finish")


def test_panel_tools():
    stray: list = []
    log: dict = {}

    async def scenario():
        async with mcp_client("es-panel-backend", stray) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            ui = {n: (t.meta or {}).get("ui", {}) for n, t in tools.items()}
            assert ui["stata_event_study"]["resourceUri"] == "ui://stata-apps/event-study.html"
            assert "visibility" not in ui["stata_event_study"]  # model-visible
            for n in ("es_submit", "es_submit_fixed", "es_job", "es_pin_baseline", "es_history", "es_critical_value"):
                assert ui[n]["visibility"] == ["app"], n
            res = await client.read_resource("ui://stata-apps/event-study.html")
            html = res.contents[0].text
            log["html_bytes"] = len(html.encode())
            assert "<script" in html and "Event Study Lab" in html and '<script type="module" crossorigin src=' not in html and '/src/main.tsx' not in html

            # --- open: validation errors first, then a valid open
            await run(client, load("es_main.csv"))
            r, sc = await call(client, "stata_event_study", {**ROLES, "outcome": "nope"})
            assert r.is_error and "nope" in sc["message"]
            r, sc = await call(client, "stata_event_study", {**ROLES, "outcome": "y;drop"})
            assert r.is_error and sc["status"] == "invalid_arguments"
            r, cfg = await call(client, "stata_event_study", {**ROLES, "controls": ["x", "z"], "cluster_candidates": ["state"]})
            assert not r.is_error, text_of(r)
            assert cfg["control_candidates"] == ["x", "z"] and cfg["cluster_candidates"] == ["id", "state"]
            assert cfg["fe_candidates"] == ["id", "year"] and cfg["unit_time_unique"]
            assert "ABSORBING_ASSUMED" in codes(cfg)
            assert "Event Study Lab opened" in text_of(r) and "absorbing treatment is assumed" in text_of(r)
            sid, ep = cfg["session_id"], cfg["epoch"]
            log["open_text"] = text_of(r)

            bk = {"panel_id": "test-panel", "session_id": sid, "epoch": ep}
            # --- async submit -> same numbers as es_estimate
            _, ack = await call(client, "es_submit", {**ROLES, **bk, "req_version": 1, "controls": ["x"]})
            assert ack["state"] in ("queued", "running") and ack["job_id"]
            st = await wait_job(client, ack["job_id"])
            assert st["state"] == "done", st
            job_res = st["result"]
            _, direct = await call(client, "es_estimate", {**ROLES, "controls": ["x"]})
            assert [c["coef"] for c in job_res["coefficients"]] == [c["coef"] for c in direct["coefficients"]]
            assert [c["se"] for c in job_res["coefficients"]] == [c["se"] for c in direct["coefficients"]]
            assert job_res["N"] == direct["N"] and job_res["sample"]["key"] == "unit+time"
            assert job_res["pretrend_status"] in ("not_significant", "significant")
            first_job = ack["job_id"]

            # --- Latest-Wins on the server: five quick submits, only the last one is guaranteed to run
            _, h0 = await call(client, "es_history")
            runs0 = h0["counters"].get("stata_runs", 0)
            acks = []
            for v, ctl in enumerate([[], ["x"], ["z"], ["x", "z"], ["z"]], start=2):
                _, a = await call(client, "es_submit", {**ROLES, **bk, "req_version": v, "controls": ctl})
                acks.append(a)
            states = [(await wait_job(client, a["job_id"]))["state"] for a in acks]
            log["latest_wins_states"] = states
            assert states[-1] == "done" and states.count("superseded") >= 3
            _, h1 = await call(client, "es_history")
            assert h1["counters"]["stata_runs"] - runs0 <= 2  # the last one, plus at most one already running
            # a request that arrives with an older version is superseded on arrival
            _, late = await call(client, "es_submit", {**ROLES, **bk, "req_version": 4, "controls": ["x"]})
            assert late["state"] == "superseded"

            # --- Pin Baseline, history, sample comparison by unit+time
            r, pin = await call(client, "es_pin_baseline", {"job_id": first_job})
            assert not r.is_error and pin["baseline"]["job_id"] == first_job
            _, a = await call(client, "es_submit", {**ROLES, **bk, "req_version": 10, "controls": []})
            st = await wait_job(client, a["job_id"])
            cmp_ = st["result"]["sample"]["compare"][first_job]
            assert cmp_["available"] and not cmp_["same"] and cmp_["only_here"] > 0  # x has missing values
            log["sample_compare"] = cmp_

            # --- fixed sample against the baseline
            _, a = await call(client, "es_submit_fixed", {**ROLES, **bk, "req_version": 11, "controls": ["z"]})
            st = await wait_job(client, a["job_id"])
            assert st["state"] == "done", st
            fx = st["result"]
            assert fx["achieved"] and [s["label"] for s in fx["specs"]] == ["baseline", "current"]
            assert fx["obs_id_rule"].startswith("unit + time")
            pairs = fx["sample_differences"]["pairwise_only_in_first"]
            assert all(isinstance(e, list) and len(e) == 2 for p in pairs for e in p["example_obs_ids"])
            log["fixed"] = {k: fx[k] for k in ("candidate_N", "final_common_N", "e_N", "achieved")}

            _, hist = await call(client, "es_history")
            assert [e["kind"] for e in hist["history"]][-1] == "fixed"
            assert hist["baseline"]["job_id"] == first_job and hist["open_config"]["roles"]["outcome"] == "y"
            assert all(e["job_id"] not in [a["job_id"] for a, s in zip(acks, states) if s == "superseded"]
                       for e in hist["history"])
            log["history_len"] = len(hist["history"])

            # --- critical value fallback
            _, cv = await call(client, "es_critical_value", {"df": 11, "level": 90})
            assert abs(cv["t_crit"] - 1.795884818704044816) < 1e-12

            # --- stale epoch: the AI changes the data, an old request is not run
            await run(client, "gen double w = x * 2")
            _, a = await call(client, "es_submit", {**ROLES, **bk, "req_version": 12})
            st = await wait_job(client, a["job_id"])
            assert st["state"] == "stale" and st["epoch"] == ep + 1  # the gen above
            ep2 = st["epoch"]

            # --- fixed sample refuses duplicated unit+time
            await run(client, "expand 2 in 1")
            ep3 = ep2 + 1
            # the pinned baseline is from older data: refused
            r, sc = await call(client, "es_submit_fixed", {**ROLES, **bk, "epoch": ep3, "req_version": 13})
            assert r.is_error and "older data" in sc["message"]
            _, a = await call(client, "es_submit", {**ROLES, **bk, "epoch": ep3, "req_version": 14})
            st = await wait_job(client, a["job_id"])
            assert st["state"] == "done" and "PANEL_NOT_UNIQUE" in codes(st["result"])
            r, _ = await call(client, "es_pin_baseline", {"job_id": a["job_id"]})
            assert not r.is_error
            _, a = await call(client, "es_submit_fixed", {**ROLES, **bk, "epoch": ep3, "req_version": 15,
                                                          "controls": ["x"]})
            st = await wait_job(client, a["job_id"])
            assert st["state"] == "error" and "unit + time" in st["error"]["message"], st
            log["dup_error"] = st["error"]["message"]

            # --- under-identified data: withheld by default, exploratory with the switch, never plottable
            await run(client, load("es_no_never.csv"))
            r, cfg2 = await call(client, "stata_event_study", {**ROLES, "time": "time"})
            bk2 = {**bk, "epoch": cfg2["epoch"]}
            _, h2 = await call(client, "es_history")
            assert h2["baseline"] is None  # a new Lab (other data) drops the old baseline
            und = {**ROLES, "time": "time", "lead_min": -9, "lag_max": 8, "controls": ["x"]}
            _, a = await call(client, "es_submit", {**und, **bk2, "req_version": 20})
            st = await wait_job(client, a["job_id"])
            u = st["result"]
            assert u["withheld"] and not u["plot_allowed"] and u["identification"]["status"] == "underidentified"
            assert all(c["coef"] is None for c in u["coefficients"]) and u["identification"]["remedies"]
            _, a = await call(client, "es_submit", {**und, **bk2, "req_version": 21, "allow_underidentified": True})
            u2 = (await wait_job(client, a["job_id"]))["result"]
            assert u2["exploratory"] and not u2["plot_allowed"] and u2["coefficients"][0]["coef"] is not None
            assert u2["pretrend_test"] is None and u2["pretrend_status"] == "unavailable"
            r, _ = await call(client, "es_pin_baseline", {"job_id": a["job_id"]})
            assert r.is_error  # an under-identified (exploratory) result cannot be the baseline
            log["underidentified"] = {"withheld_codes": sorted(codes(u)), "remedies": [x["code"] for x in u["identification"]["remedies"]]}

            # --- worker killed -> session reset reported to the panel
            _, sst = await call(client, "stata_session")
            pid = sst["stata"]["pid"]
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
            await asyncio.sleep(1.5)
            _, j = await call(client, "es_job", {"job_id": a["job_id"], "wait_ms": 0})
            assert j["worker_alive"] is False
            _, a = await call(client, "es_submit", {**und, **bk2, "req_version": 30})
            st = await wait_job(client, a["job_id"])
            assert st["state"] == "session_reset" and st["error"]["kind"] == "session_reset"
            # reopening starts a new session (the first call reports the reset, the next one works)
            r, sc = await call(client, "stata_event_study", {**ROLES, "time": "time"})
            assert r.is_error and sc["status"] == "session_reset" and sc["session_id"] != sid
            log["reset"] = st["error"]

    asyncio.run(scenario())
    (ARTIFACTS / "es-panel-backend.json").write_text(json.dumps(log, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    assert stray == []


def test_pretrend_states_and_treat_notice():
    """Rules: pre-trend note only when not significant, 'significant' state otherwise, N/A with reason."""
    stray: list = []

    async def scenario():
        async with mcp_client("es-panel-pretrend", stray) as client:
            await run(client, load("es_main.csv"))
            _, r = await call(client, "es_estimate", {**ROLES, "controls": ["x"]})
            assert r["pretrend_status"] == "not_significant" and "PRETREND_NOT_PROOF" in codes(r)
            assert "PRETREND_SIGNIFICANT" not in codes(r) and "ABSORBING_ASSUMED" in codes(r)
            zh = next(w["zh"] for w in r["warnings"] if w["code"] == "PRETREND_NOT_PROOF")
            assert zh == "未拒绝前期系数联合为零的原假设，但这不等于平行趋势成立。"
            _, r2 = await call(client, "es_estimate", {**ROLES, "treat": "d"})
            assert "ABSORBING_ASSUMED" not in codes(r2)
            # no pre-period besides the base: N/A with a reason
            res, r3 = await call(client, "es_estimate", {**ROLES, "lead_min": -1, "lag_max": 3})
            assert res.is_error and "base cannot be the binned endpoint" in r3["message"]
            _, r3 = await call(client, "es_estimate", {**ROLES, "lead_min": -1, "lag_max": 3, "endpoints": "trim"})
            assert r3["pretrend_status"] == "unavailable" and r3["pretrend_unavailable_reason"]["code"] == "NO_LEADS"
            # a fabricated pre-trend -> significant, and no 'not proof' note
            await run(client, "replace y = y + 3 * (year - g == -3) if !missing(g)")
            _, r4 = await call(client, "es_estimate", {**ROLES})
            assert r4["pretrend_status"] == "significant" and "PRETREND_SIGNIFICANT" in codes(r4)
            assert "PRETREND_NOT_PROOF" not in codes(r4)
            for x in (r, r2, r3, r4):
                assert "pass" not in json.dumps(x["warnings"]).lower()

    asyncio.run(scenario())
    assert stray == []

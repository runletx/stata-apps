"""shared session and data protection for the event-study backend (needs local Stata)."""

from __future__ import annotations

import asyncio
import json
import math

import pytest

from helpers import ARTIFACTS, call, mcp_client, text_of

pytestmark = pytest.mark.real_stata

# Staggered adoption (cohorts 4/6/8) plus never-treated units (g missing), in a
# user frame that is NOT called "default", sorted by an unusual key.
SETUP = """
clear all
frame create mywork
frame change mywork
set seed 20261210
set obs 300
gen long id = _n
gen double u = rnormal()
gen g = .
replace g = 4 if id <= 60
replace g = 6 if id > 60 & id <= 120
replace g = 8 if id > 120 & id <= 180
expand 10
bysort id: gen int year = _n
gen double x = rnormal()
gen double rel = year - g
gen double y = u + 0.2*year + 0.3*x + cond(!missing(rel) & rel >= 0, 0.5 + 0.1*rel, 0) + rnormal()
drop rel
gen byte state = mod(id, 15)
sort x
"""

# The AI creates a brand-new control in the shared session.
NEW_CONTROL = "gen double x2 = x^2 + 0.1*rnormal()"

# Some prior user estimation and r() results that must survive.
USER_EST = "regress y x\nsummarize y"

SPEC = {"outcome": "y", "id": "id", "time": "year", "first_treat": "g", "controls": ["x", "x2"],
        "absorb": ["id", "year"], "cluster": ["id"], "lead_min": -4, "lag_max": 4, "base": -1}

# Independent construction of the same dummies, written directly in Stata, in a copy of the data.
DIRECT = """
frame copy mywork __direct_check, replace
frame change __direct_check
gen double r_ = year - g
gen byte __es_m4 = !missing(r_) & r_ <= -4
gen byte __es_m3 = !missing(r_) & r_ == -3
gen byte __es_m2 = !missing(r_) & r_ == -2
gen byte __es_p0 = !missing(r_) & r_ == 0
gen byte __es_p1 = !missing(r_) & r_ == 1
gen byte __es_p2 = !missing(r_) & r_ == 2
gen byte __es_p3 = !missing(r_) & r_ == 3
gen byte __es_p4 = !missing(r_) & r_ >= 4
{cmd}
frame change mywork
frame drop __direct_check
"""


def _snapshot(d: dict) -> dict:
    return {"frame": d["frame"], "frames": d["frames"], "N": d["N"], "k": d["k"], "sortedby": d["sortedby"],
            "datasignature": d["datasignature"], "vars": [(v["name"], v["type"]) for v in d["variables"]]}


def _est_snapshot(e: dict) -> dict:
    return {"cmd": e["macros"].get("cmd"), "depvar": e["macros"].get("depvar"), "N": e["scalars"].get("N"),
            "b": e["matrices"]["b"]["values"], "bnames": e["matrices"]["b"]["colnames"]}


def test_shared_session_and_protection():
    stray: list = []
    log: dict = {}

    async def scenario():
        async with mcp_client("shared-session", stray) as client:
            # 1) AI loads data and creates a new control.
            for code in (SETUP, NEW_CONTROL, USER_EST):
                res, sc = await call(client, "stata_run", {"code": code})
                assert not res.is_error, text_of(res)
            sid, epoch = sc["session_id"], sc["epoch"]
            _, d0 = await call(client, "stata_inspect", {"what": "data"})
            _, e0 = await call(client, "stata_inspect", {"what": "e"})
            _, r0 = await call(client, "stata_inspect", {"what": "r"})
            before = _snapshot(d0)
            assert before["frame"] == "mywork" and before["sortedby"] == ["x"]
            assert e0["macros"]["cmd"] == "regress" and r0["scalars"]["mean"] is not None
            log["before"] = before

            # 2) es_estimate uses the new variable directly, tagged with the current session/epoch.
            res, es = await call(client, "es_estimate", {**SPEC, "session_id": sid, "epoch": epoch})
            assert not res.is_error, text_of(res)
            assert es["status"] == "ok" and es["session_id"] == sid and es["epoch"] == epoch
            assert text_of(res).strip()
            log["es"] = {k: es[k] for k in ("command", "N", "N_clust", "df_r", "t_crit", "omitted_periods",
                                             "pretrend_test", "warnings", "n_units_never_treated",
                                             "n_units_treated", "controls")}
            log["es"]["coefficients"] = es["coefficients"]
            assert "x2" in es["command"] and es["controls"]["x2"]["coef"] is not None
            assert es["n_units_never_treated"] == 120 and es["n_units_treated"] == 180
            assert es["N"] == 3000  # never-treated units kept (no singletons in this panel)
            assert es["N_clust"] == 300
            assert es["omitted_periods"] == []
            assert [c["rel_time"] for c in es["coefficients"]] == [-4, -3, -2, 0, 1, 2, 3, 4]
            tcrit_expected = None
            assert es["pretrend_test"] and es["pretrend_test"]["rel_times"] == [-4, -3, -2]

            # 3) protection: data, variables, sort order, current frame, e(), r() unchanged.
            _, d1 = await call(client, "stata_inspect", {"what": "data"})
            _, e1 = await call(client, "stata_inspect", {"what": "e"})
            _, r1 = await call(client, "stata_inspect", {"what": "r"})
            assert _snapshot(d1) == before
            assert _est_snapshot(e1) == _est_snapshot(e0)
            assert r1["scalars"] == r0["scalars"]

            # 4) the same reghdfe command run directly in Stata gives the same numbers.
            res, sc = await call(client, "stata_run", {"code": DIRECT.replace("{cmd}", es["command"])})
            assert not res.is_error, text_of(res)
            _, ed = await call(client, "stata_inspect", {"what": "e"})
            names = ed["matrices"]["b"]["colnames"]
            bvals = ed["matrices"]["b"]["values"][0]
            V = ed["matrices"]["V"]["values"]
            maxdiff = 0.0
            for c in es["coefficients"]:
                j = names.index(c["var"])
                maxdiff = max(maxdiff, abs(c["coef"] - bvals[j]), abs(c["se"] - math.sqrt(V[j][j])))
            assert maxdiff < 1e-8, maxdiff
            assert ed["scalars"]["N"] == es["N"]
            dfr = ed["scalars"]["df_r"]
            assert dfr == es["df_r"] == 299  # clustered: G - 1
            res, sc = await call(client, "stata_run", {"code": f"display %20.15f invttail({dfr}, 0.025)"})
            tcrit_expected = float(sc["output"].strip().splitlines()[-1])
            assert abs(es["t_crit"] - tcrit_expected) < 1e-12 and es["t_crit"] > 1.96
            c0 = es["coefficients"][3]
            assert abs(c0["ci_low"] - (c0["coef"] - es["t_crit"] * c0["se"])) < 1e-12
            log["direct_max_abs_diff"] = maxdiff

            # restore the user's estimation state for the next checks
            res, sc = await call(client, "stata_run", {"code": USER_EST})
            _, e0 = await call(client, "stata_inspect", {"what": "e"})
            _, d0 = await call(client, "stata_inspect", {"what": "data"})
            before = _snapshot(d0)
            sid, epoch = sc["session_id"], sc["epoch"]

            # 5) failures inside the temporary frame are cleaned up.
            failing = [
                # reghdfe itself fails (all-missing control) after the frame and dummies exist
                ("reghdfe failure", {"code": "gen double allmiss = ."}, {**SPEC, "controls": ["allmiss"]}),
                # data check fails inside the temp frame (first_treat varies within id)
                ("non-absorbing", {"code": "gen gbad = cond(year > 5, g, g + 1)"}, {**SPEC, "first_treat": "gbad"}),
                # validation failures before Stata is touched
                ("bad name", None, {**SPEC, "controls": ["x; shell calc"]}),
                ("missing var", None, {**SPEC, "controls": ["nope"]}),
                ("abbreviation", None, {**SPEC, "controls": ["x"], "outcome": "y", "cluster": ["sta"]}),
            ]
            log["failures"] = []
            for label, prep, spec in failing:
                if prep:
                    res, sc = await call(client, "stata_run", prep)
                    assert not res.is_error
                    _, d0 = await call(client, "stata_inspect", {"what": "data"})
                    before = _snapshot(d0)
                res, es_bad = await call(client, "es_estimate", spec)
                assert res.is_error and es_bad["status"] == "error", (label, es_bad)
                assert text_of(res).strip()
                _, d2 = await call(client, "stata_inspect", {"what": "data"})
                _, e2 = await call(client, "stata_inspect", {"what": "e"})
                snap = _snapshot(d2)
                assert snap == before, (label, snap, before)
                assert not any(f.startswith("__sa_") for f in snap["frames"])
                assert not any(n.startswith(("__es_", "__sa_", "__0")) for n, _ in snap["vars"])
                assert _est_snapshot(e2) == _est_snapshot(e0), label
                log["failures"].append({"case": label, "kind": es_bad.get("kind"), "message": es_bad["message"][:300]})

            # 6) epoch: stata_run bumps it; a request built for the old epoch is stale and not run.
            _, st = await call(client, "stata_session", {})
            old_epoch = st["epoch"]
            res, sc = await call(client, "stata_run", {"code": "replace y = y + 1 in 1"})
            assert sc["epoch"] == old_epoch + 1
            res, stale = await call(client, "es_estimate", {**SPEC, "session_id": sid, "epoch": old_epoch})
            assert res.is_error and stale["status"] == "stale", stale
            assert stale["epoch"] == old_epoch + 1 and stale["request_epoch"] == old_epoch
            res, stale2 = await call(client, "es_estimate", {**SPEC, "session_id": "not-a-session", "epoch": sc["epoch"]})
            assert stale2["status"] == "stale"
            res, ok = await call(client, "es_estimate", {**SPEC, "session_id": sc["session_id"], "epoch": sc["epoch"]})
            assert ok["status"] == "ok"
            # a failed stata_run also bumps the epoch
            res, sc2 = await call(client, "stata_run", {"code": "bogus_command"})
            assert res.is_error and sc2["epoch"] == sc["epoch"] + 1
            log["epoch"] = {"old": old_epoch, "after_change": sc["epoch"], "after_error": sc2["epoch"]}

    asyncio.run(scenario())
    (ARTIFACTS / "gate3.json").write_text(json.dumps({"stray": stray, **log}, indent=1, default=str), encoding="utf-8")
    assert stray == []

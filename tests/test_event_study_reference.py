"""econometric correctness of the event-study backend against hand-written Stata (needs local Stata).

Every case compares es_estimate / es_fixed_sample with a reference written
directly in Stata (tests/es_reference.py): coefficients, SEs, N, number of
clusters, omitted periods, pre-trend F and p, to 1e-8.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from es_reference import build_code, collect, compare, fit_code, reference, run, display
from helpers import ARTIFACTS, ROOT, call, mcp_client, text_of

pytestmark = pytest.mark.real_stata

DATA = (ROOT / "tests" / "data").as_posix()
FRAME = "panel"


def load(name: str) -> str:
    return (f'clear all\nframe create {FRAME}\nframe change {FRAME}\n'
            f'import delimited using "{DATA}/{name}", clear asdouble\nsort id')


def codes(res: dict) -> set[str]:
    return {w["code"] for w in res["warnings"]}


async def es(client, spec: dict, *, ok: bool = True) -> dict:
    res, sc = await call(client, "es_estimate", spec)
    if ok:
        assert not res.is_error and sc["status"] == "ok", text_of(res)[-3000:]
        assert "keepsingletons" not in sc["stata_command"]
    return sc


async def snapshot(client) -> dict:
    _, d = await call(client, "stata_inspect", {"what": "data"})
    return {k: d[k] for k in ("frame", "frames", "N", "k", "sortedby", "datasignature")} | {
        "vars": [(v["name"], v["type"]) for v in d["variables"]]}


def save(name: str, log: dict) -> None:
    (ARTIFACTS / f"{name}.json").write_text(json.dumps(log, indent=1, default=str, ensure_ascii=False),
                                            encoding="utf-8")


def slim(r: dict) -> dict:
    keep = ("command", "N", "N_clust", "num_singletons", "df_r", "t_crit", "omitted_periods", "omitted_reasons",
            "identification", "sample_composition", "pretrend_test", "n_trimmed")
    out = {k: r.get(k) for k in keep}
    out["coefficients"] = [{k: c[k] for k in ("rel_time", "coef", "se", "n_obs_in_sample", "omitted")}
                           for c in r["coefficients"]]
    out["warnings"] = [w["code"] for w in r["warnings"]]
    return out


MAIN = {"outcome": "y", "id": "id", "time": "year", "first_treat": "g"}


# --------------------------------------------------------------------------- main
def test_main_staggered_missing_controls_singletons_window():
    stray: list = []
    log: dict = {}

    async def scenario():
        async with mcp_client("es-reference-main", stray) as client:
            await run(client, load("es_main.csv"))
            before = await snapshot(client)

            # (a) bin (default) with a control that has missing values
            spec = {**MAIN, "controls": ["x"]}
            r = await es(client, spec)
            ref = await reference(client, FRAME, spec)
            log["bin_x"] = {"es": slim(r), "maxdiff": compare(r, ref)}
            assert r["spec"]["endpoints"] == "bin" and (r["spec"]["lead_min"], r["spec"]["lag_max"]) == (-5, 5)
            # never-treated kept: all never-treated obs with non-missing x, minus singletons
            await run(client, "quietly count if missing(g) & !missing(x, y) & !inlist(id, 241, 243)")
            nn_avail = int(await display(client, "r(N)"))
            assert r["sample_composition"]["never_treated_obs"] == nn_avail > 0
            assert r["sample_composition"]["reference_other_treated"] == 0
            assert r["num_singletons"] >= 3  # units 241, 242, 243 (x observed once)
            # out-of-window treated obs are in the endpoint bins, not in the reference group
            await run(client, "quietly count if !missing(x, y) & year - g <= -5 & !missing(g) & id != 242")
            assert r["coefficients"][0]["rel_time"] == -5 and r["coefficients"][0]["binned"]
            assert r["coefficients"][0]["n_obs_in_sample"] == int(await display(client, "r(N)"))
            await run(client, "quietly count if !missing(x, y) & year - g >= 5 & !missing(g) & id != 242")
            assert r["coefficients"][-1]["n_obs_in_sample"] == int(await display(client, "r(N)"))
            assert {"STAGGERED_ADOPTION", "SINGLETONS_DROPPED", "PRETREND_NOT_PROOF"} <= codes(r)
            assert "FEW_CLUSTERS" not in codes(r) and r["N_clust"] >= 40
            for w in r["warnings"]:
                assert w["en"] and w["zh"] and w["severity"] in ("info", "caution", "error")
            inf = r["inference"]
            assert inf["df_r"] == r["N_clust"] - 1 and inf["vce"] == "cluster" and inf["clustvar"] == "id"
            t90 = await display(client, f"invttail({inf['df_r']}, 0.025)")
            assert abs(inf["t_crit"] - t90) < 1e-12

            # (b) trim: out-of-window treated obs excluded, never-treated untouched
            spec_t = {**spec, "endpoints": "trim"}
            rt = await es(client, spec_t)
            ref = await reference(client, FRAME, spec_t)
            log["trim_x"] = {"es": slim(rt), "maxdiff": compare(rt, ref)}
            await run(client, "quietly count if !missing(g) & !inrange(year - g, -5, 5)")
            assert rt["n_trimmed"] == int(await display(client, "r(N)")) > 0
            assert rt["sample_composition"]["never_treated_obs"] == r["sample_composition"]["never_treated_obs"]
            assert rt["sample_composition"]["reference_other_treated"] == 0
            assert "TRIMMED" in codes(rt)
            assert all(not c["binned"] for c in rt["coefficients"])

            # (c) few clusters (12 states), different window and base, no controls, level 90
            spec_c = {**MAIN, "cluster": ["state"], "lead_min": -4, "lag_max": 3, "base": -2, "level": 90}
            rc_ = await es(client, spec_c)
            ref = await reference(client, FRAME, spec_c)
            log["few_clusters"] = {"es": slim(rc_), "maxdiff": compare(rc_, ref)}
            assert rc_["N_clust"] == 12 and rc_["df_r"] == 11 and "FEW_CLUSTERS" in codes(rc_)
            assert -1 in [c["rel_time"] for c in rc_["coefficients"]] and -2 not in [c["rel_time"] for c in rc_["coefficients"]]
            t = await display(client, "invttail(11, 0.05)")
            assert abs(rc_["t_crit"] - t) < 1e-12

            # (d) consistent absorbing treatment indicator passes the check
            rd = await es(client, {**spec, "treat": "d"})
            assert rd["coefficients"] == r["coefficients"]

            # user data untouched
            assert await snapshot(client) == before

            # (e) fixed sample: baseline / +x / +z
            fs_specs = [{"label": "base"}, {"label": "x", "controls": ["x"]}, {"label": "z", "controls": ["z"]}]
            res, fs = await call(client, "es_fixed_sample", {**MAIN, "specs": fs_specs})
            assert not res.is_error and fs["status"] == "ok", text_of(res)[-3000:]
            log["fixed"] = {k: fs[k] for k in ("achieved", "candidate_N", "final_common_N", "e_N", "iterations",
                                               "sample_differences", "same_obs_ids_in_all_specs")}
            log["fixed"]["warnings"] = [w["code"] for w in fs["warnings"]]
            assert fs["achieved"] and fs["same_obs_ids_in_all_specs"]
            assert len(fs["iterations"]) == 2  # unit 244 becomes a singleton only in the intersection
            assert fs["candidate_N"] - fs["final_common_N"] == fs["singletons_removed_by_iteration"] >= 1
            assert set(fs["e_N"].values()) == {fs["final_common_N"]}
            assert "FIXED_SAMPLE_ITERATED" in codes(fs)
            for s in fs["specs"]:
                assert "keepsingletons" not in s["stata_command"]
                assert s["inference"]["df_r"] and s["inference"]["vce"] == "cluster" and s["inference"]["N_clust"]
            await run(client, load("es_main.csv"))  # same data again (also exercises a fresh frame)
            ref_fs = await fixed_reference(client, fs_specs)
            log["fixed"]["reference"] = {k: v for k, v in ref_fs.items() if k != "fits"}
            assert ref_fs["candidate_N"] == fs["candidate_N"]
            assert ref_fs["final_N"] == fs["final_common_N"]
            assert ref_fs["iterations"] == len(fs["iterations"])
            assert ref_fs["dynamic_N"] == fs["sample_differences"]["dynamic_N"]
            log["fixed"]["maxdiff"] = {s["label"]: compare(s, ref_fs["fits"][s["label"]]) for s in fs["specs"]}

    asyncio.run(scenario())
    save("es-reference-main", {"stray": stray, **log})
    assert stray == []


async def fixed_reference(client, specs: list[dict]) -> dict:
    """Fixed sample by hand: intersect e(sample)s, re-run, iterate until every e(sample) equals the common one."""
    full = [{**MAIN, **{k: v for k, v in s.items() if k != "label"}} for s in specs]
    labels = [s["label"] for s in specs]
    await run(client, build_code(FRAME, full[0]))  # same window/endpoints for all three specs
    dyn = {}
    for j, s in enumerate(full):
        await run(client, f"quietly {fit_code(s)}\ngen byte d{j} = e(sample)")
        dyn[labels[j]] = int(await display(client, "e(N)"))
    await run(client, "gen byte c = " + " & ".join(f"d{j}" for j in range(len(full))) + "\nquietly count if c")
    cand = int(await display(client, "r(N)"))
    it = 0
    while True:
        it += 1
        for j, s in enumerate(full):
            await run(client, f"capture drop f{j}\nquietly {fit_code(s, 'c')}\ngen byte f{j} = e(sample)")
        await run(client, "quietly count if " + " | ".join(f"f{j} != c" for j in range(len(full))))
        if int(await display(client, "r(N)")) == 0:
            break
        await run(client, "replace c = " + " & ".join(f"f{j}" for j in range(len(full))))
        assert it < 20
    await run(client, "quietly count if c")
    final = int(await display(client, "r(N)"))
    fits = {}
    for j, s in enumerate(full):
        await run(client, f"quietly {fit_code(s, 'c')}")
        fits[labels[j]] = await collect(client, s)
    await run(client, f"frame change {FRAME}\nframe drop __ref")
    return {"candidate_N": cand, "final_N": final, "iterations": it, "dynamic_N": dyn, "fits": fits}


# ------------------------------------------------------------- no never-treated
def test_no_never_treated():
    stray: list = []
    log: dict = {}
    spec0 = {"outcome": "y", "id": "id", "time": "time", "first_treat": "g", "controls": ["x"]}

    async def scenario():
        async with mcp_client("es-reference-nonever", stray) as client:
            await run(client, load("es_no_never.csv"))
            # default window: endpoint bins hold several relative periods -> identified by the bin restriction
            r = await es(client, spec0)
            log["default"] = {"es": slim(r), "maxdiff": compare(r, await reference(client, FRAME, spec0))}
            assert r["sample_composition"]["never_treated_obs"] == 0
            assert {"NO_NEVER_TREATED", "IDENTIFIED_BY_BINNING"} <= codes(r)
            assert r["identification"]["status"] == "identified_by_endpoint_restriction"
            assert r["omitted_periods"] == []
            # full window: every relative period has a dummy -> one extra period is collinear
            spec_f = {**spec0, "lead_min": -9, "lag_max": 8}
            # rule: under-identified estimates are withheld by default ...
            rw = await es(client, spec_f)
            assert rw["withheld"] and not rw["plot_allowed"] and rw["identification"]["status"] == "underidentified"
            assert all(c["coef"] is None for c in rw["coefficients"]) and rw["pretrend_test"] is None
            assert rw["identification"]["remedies"] and rw["pretrend_status"] == "unavailable"
            # ... and only released (as exploratory, never plotted) with the advanced switch
            rf = await es(client, {**spec_f, "allow_underidentified": True})
            assert rf["exploratory"] and not rf["plot_allowed"] and not rf["withheld"]
            log["full_window"] = {"es": slim(rf), "maxdiff": compare(rf, await reference(client, FRAME, spec_f))}
            assert rf["identification"]["status"] == "underidentified"
            # rel 6..8 occur only after every cohort is treated (no untreated comparison left), plus the
            # rel = year - g linear dependence: reghdfe omits 3 dummies; all must be labelled as collinear.
            extra = rf["identification"]["extra_normalized_periods"]
            assert len(extra) >= 1 and extra == rf["omitted_periods"]
            assert set(rf["omitted_reasons"].values()) == {"collinear"}
            assert {"NO_NEVER_TREATED", "UNDERIDENTIFIED", "OMITTED_PERIODS"} <= codes(rf)
            w = next(w for w in rf["warnings"] if w["code"] == "UNDERIDENTIFIED")
            assert w["severity"] == "error" and w["detail"]["extra_normalized_periods"] == rf["omitted_periods"]
            # trim with the default window: also every remaining relative period has a dummy
            spec_t = {**spec0, "endpoints": "trim"}
            rt = await es(client, {**spec_t, "allow_underidentified": True})
            log["trim"] = {"es": slim(rt), "maxdiff": compare(rt, await reference(client, FRAME, spec_t))}
            assert rt["identification"]["status"] == "underidentified"

    asyncio.run(scenario())
    save("es-reference-nonever", {"stray": stray, **log})
    assert stray == []


# --------------------------------------------------------- empty event period / base
def test_empty_period_and_empty_base():
    stray: list = []
    log: dict = {}
    spec = {"outcome": "y", "id": "id", "time": "time", "first_treat": "g", "controls": ["x"]}

    async def scenario():
        async with mcp_client("es-reference-gaps", stray) as client:
            await run(client, load("es_gaps.csv"))
            r = await es(client, spec)
            log["gap"] = {"es": slim(r), "maxdiff": compare(r, await reference(client, FRAME, spec))}
            assert r["omitted_periods"] == [2] and r["omitted_reasons"] == {"2": "no_obs"}
            assert "OMITTED_PERIODS" in codes(r) and r["identification"]["status"] == "identified"
            # remove the base period from the user's data (AI command), then estimate again
            await run(client, "drop if time - g == -1")
            rb = await es(client, {**spec, "allow_underidentified": True})
            log["no_base"] = {"es": slim(rb), "maxdiff": compare(rb, await reference(client, FRAME, spec))}
            assert rb["n_base_period_obs"] == 0 and "BASE_PERIOD_EMPTY" in codes(rb)
            # without base-period obs the dummies sum to 1 within every treated unit (absorbed by the unit FE):
            # reghdfe drops one more period, which must be flagged even though never-treated units exist
            assert rb["omitted_reasons"]["2"] == "no_obs"
            extra = [int(k) for k, v in rb["omitted_reasons"].items() if v == "collinear"]
            assert len(extra) == 1 and rb["identification"]["status"] == "underidentified"
            assert rb["identification"]["extra_normalized_periods"] == extra and "UNDERIDENTIFIED" in codes(rb)
            assert "NO_NEVER_TREATED" not in codes(rb)

    asyncio.run(scenario())
    save("es-reference-gaps", {"stray": stray, **log})
    assert stray == []


# --------------------------------------------------------- non-absorbing treatment
def test_non_absorbing_treatment():
    stray: list = []
    log: dict = {}
    spec = {"outcome": "y", "id": "id", "time": "year", "first_treat": "g", "lead_min": -3, "lag_max": 3}

    async def scenario():
        async with mcp_client("es-reference-nonabs", stray) as client:
            await run(client, load("es_nonabsorbing.csv"))
            before = await snapshot(client)
            res, e1 = await call(client, "es_estimate", {**spec, "first_treat": "g_bad"})
            assert res.is_error and e1["status"] == "error" and "varies within" in e1["message"] and "[9]" in e1["message"]
            res, e2 = await call(client, "es_estimate", {**spec, "treat": "d"})
            assert res.is_error and e2["status"] == "error" and "not absorbing" in e2["message"] and "[7]" in e2["message"]
            res, e3 = await call(client, "es_fixed_sample", {
                "outcome": "y", "id": "id", "time": "year", "first_treat": "g", "treat": "d",
                "specs": [{"lead_min": -3, "lag_max": 3}, {"lead_min": -3, "lag_max": 3, "controls": ["x"]}]})
            assert res.is_error and "not absorbing" in e3["message"]
            log["errors"] = [e1["message"], e2["message"], e3["message"]]
            after = await snapshot(client)
            assert after == before
            assert not any(f.startswith("__sa_") for f in after["frames"])
            # documented limitation: without `treat`, an on/off unit with a constant g is not detectable
            r = await es(client, spec)
            log["without_treat"] = slim(r)

    asyncio.run(scenario())
    save("es-reference-nonabs", {"stray": stray, **log})
    assert stray == []


# --------------------------------------------------------- known DGP (sanity)
def test_known_dynamic_effects():
    import sys

    sys.path.insert(0, str(ROOT / "tests" / "data"))
    from make_datasets import TRUE_EFFECTS

    stray: list = []
    log: dict = {}
    spec = {"outcome": "y", "id": "id", "time": "time", "first_treat": "g", "controls": ["x"]}

    async def scenario():
        async with mcp_client("es-reference-dgp", stray) as client:
            await run(client, load("es_dgp.csv"))
            for mode in ("bin", "trim"):
                s = {**spec, "endpoints": mode}
                r = await es(client, s)
                md = compare(r, await reference(client, FRAME, s))
                rows = []
                for c in r["coefficients"]:
                    true = TRUE_EFFECTS[c["rel_time"]]
                    z = (c["coef"] - true) / c["se"]
                    rows.append({"k": c["rel_time"], "true": true, "est": c["coef"], "se": c["se"], "z": z})
                    assert abs(z) < 4 and abs(c["coef"] - true) < 0.15, rows[-1]
                assert r["pretrend_test"]["p"] > 0.01
                assert r["controls"]["x"]["coef"] == pytest.approx(0.5, abs=0.05)
                log[mode] = {"maxdiff": md, "N": r["N"], "rows": rows, "pretrend_p": r["pretrend_test"]["p"]}

    asyncio.run(scenario())
    save("es-reference-dgp", {"stray": stray, **log})
    assert stray == []

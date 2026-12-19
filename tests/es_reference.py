"""Hand-written Stata reference for event-study results.

The reference code is written directly in Stata (forvalues loop over the
window, explicit ``gen`` for every dummy, explicit ``drop`` for trimming) and
runs through ``stata_run`` on a ``frame copy`` of the user's data. It shares
no code with ``stata_apps.event_study``; only the dummy *names* are the same
so the coefficients can be matched by name. The dummies are listed in the same
order (lead_min .. lag_max), because under exact collinearity reghdfe's choice
of which variable to omit depends on the order.
"""

from __future__ import annotations

import math
import re

from helpers import call, text_of

TOL = 1e-8

REF_BUILD = r"""
capture frame drop __ref
frame copy {frame} __ref
frame change __ref
gen long obs_ = _n
gen double r_ = {t} - {g}
{trim}
local rhs
forvalues k = {lo}/{hi} {{
    if `k' == {base} continue
    if `k' < 0 local nm __es_m`=-`k''
    else local nm __es_p`k'
    if "{ep}" == "bin" & `k' == {lo} {{
        gen byte `nm' = !missing(r_) & r_ <= `k'
    }}
    else if "{ep}" == "bin" & `k' == {hi} {{
        gen byte `nm' = !missing(r_) & r_ >= `k'
    }}
    else {{
        gen byte `nm' = !missing(r_) & r_ == `k'
    }}
    local rhs `rhs' `nm'
}}
global REF_RHS `rhs'
"""

REF_FIT = "reghdfe {y} $REF_RHS {controls} {ifc}, absorb({absorb}) vce(cluster {cluster})"


def spec_defaults(spec: dict) -> dict:
    s = {"lead_min": -5, "lag_max": 5, "base": -1, "endpoints": "bin", "controls": [],
         "absorb": [spec["id"], spec["time"]], "cluster": [spec["id"]], **spec}
    s["controls"] = s.get("controls") or []
    return s


def build_code(frame: str, spec: dict) -> str:
    s = spec_defaults(spec)
    lo, hi = s["lead_min"], s["lag_max"]
    trim = (f"drop if !missing(r_) & (r_ < {lo} | r_ > {hi})" if s["endpoints"] == "trim" else "")
    return REF_BUILD.format(frame=frame, t=s["time"], g=s["first_treat"], trim=trim, lo=lo, hi=hi,
                            base=s["base"], ep=s["endpoints"])


def fit_code(spec: dict, ifc: str = "") -> str:
    s = spec_defaults(spec)
    return REF_FIT.format(y=s["outcome"], controls=" ".join(s["controls"]), ifc=(f"if {ifc}" if ifc else ""),
                          absorb=" ".join(s["absorb"]), cluster=" ".join(s["cluster"]))


def rel_of(name: str) -> int:
    m = re.fullmatch(r"(?:o\.)?__es_([mp])(\d+)", name)
    assert m, name
    return -int(m.group(2)) if m.group(1) == "m" else int(m.group(2))


async def run(client, code: str) -> dict:
    res, sc = await call(client, "stata_run", {"code": code})
    assert not res.is_error, text_of(res)[-3000:]
    return sc


async def display(client, expr: str) -> float:
    sc = await run(client, f"display %24.17g {expr}")
    return float(sc["output"].strip().splitlines()[-1])


async def collect(client, spec: dict) -> dict:
    """Read the active reghdfe results (in frame __ref) the hand-written way: e(), then `test` on the leads."""
    s = spec_defaults(spec)
    _, e = await call(client, "stata_inspect", {"what": "e"})
    names = e["matrices"]["b"]["colnames"]
    b = e["matrices"]["b"]["values"][0]
    V = e["matrices"]["V"]["values"]
    coefs, omitted = {}, []
    for j, n in enumerate(names):
        if "__es_" not in n:
            continue
        k = rel_of(n)
        if n.startswith("o.") or V[j][j] == 0:
            omitted.append(k)
        else:
            coefs[k] = (b[j], math.sqrt(V[j][j]))
    leads = [f"__es_m{-k}" for k in sorted(coefs) if k < 0]
    F = p = None
    if leads:
        await run(client, "test " + " ".join(leads))
        _, r = await call(client, "stata_inspect", {"what": "r"})
        F, p = r["scalars"]["F"], r["scalars"]["p"]
    await run(client, f"quietly count if e(sample) & missing({s['first_treat']})")
    nn = int(await display(client, "r(N)"))
    sc = e["scalars"]
    return {"coefs": coefs, "omitted": sorted(omitted), "N": sc["N"], "N_clust": sc.get("N_clust"),
            "df_r": sc["df_r"], "num_singletons": sc.get("num_singletons"), "F": F, "p": p,
            "never_treated_obs": nn, "cmdline": e["macros"].get("cmdline")}


async def reference(client, frame: str, spec: dict) -> dict:
    """Build dummies by hand, run reghdfe, collect, clean up."""
    await run(client, build_code(frame, spec))
    await run(client, fit_code(spec))
    out = await collect(client, spec)
    await run(client, f"frame change {frame}\nframe drop __ref")
    return out


def compare(es: dict, ref: dict, *, tol: float = TOL) -> float:
    """Assert es_estimate == reference; return the max abs difference of coefficients/SEs."""
    assert es["N"] == ref["N"], (es["N"], ref["N"])
    assert es["N_clust"] == ref["N_clust"], (es["N_clust"], ref["N_clust"])
    assert es["df_r"] == ref["df_r"]
    assert (es["num_singletons"] or 0) == (ref["num_singletons"] or 0)
    assert sorted(es["omitted_periods"]) == ref["omitted"], (es["omitted_periods"], ref["omitted"])
    assert es["sample_composition"]["never_treated_obs"] == ref["never_treated_obs"]
    maxdiff = 0.0
    got = {c["rel_time"]: c for c in es["coefficients"] if not c["omitted"]}
    assert set(got) == set(ref["coefs"]), (sorted(got), sorted(ref["coefs"]))
    for k, (b, se) in ref["coefs"].items():
        maxdiff = max(maxdiff, abs(got[k]["coef"] - b), abs(got[k]["se"] - se))
    assert maxdiff < tol, maxdiff
    # under-identified fits released with the advanced switch keep the raw test under exploratory_pretrend_test
    pt = es.get("exploratory_pretrend_test") or es["pretrend_test"]
    if ref["F"] is None:
        assert pt is None
    else:
        assert abs(pt["F"] - ref["F"]) < tol and abs(pt["p"] - ref["p"]) < tol, (pt, ref["F"], ref["p"])
    return maxdiff

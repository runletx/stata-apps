"""Table Kit against real Stata (``real_stata``): every number in a spec equals what Stata reports, cell by cell
(tolerance 1e-12), for descriptive statistics, the four correlation variants (+ corrections), and regression
extraction across estimation commands; row-by-row e(sample) comparison; the read-only guarantee; and the
exported do-files re-run in a NEW batch Stata (tests/dofile_check.run_stata_do, own temp folder) reproduce the panel's numbers.
"""

from __future__ import annotations

import asyncio
import json
import re
import math

import pytest

from helpers import ARTIFACTS, ROOT, call, mcp_client, text_of

pytestmark = pytest.mark.real_stata
TOL = 1e-12
DATA = (ROOT / "tests" / "data").as_posix()
V6 = ["resilience", "slack", "size", "lev", "roa", "kz"]
LOAD = f"""clear all
import delimited using "{DATA}/tk_firms.csv", clear asdouble
do "{DATA}/tk_firms_setup.do"
generate double treat_post = treat * post
label variable treat_post "Treat × Post"
"""


def close(a, b, tol=TOL) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


def _session(name, fn):
    async def go():
        stray: list = []
        async with mcp_client(name, stray) as c:
            out = await fn(c)
        assert not stray, stray
        return out
    return asyncio.run(go())


async def run(c, code):
    r, sc = await call(c, "stata_run", {"code": code})
    assert not r.is_error, text_of(r)[-3000:]
    return sc


async def rmat(c, code, names):
    """Run code, then read r() matrices / scalars through stata_inspect (a second, independent path)."""
    await run(c, code)
    r, sc = await call(c, "stata_inspect", {"what": "r"})
    out = {}
    for n in names:
        if n in sc["matrices"]:
            out[n] = sc["matrices"][n]["values"]
        else:
            out[n] = sc["scalars"].get(n)
    return out


async def table(c, **kw):
    r, sc = await call(c, "stata_table", kw)
    assert not r.is_error, text_of(r)[-3000:]
    return sc["spec"]


# --------------------------------------------------------------------------- summary ----
def test_summary_matches_tabstat():
    async def go(c):
        await run(c, LOAD)
        stats = ["n", "mean", "sd", "min", "max", "p50", "skewness"]
        for kw in ({}, {"by": "soe"}, {"sample": "listwise"}, {"by": "treat", "if_": "year >= 2018 & soe == 0"}):
            sp = await table(c, kind="summary", vars=V6, stats=stats, **kw)
            by, ifc = kw.get("by"), kw.get("if_")
            cmd = (f"tabstat {' '.join(V6)}{' if ' + ifc if ifc else ''}, statistics({' '.join(stats)}) columns(statistics)"
                   f"{' by(' + by + ')' if by else ''}{' casewise' if kw.get('sample') == 'listwise' else ''} save")
            assert sp["provenance"]["commands"] == [cmd]
            want = await rmat(c, cmd, ["StatTotal", "Stat1", "Stat2"])
            blocks = [("total" if by else "", "StatTotal")] + ([("g1", "Stat1"), ("g2", "Stat2")] if by else [])
            n = 0
            for g, m in blocks:
                for vi, v in enumerate(V6):
                    row = next(r for r in sp["rows"] if r["key"] == v)
                    for si, st in enumerate(stats):
                        got = row["cells"][f"{g}:{st}" if g else st]
                        assert close(got, want[m][si][vi]), (kw, g, v, st, got, want[m][si][vi])
                        n += 1
            assert n >= 42
        return True

    _session("tk-summary", go)


# ----------------------------------------------------------------------- correlation ----
def test_correlation_four_variants_and_corrections():
    async def go(c):
        await run(c, LOAD)
        vl = " ".join(V6)
        miss = ", ".join(V6)
        cases = [
            ({"method": "pearson", "sample": "pairwise"}, f"pwcorr {vl}, sig obs", ("C", "sig", "Nobs")),
            ({"method": "pearson", "sample": "listwise"}, f"pwcorr {vl} if !missing({miss}), sig obs", ("C", "sig", "Nobs")),
            ({"method": "spearman", "sample": "pairwise"}, f"spearman {vl}, stats(rho p obs) pw", ("Rho", "P", "Nobs")),
            ({"method": "spearman", "sample": "listwise"}, f"spearman {vl}, stats(rho p obs)", ("Rho", "P", "Nobs")),
            ({"method": "pearson", "sample": "pairwise", "correction": "bonferroni"}, f"pwcorr {vl}, sig obs bonferroni", ("C", "sig", "Nobs")),
            ({"method": "spearman", "sample": "listwise", "correction": "sidak"}, f"spearman {vl}, stats(rho p obs) sidak", ("Rho", "P", "Nobs")),
        ]
        nlist = set()
        for kw, cmd, (mr, mp, mn) in cases:
            sp = await table(c, kind="correlation", vars=V6, **kw)
            assert sp["provenance"]["commands"] == [cmd]
            want = await rmat(c, cmd, [mr, mp, mn])
            for i in range(6):
                for j in range(6):
                    cell = sp["cells"][i][j]
                    assert close(cell["v"], want[mr][i][j]), (kw, i, j)
                    assert close(cell["n"], want[mn][i][j]), (kw, i, j)
                    if i != j:
                        assert close(cell["p"], want[mp][i][j]), (kw, i, j, cell["p"], want[mp][i][j])
            ns = {sp["cells"][i][j]["n"] for i in range(6) for j in range(6) if i != j}
            if kw["sample"] == "listwise":
                assert len(ns) == 1 and sp["provenance"]["sample"]["n"] == ns.pop()
            else:
                assert len(ns) > 1 and sp["provenance"]["sample"]["n_range"][0] < sp["provenance"]["sample"]["n_range"][1]
                nlist.add(kw.get("correction", "none"))
            notes = " ".join(n["en"] for n in sp["notes"])
            assert ("Pairwise" in notes) == (kw["sample"] == "pairwise") and "N =" in notes
        # two variables: spearman stores scalars only
        sp = await table(c, kind="correlation", vars=["lev", "kz"], method="spearman", sample="pairwise")
        want = await rmat(c, "spearman lev kz, stats(rho p obs) pw", ["rho", "p", "N"])
        assert close(sp["cells"][1][0]["v"], want["rho"]) and close(sp["cells"][1][0]["p"], want["p"])
        assert sp["cells"][1][0]["n"] == want["N"]
        return True

    _session("tk-corr", go)


# ------------------------------------------------------------------------ regression ----
MODELS = """
quietly regress resilience treat_post size lev roa
estimates store ols
quietly regress resilience treat_post size lev roa i.year i.industry, vce(cluster firm)
estimates store ols_fe
quietly areg resilience treat_post size lev, absorb(firm) vce(robust)
estimates store ar
quietly xtreg resilience treat_post size lev, fe vce(cluster firm)
estimates store xtfe
quietly reghdfe resilience treat_post size lev roa, absorb(firm year) vce(cluster firm)
estimates store hdfe
generate byte high = resilience > 0.15
quietly logit high treat_post size lev, or
estimates store lgt
quietly probit high treat_post size lev
estimates store prb
quietly logistic high treat_post size lev
estimates store lgs
quietly poisson industry size lev, irr
estimates store poi
quietly mlogit industry size lev if industry <= 3
estimates store mlg
quietly ologit industry size lev
estimates store olg
quietly heckman resilience size lev, select(soe = size roa)
estimates store hk
quietly sureg (resilience size lev) (roa size)
estimates store sur
quietly ivregress 2sls resilience (lev = kz slack) size
estimates store iv
quietly ivreg2 resilience (lev = kz slack) size, robust
estimates store iv2
quietly qreg resilience size lev
estimates store qr
quietly regress resilience i.soe##c.size lev i.industry
estimates store inter
"""


def _rtable(sc):
    m = sc["matrices"]["table"]
    return {"rows": m["rownames"], "cols": m["colnames"], "v": m["values"]}


def test_regression_extraction_across_commands():
    names = ["ols", "ols_fe", "ar", "xtfe", "hdfe", "lgt", "lgs", "prb", "poi", "mlg", "olg", "hk", "sur", "iv", "iv2", "qr", "inter"]

    async def go(c):
        await run(c, LOAD + MODELS)
        report = {}
        for chunk in (names[:6], names[6:12], names[12:]):  # 17 models
            sp = await table(c, kind="regression", estimates=chunk)
            rs_rows = {r["key"]: r for r in sp["rows"]}
            for mi, name in enumerate(chunk):
                mk = f"m{mi + 1}"
                meta = sp["models"][mi]
                assert meta["estimates_name"] == name and meta["tested"], (name, meta["cmd"])
                # e(b), e(V) through stata_inspect after restoring the model (independent path)
                # one name per line (a long display line would wrap)
                code = (f"estimates restore {name}\nlocal __f : colfullnames e(b)\n"
                        "foreach __x of local __f {\n    display \"FULLN `__x'\"\n}")
                r0, _ = await call(c, "stata_run", {"code": code})
                full = [ln[6:].strip() for ln in text_of(r0).splitlines() if ln.startswith("FULLN ")]
                _, e = await call(c, "stata_inspect", {"what": "e"})
                eb = e["matrices"]["b"]
                bvals, V = eb["values"][0], e["matrices"]["V"]["values"]
                await run(c, f"quietly estimates replay {name}{', coef' if name == 'lgs' else ''}")
                _, r = await call(c, "stata_inspect", {"what": "r"})
                rt = _rtable(r) if "table" in r["matrices"] else None
                if rt is None:  # e.g. ivreg2: replay shows its own table, no r(table) -> computed from e(b), e(V)
                    assert meta["inference"] == "e(b)/e(V)" and not meta["replay_ok"], name
                    assert "no_rtable" in {w["code"] for w in sp["warnings"]}
                checked = 0
                for row in sp["rows"]:
                    est = row["est"].get(mk)
                    if not est or est["omitted"]:
                        continue
                    k = _find(full, row, meta)
                    assert k is not None, (name, row["key"], full)
                    assert close(est["b"], bvals[k]), (name, row["key"])
                    assert close(est["se"], math.sqrt(V[k][k])), (name, row["key"])
                    if rt is None:
                        z = abs(est["b"] / est["se"])
                        assert est["dist"] == "z" and close(est["p"], math.erfc(z / math.sqrt(2)), 1e-9), (name, row["key"])
                        checked += 1
                        continue
                    # inference: Stata's own r(table) (t or z, df, p, CI)
                    j = k
                    assert close(est["p"], rt["v"][rt["rows"].index("pvalue")][j], 1e-10), (name, row["key"])
                    assert close(est["ll"], rt["v"][rt["rows"].index("ll")][j], 1e-10), (name, row["key"])
                    assert close(est["ul"], rt["v"][rt["rows"].index("ul")][j], 1e-10), (name, row["key"])
                    assert est["dist"] == ("z" if rt["rows"][2] == "z" else "t"), (name, rt["rows"][2])
                    checked += 1
                assert checked >= 2, name
                assert close(sp["stats"][0]["values"][mk], e["scalars"]["N"])
                report[name] = {"cmd": meta["cmd"], "coefs": checked, "dist": meta["dist"], "inference": meta["inference"],
                                "eqs": meta["eqs"]}
            # eform values = exp(b) etc., equal to Stata's own eform display
            if "lgt" in chunk:
                mk = f"m{chunk.index('lgt') + 1}"
                await run(c, "quietly estimates replay lgt, or")
                _, r = await call(c, "stata_inspect", {"what": "r"})
                rt = _rtable(r)
                est = rs_rows["treat_post"]["est"][mk]
                j = rt["cols"].index("treat_post") if "treat_post" in rt["cols"] else 0
                assert close(est["eb"], rt["v"][0][j], 1e-12) and close(est["ese"], rt["v"][1][j], 1e-12)
                assert close(est["ell"], rt["v"][4][j], 1e-10) and close(est["eul"], rt["v"][5][j], 1e-10)
                assert sp["models"][chunk.index("lgt")]["eform_default"]
        # multi-equation, FE rows and factor terms
        sp = await table(c, kind="regression", estimates=["hdfe", "ols_fe", "inter", "hk", "mlg"])
        keys = [r["key"] for r in sp["rows"]]
        assert any(k.startswith("select:") or k.startswith("soe:") for k in keys) and any(k.startswith("/:") for k in keys)
        fe = {i["key"]: i["values"] for i in sp["indicators"]}
        assert fe["fe:firm"]["m1"] and fe["fe:year"]["m1"] and fe["fe:year"]["m2"] and not fe["fe:firm"]["m2"]
        assert any(r["key"] == "1.soe#c.size" for r in sp["rows"])
        assert any(r["est"].get("m3") and r["est"]["m3"]["omitted"] == "base" for r in sp["rows"])
        (ARTIFACTS / "tablekit-commands.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
        return report

    rep = _session("tk-reg", go)
    assert len(rep) == len(names)


def _find(full, row, meta):
    """Index of a spec row in e(b)'s full names (eq:term, /param, or plain term)."""
    eqs = [f.split(":")[0] if ":" in f else ("/" if f.startswith("/") else "") for f in full]
    terms = [f.split(":", 1)[1] if ":" in f else f.lstrip("/") for f in full]
    main = next((q for q in eqs if q not in ("", "/")), "")
    for k, (q, t) in enumerate(zip(eqs, terms)):
        if t != row["term"]:
            continue
        if row["eq"] == q or (row["eq"] == "" and q in ("", main)):
            return k
    return None


# --------------------------------------------------------------------- samples / read-only ----
def test_same_n_different_sample_and_untested_command():
    async def go(c):
        await run(c, LOAD + """
generate double z1 = size if mod(_n, 10) != 1
generate double z2 = size if mod(_n, 10) != 2
quietly regress resilience z1
estimates store a
quietly regress resilience z2
estimates store b
quietly regress resilience size
estimates store full
capture program drop tkfake
program tkfake, eclass
    syntax varlist
    gettoken y x : varlist
    tempname bb VV
    quietly regress `y' `x'
    matrix `bb' = e(b)
    matrix `VV' = e(V)
    local N = e(N)
    tempvar s
    generate byte `s' = e(sample)
    ereturn post `bb' `VV', esample(`s') obs(`N')
    ereturn local cmd "tkfake"
    ereturn local depvar "`y'"
end
tkfake resilience size lev
estimates store fake
""")
        sp = await table(c, kind="regression", estimates=["a", "b", "full", "fake"])
        codes = {w["code"] for w in sp["warnings"]}
        assert {"sample_differs", "same_n_different_sample", "untested_command", "no_rtable"} <= codes, codes
        chk = sp["sample_check"]
        assert chk["n_esample"][0] == chk["n_esample"][1] and chk["same"][0][1] is False
        assert sp["rerun_code"] is None  # fake has no command
        m4 = sp["models"][3]
        assert m4["inference"] == "e(b)/e(V)" and not m4["replay_ok"] and not m4["tested"]
        # the fallback inference (normal; no e(df_r)) equals Stata's normal() on the same numbers
        await run(c, "estimates restore fake\nscalar __t = _b[size]/_se[size]\nscalar __p = 2*normal(-abs(__t))")
        _, s = await call(c, "stata_inspect", {"what": "e"})
        r, _ = await call(c, "stata_run", {"code": 'display "PVAL " %21.17g __p\nscalar drop __t __p'})
        p_stata = float([ln for ln in text_of(r).splitlines() if ln.startswith("PVAL ")][-1][5:])
        est = next(x for x in sp["rows"] if x["key"] == "size")["est"]["m4"]
        assert close(est["p"], p_stata, 1e-15) and est["dist"] == "z"
        return True

    _session("tk-sample", go)


def test_read_only_guarantee():
    async def go(c):
        await run(c, LOAD + """
quietly regress resilience size lev
estimates store m1
quietly regress resilience size
estimates store m2
sort size
set seed 4242
quietly summarize roa
quietly logit soe size
""")
        async def snap():
            _, d = await call(c, "stata_inspect", {"what": "data"})
            _, e = await call(c, "stata_inspect", {"what": "e"})
            _, r = await call(c, "stata_inspect", {"what": "r"})
            # (this listing itself changes r(): r() of summarize is put back afterwards)
            r2, _ = await call(c, "stata_run", {"code": "estimates dir\ndisplay \"RNG \" c(rngstate)\ndisplay \"CHG \" c(changed)\n"
                                                         "matrix dir\nscalar dir\nmata: mata describe"})
            out = text_of(r2)
            out = out[out.index("\n") + 1:]  # drop the session / epoch header line
            await call(c, "stata_run", {"code": "quietly summarize roa"})  # the listing changed r(): put it back
            d.pop("epoch", None)
            e.pop("epoch", None)
            r.pop("epoch", None)
            return d, e, r, out
        await call(c, "stata_run", {"code": "quietly summarize roa"})  # r() of summarize
        before = await snap()
        await table(c, kind="summary", vars=V6, by="soe", sample="listwise")
        await table(c, kind="correlation", vars=V6, method="spearman")
        await table(c, kind="regression", estimates=["m1", "m2"])
        await table(c, kind="regression")  # the active e() (logit)
        _, sc = await call(c, "kit_vars", {})
        _, sc = await call(c, "kit_estimates", {})
        after = await snap()
        for x, y, what in zip(before, after, ("data", "e()", "r()", "estimates dir / rngstate / changed / matrices / scalars / Mata")):
            if isinstance(x, dict):
                for k in ("session_id",):
                    x.pop(k, None)
                    y.pop(k, None)
            if x != y and isinstance(x, dict):
                diff = {k: (x.get(k), y.get(k)) for k in set(x) | set(y) if x.get(k) != y.get(k)}
                raise AssertionError(f"{what} changed: {str(diff)[:1500]}")
            assert x == y, what
        return True

    _session("tk-readonly", go)


# ---------------------------------------------------------------------- do-file re-run ----
def test_dofiles_rerun_in_fresh_stata(tmp_path):
    from dofile_check import run_stata_do

    out = ARTIFACTS / "tk-dofiles"
    out.mkdir(parents=True, exist_ok=True)
    for f in out.iterdir():
        f.unlink()

    async def go(c):
        await run(c, LOAD + """
quietly reghdfe resilience treat_post, absorb(firm year) vce(cluster firm)
estimates store baseline
quietly reghdfe resilience treat_post size lev roa, absorb(firm year) vce(cluster firm)
estimates store controls
quietly xtreg resilience treat_post size lev, fe vce(cluster firm)
estimates store xtfe
quietly heckman resilience size lev, select(soe = size roa)
estimates store hk
""")
        specs = {"summary": await table(c, kind="summary", vars=V6, by="soe"),
                 "corr": await table(c, kind="correlation", vars=V6, method="spearman", sample="pairwise"),
                 "reg": await table(c, kind="regression", estimates=["baseline", "controls", "xtfe", "hk"])}
        sid = (await call(c, "stata_session", {}))[1]["session_id"]
        paths = {}
        for k, sp in specs.items():
            p = out / f"tk_{k}.do"
            r, sc = await call(c, "kit_export", {"spec_id": sp["id"], "format": "do", "session_id": sid, "path": str(p),
                                                 "write": True})
            assert not r.is_error and sc["written"], text_of(r)
            assert sc["snapshot_path"], sc  # imported CSV: the do-file needs the snapshot next to it
            paths[k] = p
        return specs, paths

    specs, paths = _session("tk-dofile", go)
    for k, p in paths.items():   # these tables are under the cap: the header states full coverage
        head = p.read_text(encoding="utf-8")
        m = re.search(r"已校验 (\d+)/(\d+) 个", head)
        assert m and m.group(1) == m.group(2) and "只覆盖" not in head, (k, head[:1500])
    dumps = {
        "summary": "matrix __R = r(StatTotal) \\ r(Stat1) \\ r(Stat2)",
        "corr": "matrix __R = r(Rho) \\ r(P) \\ r(Nobs)",
        "reg": "",
    }
    results = {}
    for k, p in paths.items():
        wrapper = out / f"run_{k}.do"
        res = out / f"res_{k}.txt"
        lines = [f'do "{p.as_posix()}"', f'file open __fh using "{res.as_posix()}", write replace text']
        if k == "reg":
            lines += ["foreach m in baseline controls xtfe hk {", "    estimates restore `m'", "    local __n : colfullnames e(b)",
                      "    local __i 0", "    foreach __c of local __n {", "        local ++__i",
                      '        file write __fh "`m\'" _tab "`__c\'" _tab %24.17g (el(e(b),1,`__i\')) _tab %24.17g (sqrt(el(e(V),`__i\',`__i\'))) _n',
                      "    }", "}"]
        else:
            # re-run the table's command (the do-file ran it; the asserts already passed) and dump every cell
            lines += [specs[k]["provenance"]["commands"][0].replace("tabstat", "quietly tabstat").replace("spearman", "quietly spearman"),
                      dumps[k], "forvalues i = 1/`=rowsof(__R)' {", "    forvalues j = 1/`=colsof(__R)' {",
                      '        file write __fh %24.17g (el(__R,`i\',`j\')) _n', "    }", "}"]
        lines.append("file close __fh")
        wrapper.write_text("\n".join(lines) + "\n", encoding="utf-8")
        run_stata_do(wrapper, out)
        log = (out / f"run_{k}.log").read_text(encoding="utf-8", errors="replace")
        assert res.exists(), log[-3000:]
        assert "assertion is false" not in log and "r(9);" not in log, log[-3000:]
        results[k] = res.read_text(encoding="utf-8").splitlines()

    # summary: fresh Stata == panel, every cell
    sp = specs["summary"]
    vals = [None if x.strip() == "." else float(x) for x in results["summary"]]
    stats, k = sp["args"]["stats"], len(V6)
    blocks = ["total", "g1", "g2"]
    for b, g in enumerate(blocks):
        for si, st in enumerate(stats):
            for vi, v in enumerate(V6):
                got = vals[(b * len(stats) + si) * k + vi]
                want = next(r for r in sp["rows"] if r["key"] == v)["cells"][f"{g}:{st}"]
                assert close(got, want, 1e-12), (g, st, v)
    sp = specs["corr"]
    vals = [None if x.strip() == "." else float(x) for x in results["corr"]]
    for part, key in enumerate(("v", "p", "n")):
        for i in range(6):
            for j in range(6):
                got = vals[(part * 6 + i) * 6 + j]
                want = sp["cells"][i][j][key] if not (key == "p" and i == j) else None
                assert close(got, want, 1e-12), (key, i, j)
    sp = specs["reg"]
    got = {}
    for line in results["reg"]:
        m, name, b, se = line.split("\t")
        got[(m, name)] = (float(b) if b.strip() != "." else None, float(se) if se.strip() != "." else None)
    n = 0
    for mi, m in enumerate(sp["models"]):
        for row in sp["rows"]:
            e = row["est"].get(f"m{mi + 1}")
            if not e or e["omitted"]:
                continue
            cands = [v for (mm, nm), v in got.items() if mm == m["estimates_name"] and nm.split(":")[-1].lstrip("/") == row["term"]
                     and (not row["eq"] or nm.startswith(row["eq"]) or row["eq"] == "/")]
            assert cands, (m["estimates_name"], row["key"])
            assert any(close(b, e["b"], 1e-10) and close(se, e["se"], 1e-10) for b, se in cands), (m["estimates_name"], row["key"])
            n += 1
    assert n >= 15
    (ARTIFACTS / "tk-dofiles-rerun.json").write_text(json.dumps({"summary_cells": len(stats) * k * 3, "corr_cells": 108,
                                                                 "reg_coefs": n}), encoding="utf-8")

def test_common_active_weighted():
    async def go(c):
        await run(c, LOAD + """
gen byte _tk_common=9
gen double wt=1
reg resilience size if size>0 in 1/1800 [aw=wt]
est store base
gen byte wanted=e(sample) & mod(_n,7)!=0
reg resilience size if mod(_n,7)!=0
scalar originalN=e(N)
""")
        sp = await table(c, kind="regression", estimates=["base", "."])
        await run(c, sp["rerun_code"] + """
assert e(N)==originalN
est restore base_common
assert e(sample)==wanted
est restore m_current_common
assert e(sample)==wanted
assert _tk_common==9
""")
        conflict, _ = await call(c, "stata_run", {"code": sp["rerun_code"]})
        assert conflict.is_error and "already exists" in text_of(conflict)
        await run(c, """
estimates drop m_current_common
gen g=ceil(_n/4)
reghdfe resilience size, absorb(g)
est store hd
reg resilience size if _n==1 | _n>4
""")
        sp = await table(c, kind="regression", estimates=["hd", "."])
        await run(c, sp["rerun_code"] + """
est restore hd_common
assert e(sample)==(g>1)
est restore m_current_common
assert e(sample)==(g>1)
""")
        await run(c, "reg resilience size if g==1\nest store first\nreg resilience size if g>1")
        sp = await table(c, kind="regression", estimates=["first", "."])
        assert sp["rerun_code"] is None and sp["sample_check"]["common"] == 0
    _session("common", go)

def test_unverified_same_rows():
    async def go(c):
        await run(c, LOAD + """
reg resilience size
est store old
replace resilience=resilience*10
reg resilience size
est store new
""")
        sp = await table(c, kind="regression", estimates=["old", "new"])
        assert sp["sample_check"]["same"][0][1]
        assert "version_unknown" in {w["code"] for w in sp["warnings"]}
        assert sp["sample_check"]["versions"] == {"old": "unknown", "new": "verified"}
        row = next(r for r in sp["rows"] if r["key"] == "size")
        assert close(row["est"]["m1"]["b"]*10, row["est"]["m2"]["b"])
    _session("unverified", go)


def test_estimation_versions(tmp_path):
    async def go(c):
        async def check(state):
            sp = await table(c, kind="regression", estimates=["m"])
            assert sp["sample_check"]["versions"] == {"m": state}
            r, chart = await call(c, "stata_chart", {"kind": "point_interval", "estimates": ["m"]})
            assert not r.is_error, text_of(r)
            assert chart["spec"]["sample_check"]["versions"] == {"m": state}
            assert [w["code"] for w in sp["warnings"] if w["code"].startswith("version_")] == (
                [] if state == "verified" else ["version_" + state])

        fit = "reg price mpg\nest store m"
        path = (tmp_path / "m.ster").as_posix()
        await run(c, "sysuse auto, clear\nreg price mpg")
        await run(c, "est store m")
        await check("verified")
        await run(c, "reg price weight\nest store other")
        await check("verified")
        await run(c, "replace price=price*2")
        await check("changed")
        await run(c, fit + "\nreplace price=price*2")
        await check("unknown")
        await run(c, fit + f'\nestimates save "{path}", replace')
        await check("verified")
        await run(c, f'estimates use "{path}"\nest store m')
        await check("unknown")
        await run(c, fit)
        await check("verified")
        _, sc = await call(c, "stata_session", {"action": "reset"})
        assert sc["status"] == "reset"
        await run(c, f'sysuse auto, clear\nestimates use "{path}"\nest store m')
        await check("unknown")
    _session("versions", go)

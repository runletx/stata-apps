"""Chart Kit pickers, small panels and the mediation re-fit with real Stata.

* kit_vars: codes on few rows (bt and bg of the band demo, tie of the edge list, event of the survival rows) are
  role ``other`` -- no group / panel / slice picker offers them --; region / industry / soe stay group codes with
  their number of groups (#17);
* a facet panel too small for its fitted curve is drawn without it and says so; the other panels keep their
  curves, the chart does not fail, and its do-file re-runs in a fresh Stata with every assert passing (#17);
* faceting by bt (a case seen in testing) draws a chart instead of failing;
* the panel re-fits a mediation diagram with other variables: the fixed sem template, e() and the
  stored estimates restored, nothing stored, data and variable order unchanged; the re-fitted diagram's do-file
  re-runs in a fresh Stata (it re-estimates sem and asserts every edge and effect).
"""

from __future__ import annotations

import asyncio
import re

import pytest

from helpers import ARTIFACTS, ROOT, call, mcp_client, text_of

pytestmark = pytest.mark.real_stata
DATA = (ROOT / "tests" / "data").as_posix()
SETUP = f"""clear all
import delimited using "{DATA}/tk_firms.csv", clear asdouble
do "{DATA}/tk_firms_setup.do"
do "{DATA}/ck_setup.do"
do "{DATA}/ck_b_setup.do"
generate byte tiny = cond(_n <= 3, 1, 2)
label define tiny_l 1 "Three firms" 2 "The rest"
label values tiny tiny_l
"""


def _session(name, fn):
    async def go():
        stray: list = []
        async with mcp_client(name, stray) as c:
            out = await fn(c)
        assert not stray, stray
        return out
    return asyncio.run(go())


async def _ok(c, tool, args):
    r, sc = await call(c, tool, args)
    assert not r.is_error, text_of(r)[-3000:]
    return sc


def _rerun(do, out, name):
    from dofile_check import run_stata_do

    wrapper = out / f"run_{name}.do"
    wrapper.write_text(f'do "{do.as_posix()}"\n', encoding="utf-8")
    run_stata_do(wrapper, out)
    log = (out / f"run_{name}.log").read_text(encoding="utf-8", errors="replace")
    assert "assertion is false" not in log, log[-3000:]
    assert not any(f"r({k});" in log for k in range(1, 2000)), log[-3000:]
    m = re.search(r"图上的数字：已核对 (\d+) 处，均与面板一致", log)
    assert m and int(m.group(1)) >= 4, log[-2000:]
    return int(m.group(1))


def test_roles_small_panels_and_mediation_refit():
    out = ARTIFACTS / "chartkit-roles"
    out.mkdir(parents=True, exist_ok=True)
    for f in out.iterdir():
        f.unlink()

    async def go(c):
        await _ok(c, "stata_run", {"code": SETUP})
        sid = (await call(c, "stata_session", {}))[1]["session_id"]
        v = await _ok(c, "kit_vars", {})
        res = {"vars": {x["name"]: x for x in v["vars"]}}
        # a facet whose first panel has 3 observations: drawn without its curve, said on the panel
        sc = await _ok(c, "stata_chart", {"kind": "facet", "y": "margin", "x": "size", "fit": "quadratic",
                                          "options": {"of": "scatter", "by": "tiny"}, "mode": "panel"})
        res["tiny"] = sc["spec"]
        p = out / "fix2_facet_tiny.do"
        await _ok(c, "kit_export", {"spec_id": sc["spec"]["id"], "format": "do", "session_id": sid, "path": str(p),
                                    "write": True, "lang": "zh"})
        res["tiny_do"] = p
        # a case seen in testing: panels by bt (8 panels of 2 points) -> a chart, every panel without a curve
        sc = await _ok(c, "stata_chart", {"kind": "facet", "y": "margin", "x": "size", "fit": "quadratic",
                                          "options": {"of": "scatter", "by": "region"}, "mode": "panel"})
        r, bt = await call(c, "kit_data", {"spec_id": sc["spec"]["id"], "session_id": sid, "patch": {"by": "bt"}})
        assert not r.is_error, text_of(r)
        res["bt"] = bt["spec"]
        # mediation: re-fitted by the panel with other variables; read-only
        r0, before = await call(c, "stata_run", {"code": "estimates dir\ndisplay \"CMD \" e(cmd) \" N \" e(N)\n"
                                                         "describe, short\ndatasignature\ndisplay \"ORDER `: char _dta[__x]'\"\n"
                                                         "ds"})
        sc = await _ok(c, "stata_chart", {"kind": "mediation", "y": "perf", "x": "size",
                                          "options": {"mediators": ["dig", "inno"]}, "mode": "panel"})
        r, m2 = await call(c, "kit_data", {"spec_id": sc["spec"]["id"], "session_id": sid,
                                           "patch": {"mediators": ["inno"], "controls": ["lev", "roa"]}})
        assert not r.is_error, text_of(r)
        res["med"] = m2["spec"]
        p = out / "fix2_mediation_refit.do"
        await _ok(c, "kit_export", {"spec_id": m2["spec"]["id"], "format": "do", "session_id": sid, "path": str(p),
                                    "write": True, "lang": "zh"})
        res["med_do"] = p
        r1, after = await call(c, "stata_run", {"code": "estimates dir\ndisplay \"CMD \" e(cmd) \" N \" e(N)\n"
                                                        "describe, short\ndatasignature\ndisplay \"ORDER `: char _dta[__x]'\"\n"
                                                        "ds"})
        res["ro"] = (text_of(r0).split("\n", 1)[1], text_of(r1).split("\n", 1)[1])
        return res

    res = _session("chartkit-roles", go)
    V = res["vars"]
    for n in ("bt", "bg", "tie", "event"):
        assert V[n]["role"] == "other", (n, V[n])
    assert V["region"]["role"] == "category" and V["region"]["levels"] == 3
    assert V["industry"]["levels"] == 8 and V["soe"]["levels"] == 2
    assert V["dur"]["role"] == "continuous" and V["size"]["role"] == "continuous"

    tiny = res["tiny"]
    small, rest = tiny["panels"]
    assert small["note"]["zh"] == "观测太少，未拟合" and small["note"]["en"] == "Too few observations; not fitted"
    assert not small["spec"]["fit"] and not any(L["role"] == "fit" for L in small["spec"]["layers"])
    assert rest["note"] is None and rest["spec"]["fit"]["method"] == "quadratic"
    assert any("没有拟合线的小图" in n["zh"] for n in tiny["notes"])
    bt = res["bt"]
    assert len(bt["panels"]) == 8 and all(p["note"] for p in bt["panels"])

    med = res["med"]
    assert [n["id"] for n in med["nodes"] if n["role"] == "m"] == ["inno"]
    assert med["model"]["cmdline"] == "sem (inno <- size lev roa) (perf <- inno size lev roa), nocapslatent level(95.0)"
    assert res["ro"][0] == res["ro"][1], res["ro"]       # stored estimates, e(), data, variable order unchanged

    n1 = _rerun(res["tiny_do"], ARTIFACTS / "chartkit-roles", "facet_tiny")
    n2 = _rerun(res["med_do"], ARTIFACTS / "chartkit-roles", "mediation_refit")
    (ARTIFACTS / "chartkit-roles-dofiles.txt").write_text(f"facet_tiny {n1}\nmediation_refit {n2}\n", encoding="utf-8")

"""Chart Kit B batch and node-and-edge diagrams against real Stata (``real_stata``).

* every number of the 21 B-batch charts equals an independent computation (tests/ck_reference_b.py), through the
  MCP tool exactly as the model calls it;
* the paper-figure do-files re-run in a NEW batch Stata: their ``assert`` lines pass (path diagrams re-estimate the
  stored model and assert every edge) and the paper figure is drawn and exported (PDF); the PDF export of the
  panel (Stata ``graph export``) works for every new kind;
* read-only: data, sort order, e(), r(), stored estimates, RNG state, c(type), c(changed), matrices, scalars, frames
  and graphs are the same before and after every B kind (mediation fits sem inside ``_estimates hold``);
* the panel re-fits a mediation diagram only with the fixed sem template (variable roles, level) and
  leaves e(), the stored estimates, the data and the variable order as they were; a path diagram of a name that is
  not a stored sem / gsem result fails and changes nothing.
"""

from __future__ import annotations

import asyncio
import json
import re

import pytest

import ck_reference_b as ckb
from helpers import ARTIFACTS, ROOT, call, mcp_client, text_of

pytestmark = pytest.mark.real_stata
DATA = (ROOT / "tests" / "data").as_posix()
SETUP = f"""clear all
import delimited using "{DATA}/tk_firms.csv", clear asdouble
do "{DATA}/tk_firms_setup.do"
do "{DATA}/ck_setup.do"
do "{DATA}/ck_b_setup.do"
"""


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


async def chart(c, args):
    r, sc = await call(c, "stata_chart", {**args, "mode": "panel"})
    assert not r.is_error, text_of(r)[-3000:]
    return sc


def test_b_numbers_match_an_independent_computation():
    out = ARTIFACTS / "ck-reference-b"
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("*.csv"):
        f.unlink()

    async def go(c):
        await run(c, SETUP)
        specs = {n: (await chart(c, a))["spec"] for n, (a, _) in ckb.CASES_B.items()}
        await run(c, ckb.reference_code(out))
        return specs

    specs = _session("ckb-numbers", go)
    ref = ckb.load(out)
    counts = {n: ckb.compare(n, specs[n], ref) for n in ckb.CASES_B}
    assert sum(counts.values()) > 3500, counts
    gold = json.loads((ROOT / "tests" / "golden" / "chart_reference_b.json").read_text(encoding="utf-8"))
    for n in ckb.CASES_B:   # the Mock replays exactly what real Stata gave
        ckb.compare(n, specs[n], gold)
    (ARTIFACTS / "ckb-numbers.json").write_text(json.dumps(counts, indent=1), encoding="utf-8")


DO_CASES_ALL = ["box_over", "band_over", "area_pct", "spike_mean", "step_median", "km_soe", "heat_corr", "heat_mean",
            "pie_count", "facet_hist", "facet_scatter", "matrix3", "mediation2", "path_sem1", "network_dir"]
DO_CASES = [c for c in DO_CASES_ALL if not __import__("os").environ.get("CKB_DO") or c in __import__("os").environ["CKB_DO"].split(",")]


def test_b_paper_figure_dofiles_rerun_in_fresh_stata_and_pdf():
    from dofile_check import run_stata_do

    out = ARTIFACTS / "ckb-dofiles"
    out.mkdir(parents=True, exist_ok=True)
    for f in out.iterdir():
        f.unlink()

    async def go(c):
        await run(c, SETUP)
        sid = (await call(c, "stata_session", {}))[1]["session_id"]
        res = {}
        for n in DO_CASES:
            sp = (await chart(c, ckb.CASES_B[n][0]))["spec"]
            p = out / f"ckb_{n}.do"
            r, sc = await call(c, "kit_export", {"spec_id": sp["id"], "format": "do", "session_id": sid,
                                                 "path": str(p), "write": True, "lang": "zh"})
            assert not r.is_error and sc["written"], text_of(r)
            pdf = out / f"panel_{n}.pdf"   # the panel's PDF export (Stata graph export in the MCP session)
            r, sc = await call(c, "kit_export", {"spec_id": sp["id"], "format": "pdf", "session_id": sid,
                                                 "path": str(pdf), "write": True, "lang": "en"})
            assert not r.is_error and pdf.read_bytes()[:4] == b"%PDF", (n, text_of(r))
            res[n] = (sp, p)
        _, g = await call(c, "stata_graph", {"action": "list"})
        assert not [x for x in g.get("graphs") or [] if x.startswith("__sa_fig")], g   # temporary graphs dropped
        return res

    res = _session("ckb-dofile", go)
    summary = {}
    for n, (sp, p) in res.items():
        wrapper = out / f"run_{n}.do"
        pdf = out / f"fig_{n}.pdf"
        wrapper.write_text(f'do "{p.as_posix()}"\ngraph export "{pdf.as_posix()}", as(pdf) name(ck_figure) replace\n',
                           encoding="utf-8")
        run_stata_do(wrapper, out)
        log = (out / f"run_{n}.log").read_text(encoding="utf-8", errors="replace")
        assert "assertion is false" not in log, (n, log[-3000:])
        assert not any(f"r({k});" in log for k in range(1, 2000)), (n, log[-3000:])
        assert pdf.exists() and pdf.stat().st_size > 1000, (n, log[-2000:])
        m = re.search(r"图上的数字：已核对 (\d+) 处，均与面板一致", log)
        assert m and int(m.group(1)) >= 4, (n, log[-2000:])
        summary[n] = int(m.group(1))
    (ARTIFACTS / "ckb-dofiles-rerun.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")


def test_b_read_only_and_no_refit():
    async def go(c):
        await run(c, SETUP + "sort size\nset seed 4242\nquietly summarize roa\nframe create keepme\n"
                             "twoway scatter roa size, name(gkeep)\n")

        async def snap():
            _, d = await call(c, "stata_inspect", {"what": "data"})
            _, e = await call(c, "stata_inspect", {"what": "e"})
            _, r = await call(c, "stata_inspect", {"what": "r"})
            r2, _ = await call(c, "stata_run", {"code": "estimates dir\ndisplay \"RNG \" c(rngstate)\ndisplay \"CHG \" "
                                                         "c(changed)\ndisplay \"TYPE \" c(type)\ndisplay \"SORT \" "
                                                         "\"`: sortedby'\"\nmatrix dir\nscalar dir\nframe dir\n"
                                                         "datasignature\ngraph dir\nmata: mata describe\nst"})
            o = text_of(r2)
            o = o[o.index("\n") + 1:]
            await call(c, "stata_run", {"code": "quietly summarize roa"})
            for x in (d, e, r):
                x.pop("epoch", None)
                x.pop("session_id", None)
            return d, e, r, o

        await call(c, "stata_run", {"code": "quietly summarize roa"})
        before = await snap()
        sid = (await call(c, "stata_session", {}))[1]["session_id"]
        specs = {}
        for n, (a, _) in ckb.CASES_B.items():
            specs[n] = (await chart(c, a))["spec"]
        # panel re-runs of read-only recipes work; a mediation diagram is re-fitted by the panel only with the fixed
        # sem template -- inside the same read-only snapshot below
        r, sc = await call(c, "kit_data", {"spec_id": specs["box_over"]["id"], "session_id": sid,
                                           "patch": {"over": "region"}})
        assert not r.is_error and len(sc["spec"]["groups"]) == 3
        for patch, meds, ctl in (({}, ["dig", "inno"], []), ({"level": 90}, ["dig", "inno"], []),
                                 ({"mediators": ["dig"], "controls": ["lev"]}, ["dig"], ["lev"])):
            r, sc = await call(c, "kit_data", {"spec_id": specs["mediation2"]["id"], "session_id": sid, "patch": patch})
            assert not r.is_error, (patch, text_of(r))
            sp = sc["spec"]
            assert [n["id"] for n in sp["nodes"] if n["role"] == "m"] == meds, patch
            assert sp["model"]["cmdline"].startswith("sem ") and all(c_ in sp["model"]["cmdline"] for c_ in ctl)
            assert sp["model"]["cmdline"] in sp["provenance"]["commands"]
            if "level" in patch:
                assert sp["level"] == 90
        for patch in ({"options": {"vce": "bootstrap"}}, {"mediators": ["dig;shell"]}, {"x": "perf"},
                      {"controls": ["lev", "roa", "q1", "q2", "q3", "p1", "p2"]}):
            r, sc = await call(c, "kit_data", {"spec_id": specs["mediation2"]["id"], "session_id": sid, "patch": patch})
            assert r.is_error and sc["status"] == "invalid_arguments", patch
        r, sc = await call(c, "kit_data", {"spec_id": specs["path_sem1"]["id"], "session_id": sid,
                                           "patch": {"standardized": True}})
        assert not r.is_error and sc["spec"]["standardized"]
        r, sc = await call(c, "stata_chart", {"kind": "path", "estimates": "m1", "mode": "panel"})
        assert r.is_error and "not a sem" in text_of(r)
        r, sc = await call(c, "stata_chart", {"kind": "path", "estimates": "nosuch", "mode": "panel"})
        assert r.is_error and "never fits" in text_of(r)
        for n in ("km_soe", "network_dir", "facet_hist"):
            r, _ = await call(c, "kit_export", {"spec_id": specs[n]["id"], "format": "csv", "session_id": sid})
            assert not r.is_error
        after = await snap()
        for x, y, what in zip(before, after, ("data", "e()", "r()", "estimates / rng / changed / type / sort / "
                                                                   "matrices / scalars / frames / signature / graphs")):
            if x != y and isinstance(x, dict):
                diff = {k: (x.get(k), y.get(k)) for k in set(x) | set(y) if x.get(k) != y.get(k)}
                raise AssertionError(f"{what} changed: {str(diff)[:1500]}")
            assert x == y, (what, x, y)
        return True

    _session("ckb-readonly", go)

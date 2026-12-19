"""Chart Kit against real Stata (``real_stata``).

* every number of 18 charts equals an independent computation (tests/ck_reference.py: recounted histogram bins,
  kernel densities summed by hand with Silverman's bandwidth, ``ci means``, fits rebuilt from e(b) / e(V), the
  turning point by formula and by ``nlcom``, lpoly by weighted least squares, coefficient plots from e(b) / e(V));
* the exported paper-figure do-files re-run in a NEW batch Stata: their ``assert`` lines (every number of the
  chart, 1e-8) pass, the coefficient plot's models are re-estimated, and the paper figure is drawn and exported;
* read-only guarantee: data, sort order, e(), r(), stored estimates, RNG state, c(type), c(changed), matrices,
  scalars and frames are the same before and after every chart kind (incl. a sampled scatter and a panel re-run);
* the panel cannot fit a model: a coefficient plot of a name that is not stored fails and changes nothing.
"""

from __future__ import annotations

import asyncio
import json

import pytest

import ck_reference as ck
from helpers import ARTIFACTS, ROOT, call, mcp_client, text_of

pytestmark = pytest.mark.real_stata
DATA = (ROOT / "tests" / "data").as_posix()
SETUP = f"""clear all
import delimited using "{DATA}/tk_firms.csv", clear asdouble
do "{DATA}/tk_firms_setup.do"
do "{DATA}/ck_setup.do"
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


# ------------------------------------------------------------------------- numbers ----
def test_every_number_matches_an_independent_computation():
    out = ARTIFACTS / "ck-reference"
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("*.csv"):
        f.unlink()

    async def go(c):
        await run(c, SETUP)
        specs = {n: (await chart(c, a))["spec"] for n, (a, _) in ck.CASES.items()}
        await run(c, ck.reference_code(out))
        return specs

    specs = _session("ck-numbers", go)
    ref = ck.load(out)
    counts = {n: ck.compare(n, specs[n], ref) for n in ck.CASES}
    assert sum(counts.values()) > 6000, counts
    # the panel's numbers are the recorded ones too (the Mock replays exactly what real Stata gave)
    gold = json.loads((ROOT / "tests" / "golden" / "chart_reference.json").read_text(encoding="utf-8"))
    for n in ck.CASES:
        ck.compare(n, specs[n], gold)
    (ARTIFACTS / "ck-numbers.json").write_text(json.dumps(counts, indent=1), encoding="utf-8")


# ------------------------------------------------------------------------- do-file ----
DO_CASES = ["hist_default", "hist_freq_if", "density_over", "density_vars_gauss", "bar_ci", "bar_median_vars",
            "line_means", "fit_quadratic", "fit_spline", "fit_lpoly", "fit_lowess", "scatter_sampled", "means_data",
            "coef_models"]


def test_paper_figure_dofiles_rerun_in_fresh_stata():
    from dofile_check import run_stata_do

    out = ARTIFACTS / "ck-dofiles"
    out.mkdir(parents=True, exist_ok=True)
    for f in out.iterdir():
        f.unlink()

    async def go(c):
        await run(c, SETUP)
        sid = (await call(c, "stata_session", {}))[1]["session_id"]
        res = {}
        for n in DO_CASES:
            sp = (await chart(c, ck.CASES[n][0]))["spec"]
            p = out / f"ck_{n}.do"
            r, sc = await call(c, "kit_export", {"spec_id": sp["id"], "format": "do", "session_id": sid,
                                                 "path": str(p), "write": True, "lang": "zh"})
            assert not r.is_error and sc["written"], text_of(r)
            assert sc["snapshot_path"], sc
            res[n] = (sp, p)
        return res

    res = _session("ck-dofile", go)
    summary = {}
    for n, (sp, p) in res.items():
        wrapper = out / f"run_{n}.do"
        pdf = out / f"fig_{n}.pdf"
        lines = [f'do "{p.as_posix()}"', f'graph export "{pdf.as_posix()}", as(pdf) name(ck_figure) replace']
        if sp["kind"] == "chart.point_interval" and sp.get("source") == "estimates":
            resf = out / f"res_{n}.txt"
            lines += [f'file open __fh using "{resf.as_posix()}", write replace text',
                      "foreach m in m1 m2 m3 {", "    estimates restore `m'", "    local __n : colfullnames e(b)",
                      "    foreach __c of local __n {",
                      '        file write __fh "`m\'" _tab "`__c\'" _tab %24.17g (_b[`__c\']) _tab %24.17g (_se[`__c\']) _n',
                      "    }", "}", "file close __fh"]
        wrapper.write_text("\n".join(lines) + "\n", encoding="utf-8")
        run_stata_do(wrapper, out)
        log = (out / f"run_{n}.log").read_text(encoding="utf-8", errors="replace")
        assert "assertion is false" not in log, (n, log[-3000:])
        assert not any(f"r({k});" in log for k in range(1, 2000)), (n, log[-3000:])
        assert pdf.exists() and pdf.stat().st_size > 1000, (n, log[-2000:])
        import re
        m = re.search(r"图上的数字：已核对 (\d+) 处，均与面板一致", log)
        if sp.get("source") == "estimates":
            got = {}
            for line in (out / f"res_{n}.txt").read_text(encoding="utf-8").splitlines():
                mm, nm, b, se = line.split("\t")
                got[(mm, nm)] = (float(b), float(se))
            k = 0
            for ser in sp["series"]:
                for pt in ser["pts"]:
                    if pt["b"] is None:
                        continue
                    b, se = got[(ser["label"]["en"], pt["cat"])]
                    assert abs(b - pt["b"]) <= 1e-10 * max(1, abs(b)) and abs(se - pt["se"]) <= 1e-10 * max(1, abs(se))
                    k += 1
            assert k >= 10
            summary[n] = {"coefficients": k}
        else:
            assert m, (n, log[-2000:])
            summary[n] = {"asserts": int(m.group(1))}
            assert int(m.group(1)) >= 4, (n, m.group(1))
    (ARTIFACTS / "ck-dofiles-rerun.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")


# ----------------------------------------------------------------------- read-only ----
def test_read_only_guarantee():
    async def go(c):
        await run(c, SETUP + """
sort size
set seed 4242
quietly summarize roa
quietly logit soe size
frame create keepme
""")

        async def snap():
            _, d = await call(c, "stata_inspect", {"what": "data"})
            _, e = await call(c, "stata_inspect", {"what": "e"})
            _, r = await call(c, "stata_inspect", {"what": "r"})
            r2, _ = await call(c, "stata_run", {"code": "estimates dir\ndisplay \"RNG \" c(rngstate)\ndisplay \"CHG \" "
                                                         "c(changed)\ndisplay \"TYPE \" c(type)\ndisplay \"SORT \" "
                                                         "\"`: sortedby'\"\nmatrix dir\nscalar dir\nframe dir\n"
                                                         "datasignature\nmata: mata describe"})
            out = text_of(r2)
            out = out[out.index("\n") + 1:]
            await call(c, "stata_run", {"code": "quietly summarize roa"})
            for x in (d, e, r):
                x.pop("epoch", None)
                x.pop("session_id", None)
            return d, e, r, out

        await call(c, "stata_run", {"code": "quietly summarize roa"})
        before = await snap()
        sid = (await call(c, "stata_session", {}))[1]["session_id"]
        last = None
        for n, (a, _) in ck.CASES.items():
            last = (await chart(c, a))["spec"]
        sp = (await chart(c, ck.CASES["fit_linear"][0]))["spec"]
        r, sc = await call(c, "kit_data", {"spec_id": sp["id"], "session_id": sid, "patch": {"fit": "quadratic"}})
        assert not r.is_error and sc["spec"]["fit"]["method"] == "quadratic"
        r, _ = await call(c, "kit_export", {"spec_id": last["id"], "format": "csv", "session_id": sid})
        assert not r.is_error
        after = await snap()
        for x, y, what in zip(before, after, ("data", "e()", "r()", "estimates / rngstate / changed / type / sort / "
                                                                   "matrices / scalars / frames / signature / Mata")):
            if x != y and isinstance(x, dict):
                diff = {k: (x.get(k), y.get(k)) for k in set(x) | set(y) if x.get(k) != y.get(k)}
                raise AssertionError(f"{what} changed: {str(diff)[:1500]}")
            assert x == y, (what, x, y)
        return True

    _session("ck-readonly", go)


def test_panel_never_fits_a_model():
    async def go(c):
        await run(c, SETUP + "quietly regress resilience size\n")
        _, e0 = await call(c, "stata_inspect", {"what": "e"})
        r, sc = await call(c, "stata_chart", {"kind": "point_interval", "estimates": ["nosuchmodel"], "mode": "panel"})
        assert r.is_error, text_of(r)
        sp = await chart(c, {"kind": "point_interval", "estimates": ["m1"]})
        sid = sp["session_id"]
        # a recipe change can only name other stored estimates; y / over / a model command are refused
        for patch in ({"y": ["size"]}, {"cmd": "regress size lev"}, {"estimates": ["m1; regress size lev"]}):
            r, sc = await call(c, "kit_data", {"spec_id": sp["spec"]["id"], "session_id": sid, "patch": patch})
            assert r.is_error and sc["status"] == "invalid_arguments", (patch, text_of(r))
        _, e1 = await call(c, "stata_inspect", {"what": "e"})
        e0.pop("epoch", None)
        e1.pop("epoch", None)
        assert e0 == e1
        return True

    _session("ck-nofit", go)


# ---------------------------------------------------------------------- Graph Viewer ----
def test_graph_viewer_real_stata():
    import base64

    out = ARTIFACTS / "gv-export"
    out.mkdir(parents=True, exist_ok=True)
    for f in out.iterdir():
        f.unlink()

    async def go(c):
        await run(c, "clear all\ngraph drop _all")
        r, sc = await call(c, "stata_graph_view", {"mode": "panel"})
        assert not r.is_error and sc["spec"]["name"] is None and "No graph in memory" in text_of(r)
        await run(c, SETUP + """
twoway scatter margin size, name(g1) title("营业利润率 Margin")
histogram size, name(g2)
quietly summarize roa
""")
        _, r0 = await call(c, "stata_inspect", {"what": "r"})
        r, sc = await call(c, "stata_graph_view", {"name": "g1", "mode": "panel"})
        assert not r.is_error, text_of(r)
        sp, sid = sc["spec"], sc["session_id"]
        assert sp["name"] == "g1" and sp["graphs"] == ["g1", "g2"] and sp["current"] == "g2"
        r, g = await call(c, "gv_render", {"name": "g1", "format": "svg", "session_id": sid})
        svg = base64.b64decode(g["data_b64"]).decode("utf-8")
        assert "<svg" in svg and "营业利润率 Margin" in svg
        r, g = await call(c, "gv_render", {"name": "g1", "format": "png", "session_id": sid})
        png = base64.b64decode(g["data_b64"])
        assert png.startswith(b"\x89PNG") and int.from_bytes(png[16:20], "big") == 2000
        for fmt in ("png", "svg", "pdf"):
            r, ex = await call(c, "kit_export", {"spec_id": sp["id"], "format": fmt, "session_id": sid, "write": True,
                                                 "path": str(out / f"g1.{fmt}")})
            assert not r.is_error and ex["written"] and (out / f"g1.{fmt}").stat().st_size > 1000, text_of(r)
        r, ex = await call(c, "kit_export", {"spec_id": sp["id"], "format": "pdf", "session_id": sid, "write": True,
                                             "path": str(out / "g1.pdf")})
        assert r.is_error and "exists" in text_of(r)
        assert (out / "g1.pdf").read_bytes().startswith(b"%PDF")
        assert not [f for f in out.iterdir() if f.name.startswith(".~sa_")]
        # switching graphs in the panel (kit_data) and the list
        r, sw = await call(c, "kit_data", {"spec_id": sp["id"], "session_id": sid, "patch": {"name": "g2"}})
        assert not r.is_error and sw["spec"]["name"] == "g2"
        r, ls = await call(c, "gv_list", {"session_id": sid})
        assert ls["graphs"] == ["g1", "g2"]
        # nothing changed: r() and the current graph
        _, r1 = await call(c, "stata_inspect", {"what": "r"})
        r0.pop("epoch", None)
        r1.pop("epoch", None)
        assert r0 == r1
        _, gl = await call(c, "stata_graph", {"action": "list"})
        assert gl["current"] == "g2", gl
        # clients without the panel get a PNG preview
        r, sc = await call(c, "stata_graph_view", {"name": "g1", "mode": "browser"})
        assert not r.is_error and sc["preview_included"] and "browser" in sc
        return True

    _session("gv-real", go)

"""Do-file text generation without Stata (runs in CI). The numerical check is test_export.py (real Stata)."""

from __future__ import annotations

import pytest

from stata_apps import dofile
from stata_apps import event_study as es

pytestmark = pytest.mark.mock

ROLES = {"outcome": "y", "id": "id", "time": "year", "first_treat": "g", "treat": None}
META = {"stata_version": "18", "edition": "MP", "born_date": "07 Jun 2023", "reghdfe": "version 6.12.3 08aug2023",
        "ftools": "version 2.50.0 09jan2026", "filename": None, "changed": True, "N": 3390,
        "datasignature": "3390:8(1):2:3"}


def spec(**kw):
    p = es.validate({**ROLES, **kw})
    p["label"] = kw.get("label", "current")
    return p


def test_dynamic_trim_controls_placeholder():
    s = spec(endpoints="trim", controls=["x", "z"], cluster=["state"], lead_min=-4, lag_max=3, base=-2)
    src = dofile.data_source(META, None)
    assert src["kind"] == "placeholder"
    code = dofile.build(kind="estimate", roles=ROLES, specs=[s], results=[None], meta=META, source=src)
    assert "请在此加载你的数据" in code and "use " not in code.split("请在此加载你的数据")[1].split("\n")[1]
    assert "version 18" in code and "reghdfe version 6.12.3" in code and "ftools version 2.50.0" in code
    assert "replace _es_keep = 0 if !missing(_es_rel) & !inrange(_es_rel, -4, 3)" in code
    assert "_es_m2" not in code.replace("基期 -2", "")  # base period has no dummy
    assert ("reghdfe y _es_m4 _es_m3 _es_m1 _es_p0 _es_p1 _es_p2 _es_p3 x z if _es_keep, absorb(id year) "
            "vce(cluster state)") in code
    assert "test _es_m4 _es_m3 _es_m1" in code and "scalar es_pretrend_p = r(p)" in code
    assert "capture drop _es_*" in code and "capture drop _es*\n" not in code


def test_bin_endpoints_and_file_source():
    meta = {**META, "filename": "C:/data/panel.dta", "changed": False}
    src = dofile.data_source(meta, None)
    assert src == {"kind": "file", "path": "C:/data/panel.dta"}
    code = dofile.build(kind="estimate", roles=ROLES, specs=[spec()], results=[None], meta=meta, source=src)
    assert 'use "C:/data/panel.dta", clear' in code
    assert "generate byte _es_m5 = !missing(_es_rel) & _es_rel <= -5" in code
    assert "generate byte _es_p5 = !missing(_es_rel) & _es_rel >= 5" in code
    # data changed after the estimate: never point at a file
    assert dofile.data_source(meta, None, epoch_ok=False)["kind"] == "placeholder"


def test_fixed_sample_algorithm():
    specs = [spec(label="baseline"), spec(label="current", controls=["x"], endpoints="trim")]
    code = dofile.build(kind="fixed", roles={**ROLES, "treat": "d"}, specs=specs, results=[None, None], meta=None,
                        source={"kind": "snapshot", "path": "C:\\p\\a_data.dta"})
    assert 'use "C:/p/a_data.dta", clear' in code
    assert "generate byte _es_common = _es_d1 & _es_d2" in code
    assert f"forvalues es_it = 1/{es.FIXED_SAMPLE_MAX_ITER}" in code and "continue, break" in code
    assert code.index("estimates store es_baseline") < code.index("estimates store es_current")
    assert "assert d == (!missing(g) & year >= g)" in code
    for pat in ("_es_*", "_es1_*", "_es2_*"):
        assert f"capture drop {pat}\n" in code


def test_pretrend_uses_panel_leads_and_unavailable():
    s = spec()
    res = {"pretrend_test": {"rel_times": [-4, -3]}}
    code = dofile.build(kind="estimate", roles=ROLES, specs=[s], results=[res], meta=None,
                        source={"kind": "placeholder", "why": "x"})
    assert "test _es_m4 _es_m3\n" in code
    res = {"pretrend_test": None, "pretrend_unavailable_reason": {"zh": "模型识别不足"}, "withheld": True}
    code = dofile.build(kind="estimate", roles=ROLES, specs=[s], results=[res], meta=None,
                        source={"kind": "placeholder", "why": "x"})
    assert "前期联合检验不可用：模型识别不足" in code and "识别不足" in code.split("version")[0] + code


def test_needed_vars():
    assert dofile.needed_vars({**ROLES, "treat": "d"}, [spec(controls=["x"], cluster=["state"])]) == \
        ["y", "id", "year", "g", "d", "x", "state"]


# ---------------------------------------------------------------- publication figure (Stata code) ----
from stata_apps import figure  # noqa: E402


def _fit(omit=(), withheld=False, lead=-3, lag=2, base=-1, endpoints="bin"):
    coefs = []
    for k in range(lead, lag + 1):
        if k == base:
            continue
        om = k in omit
        coefs.append({"rel_time": k, "coef": None if om else 0.1 * k, "se": None if om else 0.05, "omitted": om,
                      "binned": endpoints == "bin" and k in (lead, lag)})
    return {"spec": {"lead_min": lead, "lag_max": lag, "base": base, "endpoints": endpoints}, "coefficients": coefs,
            "inference": {"df_r": 120}, "withheld": withheld, "plot_allowed": not withheld}


def test_figure_omitted_never_zero_and_rules():
    code = figure.standalone([("current", _fit(omit=(1,)))], level=95, rng=None, size="single",
                             frame="__sa_fig_00000000", gname="__sa_fig_00000000", export="C:/x/fig.pdf")
    post = {int(ln.split(") (")[1]): ln for ln in code.splitlines() if ln.startswith("frame post")}
    assert "(.) (.)" in post[1] and post[1].endswith("(0) (1)")  # omitted: b, se missing; om = 1
    assert post[-1].split(") (")[3] == "0.0" and post[-1].endswith("(1) (0)")  # base: 0, hollow
    assert "(0.0)" not in post[1]
    assert '-3 "≤-3"' in code and '2 "≥2"' in code            # binned endpoints
    assert "xline(-0.5" in code and "yline(0" in code            # treatment onset, zero line
    assert "title(" not in code.replace("xtitle(", "").replace("ytitle(", "")  # no figure title
    assert "mfcolor(white)" in code and "rcap hi lo" in code     # hollow base marker, capped error bars
    assert "Not estimable, not plotted" in code and "normalized to 0" in code
    assert "xsize(3.5) ysize(2.5)" in code and 'graph export "C:/x/fig.pdf", as(pdf)' in code
    assert "invttail(df, 0.025)" in code                         # t-based, not 1.96


def test_figure_overlay_grayscale_and_sizes():
    code = figure.standalone([("current", _fit()), ("baseline", _fit(endpoints="trim"))], level=90, rng=(-2, 2),
                             size="double", frame="__sa_fig_00000000", gname="__sa_fig_00000000")
    assert "lpattern(solid)" in code and "lpattern(dash)" in code   # line pattern, not only colour
    assert "msymbol(O)" in code and "msymbol(T)" in code            # marker shape
    assert "xsize(7.0) ysize(3.6)" in code and "size(9pt)" in code
    assert '"Current specification"' in code and '"Baseline"' in code and "Coefficient and 90% CI" in code
    assert '-2 "-2"' in code and "≤" not in code                    # range cut: -3 endpoint not shown


def test_figure_refuses_underidentified():
    with pytest.raises(figure.FigureError):
        figure.standalone([("current", _fit(withheld=True))], level=95, rng=None, size="single",
                          frame="__sa_fig_00000000", gname="__sa_fig_00000000")


def test_dofile_has_figure_section_unless_underidentified():
    s = spec()
    code = dofile.build(kind="estimate", roles=ROLES, specs=[s], results=[None], meta=META,
                        source=dofile.data_source(META, None))
    assert "---- 6. 事件研究图" in code and "_es_figpost" in code and "name(es_figure, replace)" in code
    assert 'graph export "event_study.pdf", as(pdf) name(es_figure)' in code
    assert "invttail(df, (100 - `es_level')/200)" in code
    under = dofile.build(kind="estimate", roles=ROLES, specs=[s], results=[{"withheld": True}], meta=META,
                         source=dofile.data_source(META, None))
    assert "不画图：面板判定识别不足" in under and "twoway" not in under

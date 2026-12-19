"""Publication figure of an Event Study Lab result: the Stata code that draws it (main process, no Stata).

One drawing routine, two data sources:

* ``dofile_block`` -- appended to the exported do-file: coefficients come from the stored estimates
  (``es_current``, ``es_baseline``) through ``e(b)``/``e(V)``;
* ``standalone`` -- the panel's "用 Stata 生成 PDF": the coefficients of the finished panel result are typed in
  (``frame post``), so it runs without the data and without touching the user's estimates.

Figure rules (same as the panel's SVG/PNG export, see ``frontend/src/figure.ts``): white background, no title,
axis titles, base period drawn as a hollow marker and named in the note as normalised to 0, omitted / not
estimable periods left out (never drawn as 0) and listed in the note, binned endpoints labelled <=-k / >=k,
dashed vertical line at treatment onset, zero line, capped error bars, a second (baseline) series told apart
by line pattern and marker shape (readable in grayscale), point sizes for single (3.5 in) and double (7 in)
column width. Needs Stata 16+ (frames); absolute text sizes (``8pt``) need Stata 18.

Split: the generic publication style (sizes, grayscale series styles, CI layers, axis / legend /
note options, export) is :mod:`stata_apps.pubfig`; this module keeps only what is specific to event studies
(event-time ticks and endpoints, base period, treatment onset, not-estimable periods, the data posting).
"""

from __future__ import annotations

from typing import Any

from . import pubfig
from .pubfig import SIZES, STYLES  # noqa: F401  (re-exported: the generic style lives in pubfig)

LABELS_EN = {"current": "Current specification", "baseline": "Baseline"}


class FigureError(ValueError):
    pass


_num = pubfig.num
_offset = pubfig.offset


def _tick(k: int, lo: int, hi: int, binned_lo: bool, binned_hi: bool) -> str:
    if k == lo and binned_lo:
        return f'{k} "≤{k}"'
    if k == hi and binned_hi:
        return f'{k} "≥{k}"'
    return f'{k} "{k}"'


def series_of(fits: list[tuple[str, dict]]) -> list[dict]:
    """[(label, FitResult)] -> plotting series (per period: b, se, base, omitted) + df. Refuses withheld /
    exploratory (under-identified) results: they must never become a normal-looking figure."""
    out = []
    for label, fit in fits:
        if fit.get("withheld") or fit.get("exploratory") or not fit.get("plot_allowed", True):
            raise FigureError("under-identified result: no event-study figure (by design)")
        inf = fit.get("inference") or {}
        df = inf.get("df_r", fit.get("df_r"))
        if df is None:
            raise FigureError("no residual degrees of freedom: the t-based interval cannot be computed")
        s = fit["spec"]
        coefs = {int(c["rel_time"]): c for c in fit["coefficients"]}
        pts = []
        for k in range(int(s["lead_min"]), int(s["lag_max"]) + 1):
            if k == int(s["base"]):
                pts.append({"k": k, "b": 0.0, "se": None, "base": True, "om": False})
                continue
            c = coefs.get(k)
            om = c is None or c.get("omitted") or c.get("coef") is None or not c.get("se")
            pts.append({"k": k, "b": None if om else c["coef"], "se": None if om else c["se"], "base": False,
                        "om": bool(om), "binned": bool(c and c.get("binned"))})
        out.append({"label": label, "df": float(df), "spec": s, "points": pts})
    return out


def _draw(n_series: int, labels: list[str], *, frame: str, gname: str, level: float, rng: tuple[int, int],
          window: tuple[int, int], base: int, binned: tuple[bool, bool], size: str) -> list[str]:
    """Event-study specifics (event-time ticks with <=/>= endpoints, treatment-onset line, base-period and
    not-estimable notes) on top of the generic publication style (pubfig)."""
    lo, hi = rng
    L = [f"frame {frame} {{",
         *pubfig.ci_lines(level),
         "    sort s x",
         *pubfig.ydec_lines("es_dec"),
         "    * 被省略 / 不可估计的期：b 是缺失值，不画（不是 0），写进注释",
         f'    quietly levelsof k if om & s == 1 & inrange(k, {lo}, {hi}), local(es_om) separate(", ")',
         "    local es_note `\"`\"Hollow marker" + ("s" if n_series > 1 else "")
         + f": base period (t = {base}), normalized to 0.\"'\"'",
         "    if `\"`es_om'\"' != \"\" local es_note `\"`es_note' `\"Not estimable, not plotted: t = `es_om'.\"'\"'",
         "    twoway ///"]
    for j in range(n_series):
        L += pubfig.estimate_layers(j, f"s == {j + 1} & inrange(k, {lo}, {hi})", size)
    ticks = " ".join(_tick(k, window[0], window[1], binned[0], binned[1]) for k in range(lo, hi + 1))
    opts = pubfig.axis_options(size, xlabels=ticks, xrange=(lo - 0.6, hi + 0.6),
                               xtitle="Periods relative to treatment", ytitle=f"Coefficient and {level:g}% CI")
    if lo <= -1 and hi >= 0:
        opts.append(pubfig.xline_option(size, -0.5))
    opts.append(pubfig.legend_option(size, labels[:n_series]))
    opts += pubfig.finish_options(size, note_local="es_note", gname=gname)
    L += pubfig.options_block(opts)
    L.append("}")
    return L


def _frame_create(frame: str) -> list[str]:
    return [f"capture frame drop {frame}",
            f"frame create {frame} byte(s) int(k) double(x b se df) byte(base om)"]


def standalone(fits: list[tuple[str, dict]], *, level: float, rng: tuple[int, int] | None, size: str,
               frame: str, gname: str, export: str | None = None) -> str:
    """Self-contained code for a finished panel result (coefficients typed in). ``fits``: current first."""
    if size not in SIZES:
        raise FigureError(f"size must be one of {sorted(SIZES)}")
    if not 50 <= level < 100:
        raise FigureError("level must be in [50, 100)")
    ser = series_of(fits)
    s0 = ser[0]["spec"]
    window = (int(s0["lead_min"]), int(s0["lag_max"]))
    lo, hi = rng or window
    lo, hi = max(int(lo), window[0]), min(int(hi), window[1])
    if lo > hi:
        raise FigureError("empty plot range")
    L = ["* Event study figure (stata-apps): coefficients of the panel result, typed in", *_frame_create(frame)]
    for j, srs in enumerate(ser):
        off = _offset(j, len(ser))
        for p in srs["points"]:
            L.append(f"frame post {frame} ({j + 1}) ({p['k']}) ({p['k'] + off!r}) ({_num(p['b'])}) ({_num(p['se'])}) "
                     f"({srs['df']!r}) ({int(p['base'])}) ({int(p['om'])})")
    binned = (s0.get("endpoints") == "bin", s0.get("endpoints") == "bin")
    labels = [LABELS_EN.get(lab, lab) for lab, _ in fits]
    L += _draw(len(ser), labels, frame=frame, gname=gname, level=level, rng=(lo, hi), window=window,
               base=int(s0["base"]), binned=binned, size=size)
    if export:
        L.append(pubfig.export_command(export, gname))
    return "\n".join(L) + "\n"


def dofile_block(specs: list[dict], stores: list[str], prefixes: list[str], *, dname, level: float = 95,
                 size: str = "single") -> list[str]:
    """Do-file section 6: the same figure from the stored estimates (current first in ``specs``/``stores``)."""
    s0 = specs[0]
    window = (int(s0["lead_min"]), int(s0["lag_max"]))
    n = len(specs)
    frame, gname = "_es_fig", "es_figure"
    L = ["* ---- 6. 事件研究图（论文格式，与面板导出的 SVG/PNG 同一规范）-------------",
         "* 白底、无标题（标题交给论文的 figure caption）；基期为空心标记并注明归一化为 0；",
         "* 被省略 / 不可估计的期不画（不是 0），列在注释里；端点合并时标成 <=k / >=k；",
         "* 竖虚线 = 处理开始；误差线带帽；叠加基准时用线型和标记区分（灰度打印也能分辨）。",
         f"* 尺寸：单栏 3.5 英寸（双栏改成 xsize(7) ysize(3.6) 并把字号调大 1pt）。需要 Stata 18（pt 字号）。",
         f"local es_level = {level:g}",
         "capture program drop _es_figpost",
         "program define _es_figpost",
         "    * 把一个事件期的系数和标准误写进画图用的 frame；省略的期（标准误为 0 或不存在）记为缺失",
         "    args s k x v",
         "    tempname b se",
         "    capture scalar `b' = _b[`v']",
         "    if _rc scalar `b' = .",
         "    capture scalar `se' = _se[`v']",
         "    if _rc scalar `se' = .",
         "    if missing(`se') | `se' == 0 {",
         f"        frame post {frame} (`s') (`k') (`x') (.) (.) (e(df_r)) (0) (1)",
         "    }",
         "    else {",
         f"        frame post {frame} (`s') (`k') (`x') (`b') (`se') (e(df_r)) (0) (0)",
         "    }",
         "end",
         *_frame_create(frame)]
    for j, (s, store, pre) in enumerate(zip(specs, stores, prefixes)):
        off = _offset(j, n)
        L.append(f"quietly estimates restore {store}")
        for k in range(int(s["lead_min"]), int(s["lag_max"]) + 1):
            x = repr(k + off)
            if k == int(s["base"]):
                L.append(f"frame post {frame} ({j + 1}) ({k}) ({x}) (0) (.) (e(df_r)) (1) (0)")
            else:
                L.append(f"_es_figpost {j + 1} {k} {x} {dname(pre, k)}")
    labels = [LABELS_EN.get(s.get("label"), s.get("label") or f"Spec {j + 1}") for j, s in enumerate(specs)]
    binned = (s0.get("endpoints") == "bin", s0.get("endpoints") == "bin")
    draw = _draw(n, labels, frame=frame, gname=gname, level=level, rng=window, window=window,
                 base=int(s0["base"]), binned=binned, size=size)
    # the do-file keeps the confidence level in a local so the user can change it in one place
    a = (100 - level) / 200
    draw = [ln.replace(f"invttail(df, {a!r})", "invttail(df, (100 - `es_level')/200)")
              .replace(f"Coefficient and {level:g}% CI", "Coefficient and `es_level'% CI") for ln in draw]
    L += draw
    L += ["* 导出（改成你的路径）：",
          '* graph export "event_study.pdf", as(pdf) name(es_figure) replace',
          '* graph export "event_study.eps", as(eps) name(es_figure) replace',
          '* graph export "event_study.png", as(png) name(es_figure) width(1050) replace   // 3.5 英寸 x 300 dpi',
          f"estimates restore {stores[0]}"]
    return L

"""Chart Kit exports (main process): chart-data CSV, the Stata paper figure (PDF) and the paper-figure do-file.

* :func:`chart_csv` -- every number the chart draws, long format, full precision.
* :func:`figure_code` -- Stata ``twoway`` code that draws the black-and-white paper figure from the spec's
  numbers typed into a temporary frame (same look as the frontend twin ``frontend/src/pubfig/chart.ts``:
  column sizes, grayscale styles, gs13 bands, four bar fills). Used for the PDF (run in the worker, then
  ``graph export``) and as section 3 of the do-file.
* :func:`dofile` -- header + data loading (the Table Kit rules) + the recipe's own Stata lines replayed verbatim
  in a temporary frame + ``assert`` lines checking every number of the chart + the paper figure. A reviewer who
  runs it in a fresh Stata sees at once whether the chart's numbers are reproduced.

Publication Export only reads the ChartSpec (and, for the do-file, the recipe record kept with it).
"""

from __future__ import annotations

import csv
import io
import time

from .. import __version__
from .. import pubfig
from . import chart_export_b as xb
from . import dofile as kdofile

RULE = kdofile.RULE
TOL = "1e-8"
MAX_ASSERT_PTS = 150   # per layer (evenly spread when there are more points)
FILLS = ["gs8", "black", "white", "gs13"]   # bar fills of series 0..3 (frontend twin: pubfig/chart.ts BAR_FILLS)


def _q(s: str) -> str:
    """Text inside a Stata double-quoted string (no macro characters, no quotes)."""
    return str(s).replace('"', "'").replace("`", "'").replace("$", "S").replace("\n", " ")


def _t(x, lang: str) -> str:
    if x is None:
        return ""
    return x.get(lang) or x.get("en") or "" if isinstance(x, dict) else str(x)


def _r(x) -> str:
    return "." if x is None else repr(float(x))


# ---------------------------------------------------------------------------------- CSV ----
def chart_rows(spec: dict) -> list[dict]:
    rb = xb.chart_rows_b(spec)
    if rb is not None:
        return rb
    rows: list[dict] = []
    if spec["kind"] == "chart.point_interval":
        cats = {c["key"]: c["label"]["en"] for c in spec["categories"]}
        for s in spec["series"]:
            for p in s["pts"]:
                rows.append({"layer": s["key"], "type": "point_interval", "label": s["label"]["en"], "category": p["cat"],
                             "category_label": cats.get(p["cat"]), "x": None, "y": p["b"], "lo": p["lo"], "hi": p["hi"],
                             "n": p.get("n"), "se": p.get("se"), "p": p.get("p")})
        return rows
    for L in spec["layers"]:
        base = {"layer": L["id"], "type": L["type"], "label": L["label"]["en"]}
        if L["type"] == "rect":
            for b in L["bars"]:
                rows.append({**base, "x": b["mid"], "y": b["y"], "x0": b["x0"], "x1": b["x1"]})
        elif L["type"] == "bar":
            for b in L["bars"]:
                rows.append({**base, "category": b["cat"], "y": b["y"], "lo": b.get("lo"), "hi": b.get("hi"),
                             "n": b.get("n")})
        elif L["type"] == "band":
            for p in L["pts"]:
                rows.append({**base, "x": p[0], "lo": p[1], "hi": p[2]})
        elif L["type"] == "spike":
            for p in L["pts"]:
                rows.append({**base, "x": p[0], "y": p[1], "lo": L.get("base", 0)})
        else:
            for p in L["pts"]:
                rows.append({**base, "x": p[0], "y": p[1]})
    return rows


def chart_csv(spec: dict) -> str:
    cols = ["layer", "type", "label", "category", "category_label", "x", "y", "lo", "hi", "x0", "x1", "n", "se", "p"]
    extra = ["panel", "x_label", "q1", "median", "q3", "mean", "pct", "from", "to", "weight", "in", "out"]
    rows = chart_rows(spec)
    cols += [c for c in extra if any(r.get(c) is not None for r in rows)]
    buf = io.StringIO()
    buf.write("﻿")
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(cols)
    for r in rows:
        w.writerow(["" if r.get(c) is None else (repr(r[c]) if isinstance(r[c], float) else r[c]) for c in cols])
    return buf.getvalue()


# ------------------------------------------------------------------------- figure code ----
def _input_frame(frame: str, rows: list[tuple]) -> list[str]:
    """Typed numbers: layer, x, y, lo, hi (missing = .)."""
    L = [f"frame create {frame}", f"frame {frame} {{", "    quietly {",
         "        input int layer double(x y lo hi)"]
    L += [f"        {a} {_r(b)} {_r(c)} {_r(d)} {_r(e)}" for a, b, c, d, e in rows]
    L += ["        end", "    }"]
    return L


def _raw_under_fit(spec: dict, L: dict) -> bool:
    """A line chart's raw observations drawn under a fitted curve (twin: rawUnderFit in pubfig/chart.ts)."""
    return (L["type"] == "line" and L.get("role") == "data" and bool(spec.get("fit")) and spec.get("recipe") == "line"
            and ((spec.get("args") or {}).get("stat") or "none") == "none")


def legend_corner(spec: dict, view: dict, lang: str) -> str:
    """plot corner ("tl", "tr", "bl", "br") where the legend covers the fewest drawn data points (top-left on a
    tie). Twin of legendCorner in frontend/src/pubfig/chart.ts; the paper SVG and the Stata PDF use the same corner."""
    if spec["x"]["type"] == "category":
        return "tl"
    fit = bool(spec.get("fit"))
    pts: list[tuple[float, float]] = []
    labels: list[str] = []
    for L in spec["layers"]:
        if L["type"] == "band" and L.get("role") in ("fit_ci", "ci") and not view.get("show_ci", True):
            continue
        if (L["type"] == "scatter" or (L["type"] == "line" and L.get("role") == "data")) and fit and not view.get("show_data", True):
            continue
        lab = _t(L.get("label"), lang)
        if L["type"] == "band":
            if lab:
                labels.append(lab)
            for p in L["pts"]:
                if p[1] is not None:
                    pts.append((p[0], p[1]))
                if p[2] is not None:
                    pts.append((p[0], p[2]))
        elif L["type"] in ("line", "scatter", "spike"):
            if lab:
                labels.append(lab)
            pts += [(p[0], p[1]) for p in L["pts"] if p[1] is not None]
    if len(labels) < 2 or not pts:
        return "tl"
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
    y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
    w = min(0.55, 0.1 + 0.03 * max(len(lb) for lb in labels))
    h = min(0.6, 0.09 * len(labels))
    nx = [((x - x0) / (x1 - x0) if x1 > x0 else 0.5, (y - y0) / (y1 - y0) if y1 > y0 else 0.5) for x, y in pts]

    def inside(c: str) -> int:
        return sum(1 for x, y in nx if (x <= w if c[1] == "l" else x >= 1 - w) and (y >= 1 - h if c[0] == "t" else y <= h))

    best, n = "tl", inside("tl")
    for c in ("tr", "bl", "br"):
        k = inside(c)
        if k < n:
            best, n = c, k
    return "below" if n > max(2, 0.02 * len(pts)) else best


LEGEND_POS = {"tl": 11, "tr": 1, "bl": 7, "br": 5}


def figure_code(spec: dict, *, size: str = "single", lang: str = "en", frame: str = "__ck_fig",
                gname: str = "ck_figure", export: str | None = None, view: dict | None = None) -> str:
    """Stata code drawing the paper figure of ``spec`` from its numbers (needs Stata 16+, sizes in pt: 18)."""
    if spec["kind"] not in ("chart.xy", "chart.point_interval"):
        return xb.figure_code_b(spec, size=size, lang=lang, frame=frame, gname=gname, export=export, view=view)
    view = view or {}
    z = pubfig.SIZES[size]
    lw, ms = f"{z['lw']}pt", f"{z['msize'] * 0.8:.2f}pt"
    rows: list[tuple] = []
    plots: list[tuple[str, str | None]] = []   # (twoway layer, legend label)
    opts: list[str] = []
    xlab_opt = None
    if spec["kind"] == "chart.point_interval":
        cats = spec["categories"]
        k, ns = len(cats), len(spec["series"])
        horiz = (spec.get("orientation") or "h") == "h"
        for j, s in enumerate(spec["series"]):
            off = pubfig.offset(j, ns) * (0.6 if ns > 2 else 1)
            for i, p in enumerate(s["pts"]):
                if p["b"] is None:
                    continue
                rows.append((j, i + 1 + off, p["b"], p["lo"], p["hi"]))
            st = pubfig.STYLES[j]
            if horiz:
                plots.append((f"(rcap hi lo x if layer == {j}, horizontal lcolor({st['color']}) lwidth({lw}) "
                              f"msize({ms}))", None))
                plots.append((f"(scatter x y if layer == {j}, msymbol({st['sym']}) mcolor({st['color']}) msize({ms}))",
                              _t(s["label"], lang)))
            else:
                plots.append((f"(rcap hi lo x if layer == {j}, lcolor({st['color']}) lwidth({lw}) msize({ms}))", None))
                plots.append((f"(scatter y x if layer == {j}, msymbol({st['sym']}) mcolor({st['color']}) msize({ms}))",
                              _t(s["label"], lang)))
        labs = " ".join(f'{i + 1} "{_q(_t(c["label"], lang))}"' for i, c in enumerate(cats))
        vt = _q(_t(spec.get("value_title"), lang))
        if horiz:
            opts += [f"ylabel({labs}, angle(horizontal) labsize({z['tick']}pt) noticks nogrid) yscale(reverse "
                     f"range(0.5 {k + 0.5}))", f"xlabel(#5, labsize({z['tick']}pt) nogrid)",
                     f'xtitle("{vt}", size({z["title"]}pt))', 'ytitle("")']
            if spec.get("ref") is not None:
                opts.append(f"xline({spec['ref']}, lcolor(gs10) lwidth({z['lw'] * 0.8:.2f}pt))")
        else:
            opts += [f"xlabel({labs}, labsize({z['tick']}pt) noticks nogrid) xscale(range(0.5 {k + 0.5}))",
                     f"ylabel(#5, labsize({z['tick']}pt) angle(horizontal) nogrid)",
                     f'ytitle("{vt}", size({z["title"]}pt))', 'xtitle("")']
            if spec.get("ref") is not None:
                opts.append(f"yline({spec['ref']}, lcolor(gs10) lwidth({z['lw'] * 0.8:.2f}pt))")
    else:
        cats = (spec["x"].get("categories") or []) if spec["x"]["type"] == "category" else []
        catpos = {c["key"]: i + 1 for i, c in enumerate(cats)}
        bars = [L for L in spec["layers"] if L["type"] == "bar"]
        nb = len(bars)
        bw = 0.8 / max(nb, 1)
        order = sorted(range(len(spec["layers"])), key=lambda i: {"band": 0, "rect": 1, "bar": 1}.get(
            spec["layers"][i]["type"], 2))
        band_i = 0
        for li in order:
            L = spec["layers"][li]
            st = pubfig.STYLES[min(L.get("style", 0), 3)]
            lab = _t(L["label"], lang)
            if L["type"] == "band" and not view.get("show_ci", True) and L.get("role") in ("fit_ci", "ci"):
                continue
            got = xb.xy_layer_code(L, li, st, lw, z, lab, view, band_i)
            if got is not None:
                rows += got[0]
                plots += got[1]
                band_i += L["type"] == "band"
                continue
            if L["type"] == "band":
                rows += [(li, p[0], None, p[1], p[2]) for p in L["pts"]]
                plots.append((f"(rarea lo hi x if layer == {li}, color(gs13) lwidth(none))", lab))
            elif L["type"] == "rect":
                w = (L["bars"][0]["x1"] - L["bars"][0]["x0"]) if L["bars"] else 1
                rows += [(li, b["mid"], b["y"], None, None) for b in L["bars"]]
                plots.append((f"(bar y x if layer == {li}, barwidth({_r(w)}) fcolor(white) lcolor(black) "
                              f"lwidth({lw}))", lab))
            elif L["type"] == "bar":
                j = bars.index(L)
                off = (j - (nb - 1) / 2) * bw
                rows += [(li, catpos[b["cat"]] + off, b["y"], b.get("lo"), b.get("hi")) for b in L["bars"]
                         if b["cat"] in catpos]
                fill = FILLS[min(L.get("style", 0), 3)]
                plots.append((f"(bar y x if layer == {li}, barwidth({_r(bw * 0.92)}) fcolor({fill}) lcolor(black) "
                              f"lwidth({lw}))", lab if nb > 1 else None))
                if any(b.get("lo") is not None for b in L["bars"]):
                    plots.append((f"(rcap hi lo x if layer == {li}, lcolor(black) lwidth({lw}) msize({ms}))", None))
            elif L["type"] == "scatter" or _raw_under_fit(spec, L):   # raw data under a fit are points
                rows += [(li, p[0], p[1], None, None) for p in L["pts"]]
                plots.append((f"(scatter y x if layer == {li}, msymbol({st['hollow']}) mcolor({st['color']}) "
                              f"msize({z['msize'] * 0.6:.2f}pt) mlwidth({z['lw'] * 0.7:.2f}pt))", lab))
            else:  # line
                rows += [(li, p[0], p[1], None, None) for p in L["pts"]]
                pat = st["pattern"] if L.get("role") != "normal" else "dash"
                plots.append((f"(line y x if layer == {li}, cmissing(n) lcolor({st['color']}) lwidth({lw}) "
                              f"lpattern({pat}))", lab))
        xt, yt = _q(_t(spec["x"].get("title"), lang)), _q(_t(spec["y"].get("title"), lang))
        if cats:
            xlab_opt = " ".join(f'{i + 1} "{_q(_t(c["label"], lang))}"' for i, c in enumerate(cats))
            opts.append(f"xlabel({xlab_opt}, labsize({z['tick']}pt) noticks nogrid) xscale(range(0.5 {len(cats) + 0.5}))")
        else:
            opts.append(f"xlabel(#6, labsize({z['tick']}pt) nogrid)")
        opts += [f"ylabel(#5, labsize({z['tick']}pt) angle(horizontal) nogrid)",
                 f'xtitle("{xt}", size({z["title"]}pt))', f'ytitle("{yt}", size({z["title"]}pt))']
        for r in (spec.get("ref") or {}).get("y") or []:
            opts.append(f"yline({_r(r['v'])}, lcolor(gs10) lwidth({z['lw'] * 0.8:.2f}pt))")
        for r in (spec.get("ref") or {}).get("x") or []:
            opts.append(f"xline({_r(r['v'])}, lcolor(gs6) lpattern(dash) lwidth({z['lw'] * 0.8:.2f}pt))")
    keyed = [(i + 1, lab) for i, (_, lab) in enumerate(plots) if lab]
    if len(keyed) > 1:
        order = " ".join(f'{i} "{_q(lab)}"' for i, lab in keyed)
        corner = legend_corner(spec, view, lang) if spec["kind"] == "chart.xy" else "tl"
        place = ("ring(1) position(6) cols(3)" if corner == "below" else
                 f"ring(0) position({LEGEND_POS[corner]}) cols(1)")
        opts.append(f"legend(order({order}) {place} size({z['tick']}pt) "
                    "region(lstyle(none) fcolor(none)) symxsize(12pt))")
    else:
        opts.append("legend(off)")
    note = _figure_note(spec, lang)
    opts += [f'note("{_q(note)}", size({z["note"]}pt) span)' if note else 'note("")',
             "graphregion(color(white) margin(small)) plotregion(color(white) lstyle(none))",
             f"xsize({z['w']}) ysize({z['h']}) scheme(s1mono) name({gname}, replace)"]
    L = ["* ---- 论文图（黑白；数字就是面板上的数）/ paper figure from the chart's numbers ----",
         f"capture frame drop {frame}"] + _input_frame(frame, rows)
    L += [f"    twoway ///"] + [f"        {p} ///" for p, _ in plots] + ["        , ///"]
    L += [f"        {o} ///" for o in opts]
    L[-1] = L[-1].removesuffix(" ///")
    if export:
        L.append(f'    graph export "{export}", as(pdf) name({gname}) replace')
    L += ["}", f"frame drop {frame}"]
    return "\n".join(L) + "\n"


def _figure_note(spec: dict, lang: str) -> str:
    fb = spec.get("fit")
    sm = spec.get("sampling")
    parts = []
    if sm:
        parts.append(f"显示 {sm['shown']:,} / {sm['total']:,} 个点（随机抽样）" if lang == "zh" else
                     f"Showing {sm['shown']:,} of {sm['total']:,} points (random sample)")
    if fb:
        n = f"{int(fb['n']):,}" if fb.get("n") is not None else "?"
        parts.append(f"{_t(fb['label'], lang)}，N = {n}" if lang == "zh" else f"{_t(fb['label'], lang)}, N = {n}")
    elif spec["provenance"]["sample"].get("n") is not None:
        parts.append(f"N = {int(spec['provenance']['sample']['n']):,}")
    return ("；" if lang == "zh" else "; ").join(parts)


# ----------------------------------------------------------------------------- do-file ----
def _pick(n: int) -> list[int]:
    if n <= MAX_ASSERT_PTS:
        return list(range(n))
    step = (n - 1) / (MAX_ASSERT_PTS - 1)
    return sorted({round(i * step) for i in range(MAX_ASSERT_PTS)})


def _a(expr: str, v) -> str:
    return f"assert missing({expr})" if v is None else f"assert reldif({expr}, {_r(v)}) < {TOL}"


def _group_asserts(spec: dict, raw: dict, gi: int) -> list[str]:
    """assert lines after replaying command group ``gi`` (0 = the chart data, 1 = the fitted curve)."""
    rec = raw["recipe"]
    if rec not in ("histogram", "density", "bar", "point_interval", "line", "scatter"):
        return xb.group_asserts_b(raw, gi, _a, _pick) or []
    L: list[str] = []
    if gi == 1:
        fit = raw["fit"]
        x = raw["args"]["x"]
        xv = x if fit["method"] in ("linear", "quadratic", "spline", "lowess") else "__at"
        fv = {"lpoly": "__s", "lowess": "__lw"}.get(fit["method"], "__f")
        for i in _pick(len(fit["points"])):
            ob, p = fit["obs"][i], fit["points"][i]
            L += [_a(f"{xv}[{ob}]", p[0]), _a(f"{fv}[{ob}]", p[1])]
            if p[2] is not None:
                L += [_a(f"__lo[{ob}]", p[2]), _a(f"__hi[{ob}]", p[3])]
        tp = fit.get("turning_point")
        if tp and "error" not in tp:
            L += [_a("el(r(table), 1, 1)", tp["b"]), _a("el(r(table), 2, 1)", tp["se"]),
                  _a("el(r(table), 5, 1)", tp["ll"]), _a("el(r(table), 6, 1)", tp["ul"])]
        return L
    if rec == "histogram":
        for i, b in enumerate(raw["bars"]):
            L += [_a(f"__m[{i + 1}]", b[0]), _a(f"__h[{i + 1}]", b[1])]
        if raw.get("normal"):
            for i in _pick(len(raw["normal"]["pts"])):
                L.append(_a(f"__ny[{i + 1}]", raw["normal"]["pts"][i][1]))
    elif rec == "density":
        for si, s in enumerate(raw["series"]):
            for i in _pick(len(s["pts"])):
                ob, p = s["obs"][i], s["pts"][i]
                L += [_a(f"__at{si}[{ob}]", p[0]), _a(f"__d{si}[{ob}]", p[1])]
                if len(p) > 2:
                    L.append(_a(f"__nd{si}[{ob}]", p[2]))
    elif rec in ("bar", "point_interval"):
        for si, s in enumerate(raw["series"]):
            for j, v in enumerate(s["vals"]):
                L += [_a(f"__v{si}[{j + 1}]", v["y"]), _a(f"__n{si}[{j + 1}]", v["n"])]
                if raw.get("ci"):
                    L += [_a(f"__lo{si}[{j + 1}]", v["lo"]), _a(f"__hi{si}[{j + 1}]", v["hi"])]
    elif rec == "line":
        x = raw["args"]["x"]
        for s in raw["series"]:
            for i in _pick(len(s["pts"])):
                ob, p = s["obs"][i], s["pts"][i]
                L += [_a(f"{x}[{ob}]", p[0]), _a(f"{s['var']}[{ob}]", p[1])]
    elif rec == "scatter":
        a = raw["args"]
        y, x = a["y"][0], a["x"]
        # (r and N of all observations are asserted right after the correlate line, before the sample is drawn)
        sm = raw.get("sampled")
        if sm:
            L += [f"assert _N == {sm['shown']}", f"quietly summarize {y}", _a("r(sum)", sm["sum_y"]),
                  f"quietly summarize {x}", _a("r(sum)", sm["sum_x"])]
        for i in _pick(len(raw["points"]))[:60]:
            p = raw["points"][i]
            L += [_a(f"{x}[{i + 1}]", p[0]), _a(f"{y}[{i + 1}]", p[1])]
    return L


def needed_vars(spec: dict) -> list[str] | None:
    from .chart_guard import needed_vars as nv

    if spec["kind"] == "chart.point_interval" and spec.get("source") == "estimates":
        return None
    if spec.get("recipe") == "path":
        return None
    return nv({**spec["args"], "kind": spec.get("recipe")})


def _replay(raw: dict) -> tuple[list[str], int]:
    """Replay each command group of a recipe in a temporary frame, then assert its numbers."""
    L: list[str] = []
    n_assert = 0
    for gi, c in enumerate(raw.get("commands") or []):
        L += [f"* 第 {gi + 1} 组" + ("（拟合曲线：用全部适用观测）" if gi == 1 and raw["recipe"] in ("line", "scatter") else ""),
              "capture frame drop __ck", c["put"].replace("{F}", "__ck"), "frame change __ck"]
        for li, ln in enumerate(c["lines"]):
            L.append(f"quietly {ln}")
            if raw["recipe"] == "scatter" and gi == 0 and li == 0:  # correlate on all observations
                L += [_a("r(rho)", raw["stats"]["rho"]), f"assert r(N) == {raw['total']}"]
                n_assert += 2
        if raw.get("sampled") and gi == 0:
            L.insert(len(L) - 2, "* （抽样用固定种子：在新会话里抽到的是同一批观测）")
        asserts = _group_asserts({}, raw, gi)
        n_assert += sum(1 for a in asserts if a.startswith("assert"))
        L += asserts
        L += ["frame change default", "frame drop __ck", ""]
    return L, n_assert


def _replay_path(raw: dict) -> tuple[list[str], int]:
    """A path diagram read a stored sem / gsem result: re-estimate it on the data, replay, assert every edge (and the
    indirect effects of estat teffects)."""
    md = raw["model"]
    L = ["* 重新估计模型（面板只读取已保存的结果；这里在新会话里重新估计一次以便核对）", f"quietly {md['cmdline']}",
         f"quietly {md['replay']}"]
    asserts = xb.path_asserts(raw, _a)
    L += asserts
    n = len(asserts)
    if raw.get("effect_lines"):
        L += [f"quietly {raw['effect_lines'][0]}", "capture frame drop __ck", "frame create __ck", "frame change __ck"]
        L += [f"quietly {ln}" for ln in raw["effect_lines"][1:]]
        for e in raw.get("effects") or []:
            i = e["obs"]
            ea = [_a(f"__b[{i}]", e["b"]), _a(f"__se[{i}]", e["se"]), _a(f"__lo[{i}]", e["ll"]), _a(f"__hi[{i}]", e["ul"])]
            L += ea
            n += len(ea)
        L += ["frame change default", "frame drop __ck"]
    return L + [""], n


def dofile(spec: dict, *, raw: dict | None, rs: dict | None, meta: dict | None, source: dict, origin: dict,
           no_snapshot: bool = False, size: str = "single", lang: str = "en", view: dict | None = None) -> str:
    pv = spec["provenance"]
    title = f"{spec['title']['zh']} / {spec['title']['en']}"
    L = [RULE, f"* stata-apps Chart Kit 导出的论文图 do-file（stata-apps {__version__}）：{title}",
         f"* 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
         f"* 来源：会话 {origin.get('session_id')}，数据版本（epoch）{origin.get('epoch')}，图 {spec['id']}",
         f"* 产生这些数字的 Stata 命令：{pv['source']}；导出时的 Stata：{pv.get('stata_version') or '?'}",
         "* 结构：1 加载数据 → 2 在临时 frame 里重跑取数命令，并用 assert 核对图上的数 → 3 画黑白论文图",
         f"* 核对范围：每个图层不超过 {MAX_ASSERT_PTS} 个点时逐点核对；超过时均匀抽取 {MAX_ASSERT_PTS} 个点核对，其余点不核对。"]
    if no_snapshot:
        L.append("* 注意：导出时选择了不保存数据快照。不保存快照时，这个 .do 只有在原始数据不变时才能复现。")
    L += [RULE, ""]
    ver = str((meta or {}).get("stata_version") or pv.get("stata_version") or "").split(".")[0]
    if ver.isdigit():
        L.append(f"version {ver}")
    L += ["set more off", ""]
    L += kdofile._data(source, meta)
    n_assert = 0
    if spec["kind"] == "chart.point_interval" and spec.get("source") == "estimates":
        L.append("* " + spec.get("sample_check", {}).get("audit", {}).get("zh", "无法核对估计时的数据版本。"))
        part, _, _ = kdofile._regression({"models": spec["models"]}, rs)
        cut = next((i for i, x in enumerate(part) if x.startswith("* ---- 3.")), len(part))
        L += [x.replace("* ---- 2. 估计各列的模型", "* ---- 2. 估计各个模型") for x in part[:cut]]
    else:
        L.append("* ---- 2. 重跑取数命令（与面板完全相同的代码），核对图上的数字 --------------------")
        L += ["* 新变量默认存成 double（面板取数时也是这样），保证和面板的数字完全一致", "local __ck_type `c(type)'",
              "set type double"]
        if spec.get("recipe") == "path":
            part, n_assert = _replay_path(raw or {})
            L += part
        elif spec.get("recipe") == "facet":
            for i, p in enumerate((raw or {}).get("panels") or [], 1):
                L.append(f"* ======== 小图 {i}：{p['label']} ========")
                part, n = _replay(p["raw"])
                L += part
                n_assert += n
        else:
            part, n_assert = _replay(raw or {})
            L += part
        L.append("set type `__ck_type'")
        L.append(f'display as text "图上的数字：已核对 {n_assert} 处，均与面板一致（每个图层最多 {MAX_ASSERT_PTS} 个点）"')
        L.append("")
    L.append(figure_code(spec, size=size, lang=lang, view=view))
    L += ['* graph export "figure.pdf", as(pdf) name(ck_figure) replace', ""]
    return "\n".join(L) + "\n"

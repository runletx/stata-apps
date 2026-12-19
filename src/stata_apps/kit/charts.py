"""Raw Chart Kit recipe results -> ChartSpec (+ ResultSet for fits / coefficients). Main process, no Stata.

ChartSpec: two kinds are drawn in the A batch and one is reserved --

* ``chart.xy``: one coordinate system with layers (Stata ``twoway`` style): ``line``, ``band`` (x, lo, hi),
  ``rect`` (histogram bins, numeric x0..x1), ``bar`` (category bars, optional interval) and ``scatter``;
  plus reference lines, the scatter ``sampling`` record and the ``fit`` record (method, N, turning point).
* ``chart.point_interval``: estimates with intervals per category (variables / groups), up to four series
  (models); horizontal or vertical is a view option.
* ``chart.node_edge`` (reserved for the B batch, type only): nodes, edges carrying an estimate + interval, layout.

Every number was computed by Stata in :mod:`.chart_ops`; this module only arranges them, labels them and writes
the bilingual notes / warnings and the provenance (shared with Table Kit, :func:`.specs.provenance`).
"""

from __future__ import annotations

from . import specs
from .specs import T, W, new_id

SCALE_LABEL = {"density": T("Density", "密度"), "fraction": T("Fraction", "比例"),
               "frequency": T("Frequency", "频数"), "percent": T("Percent", "百分比")}
STAT_LABEL = {"mean": T("Mean", "均值"), "sum": T("Sum", "合计"), "count": T("Count", "计数"),
              "median": T("Median", "中位数"), "none": T("Value", "数值")}
FIT_LABEL = {"linear": T("Linear fit (OLS)", "线性拟合（OLS）"),
             "quadratic": T("Quadratic fit (OLS)", "二次项拟合（OLS）"),
             "spline": T("Restricted cubic spline (OLS)", "限制性立方样条（OLS）"),
             "lpoly": T("Local polynomial (lpoly)", "局部多项式（lpoly）"),
             "lowess": T("Lowess", "Lowess 局部加权")}
TESTED_FIT_NOTE = {
    "linear": ("regress y x; fitted values and the band from predict, xb / stdp with t(e(df_r))",
               "regress y x；拟合值和区间带来自 predict, xb / stdp，按 t(e(df_r)) 计算"),
    "quadratic": ("regress y c.x##c.x; fitted values and the band from predict, xb / stdp with t(e(df_r)); turning "
                  "point −b1/(2·b2) and its interval by nlcom (delta method, normal)",
                  "regress y c.x##c.x；拟合值和区间带来自 predict, xb / stdp，按 t(e(df_r)) 计算；转折点 −b1/(2·b2) "
                  "及其区间由 nlcom 计算（delta 方法，正态）"),
    "spline": ("mkspline (cubic, knots at Stata's default percentiles) + regress; band from predict, stdp with "
               "t(e(df_r))", "mkspline（立方，节点取 Stata 默认的百分位）+ regress；区间带来自 predict, stdp，按 t(e(df_r))"),
    "lpoly": ("lpoly, ci: Stata's local polynomial smoother; band = fit ± z·se from lpoly's se()",
              "lpoly, ci：Stata 的局部多项式平滑；区间带 = 拟合值 ± z·se（lpoly 的 se()）"),
    "lowess": ("lowess (running-line smoother, Stata); no confidence band", "lowess（Stata 局部加权）；没有置信区间"),
}


def _g(x, digits: int = 4) -> str:
    if x is None:
        return "—"
    x = float(x)
    if x.is_integer() and abs(x) < 1e15:
        return f"{int(x):,}"
    return f"{x:.{digits}g}".replace("-", "−")


def _n(x) -> str:
    return "—" if x is None else f"{int(round(x)):,}"


def _n_range(ns) -> str:
    if not ns:
        return "—"
    lo, hi = min(ns), max(ns)
    return f"= {_n(lo)}" if lo == hi else f"{_n(lo)}–{_n(hi)}"


def _lab(info: dict, v: str) -> str:
    return (info.get(v) or {}).get("label") or v


def _common(raw: dict, *, kind: str, recipe: str, title: dict, subtitle: dict | None, session_id, epoch,
            rule: str, n, source: str, commands: list[str]) -> dict:
    o = raw["args"]
    return {"spec_version": specs.SPEC_VERSION, "kind": kind, "id": new_id("ck"), "recipe": recipe,
            "title": title, "subtitle": subtitle, "notes": [], "warnings": [],
            "provenance": specs.provenance(raw, session_id=session_id, epoch=epoch, rule=rule, n=n, n_range=None,
                                           source=source, commands=commands, if_=o.get("if_")),
            "args": {k: v for k, v in o.items() if k != "kind"}, "results_id": None}


def _cmds(raw: dict) -> list[str]:
    out = ["set type double"] if raw.get("commands") else []
    for c in raw.get("commands") or []:
        out.append(c["put"].replace("{F}", "__ck"))
        out += c["lines"]
    return out


def _if_note(spec: dict) -> None:
    c = spec["args"].get("if_")
    if c:
        spec["notes"].append(T(f"Sample: if {c}.", f"样本：if {c}。"))


# ------------------------------------------------------------------------------- fits ----
def fit_block(fit: dict, *, xlab: str, ylab: str, session_id, epoch, raw: dict) -> tuple[dict, list[dict], dict]:
    """The spec's fit record, its layers (band + line; Stata's numbers) and the fit ResultSet."""
    m = fit["method"]
    pts = fit["points"]
    layers = []
    if m != "lowess":
        layers.append({"type": "band", "id": "fit_ci", "role": "fit_ci", "style": 0,
                       "label": T(f"{_g(fit['level'], 3)}% CI", f"{_g(fit['level'], 3)}% 置信区间"),
                       "pts": [[p[0], p[2], p[3]] for p in pts if p[2] is not None and p[3] is not None]})
    layers.append({"type": "line", "id": "fit", "role": "fit", "style": 0, "label": FIT_LABEL[m],
                   "pts": [[p[0], p[1]] for p in pts]})
    rs = {"id": new_id("rs"), "kind": "fit", "method": m, "models": [], "coefs": [], "derived": [],
          "curves": [{"method": m, "points": pts, "level": fit.get("level")}], "level": fit.get("level"),
          "provenance": {"session_id": session_id, "epoch": epoch, "commands": fit["commands"]["lines"]}}
    md = fit.get("model")
    if md:
        rs["models"].append({"key": "fit", "cmd": md["cmd"], "cmdline": md["cmdline"], "N": md["N"], "r2": md["r2"],
                             "df_r": md["df_r"]})
        rt = md.get("rtable")
        idx = {c: j for j, c in enumerate(rt["cols"])} if rt else {}
        rows = {r: i for i, r in enumerate(rt["rows"])} if rt else {}
        for c in md["coefs"]:
            j = idx.get(c["term"])
            g = (lambda k: rt["values"][rows[k]][j] if (rt and j is not None and k in rows) else None)
            rs["coefs"].append({"model": "fit", "eq": "", "term": c["term"], "est": {
                "b": c["b"], "se": g("se"), "stat": g("t"), "p": g("pvalue"), "ll": g("ll"), "ul": g("ul"),
                "df": md["df_r"], "dist": "t", "source": "r(table)" if j is not None else "e(b)"}})
    tp = fit.get("turning_point")
    tp_out = None
    if tp and "error" not in tp:
        lo, hi = fit["x_range"]
        tp_out = {**{k: tp.get(k) for k in ("b", "se", "stat", "p", "ll", "ul", "crit", "dist", "expr")},
                  "in_range": tp["b"] is not None and lo <= tp["b"] <= hi, "x_range": [lo, hi]}
        rs["derived"].append({"model": "fit", "key": "turning_point", "label": T("Turning point", "转折点"),
                              "expr": tp["expr"], "source": "nlcom",
                              "est": {"b": tp["b"], "se": tp["se"], "stat": tp["stat"], "p": tp["p"], "ll": tp["ll"],
                                      "ul": tp["ul"], "df": None, "dist": "z", "source": "nlcom"}})
    block = {"method": m, "label": FIT_LABEL[m], "n": fit.get("n_obs"), "level": fit.get("level"),
             "params": fit.get("params") or {}, "r2": (md or {}).get("r2"), "turning_point": tp_out,
             "turning_point_error": (tp or {}).get("error"), "results_id": rs["id"], "x": xlab, "y": ylab,
             "note": T(TESTED_FIT_NOTE[m][0], TESTED_FIT_NOTE[m][1])}
    return block, layers, rs


def _fit_notes(spec: dict, fb: dict) -> None:
    p = fb["params"]
    extra_en, extra_zh = "", ""
    if fb["method"] == "spline":
        k = p.get("knots") or []
        extra_en = f"; {len(k)} knots at {', '.join(_g(v) for v in k)}"
        extra_zh = f"；{len(k)} 个节点：{', '.join(_g(v) for v in k)}"
    elif fb["method"] == "lpoly":
        extra_en = f"; {p.get('kernel')} kernel, degree {_g(p.get('degree'))}, bandwidth {_g(p.get('bwidth'))}"
        extra_zh = f"；{p.get('kernel')} 核，{_g(p.get('degree'))} 阶，带宽 {_g(p.get('bwidth'))}"
    elif fb["method"] == "lowess":
        extra_en = extra_zh = f"; bwidth {_g(p.get('bwidth'))}"
    spec["notes"].append(T(f"{fb['label']['en']}, N = {_n(fb['n'])} (all observations with both variables, not only "
                           f"the points shown){extra_en}. {fb['note']['en']}.",
                           f"{fb['label']['zh']}，N = {_n(fb['n'])}（两个变量都不缺失的全部观测，不只是图上显示的点）"
                           f"{extra_zh}。{fb['note']['zh']}。"))
    tp = fb.get("turning_point")
    if tp:
        spec["notes"].append(T(f"Turning point x = {_g(tp['b'])} ({_g(fb['level'], 3)}% CI {_g(tp['ll'])} to "
                               f"{_g(tp['ul'])}; delta method, Stata nlcom).",
                               f"转折点 x = {_g(tp['b'])}（{_g(fb['level'], 3)}% 置信区间 {_g(tp['ll'])} 至 "
                               f"{_g(tp['ul'])}；delta 方法，Stata nlcom）。"))
        if not tp["in_range"]:
            spec["warnings"].append(W("turning_point_outside",
                                      f"The turning point ({_g(tp['b'])}) lies outside the observed range of x "
                                      f"({_g(tp['x_range'][0])} to {_g(tp['x_range'][1])}); the curve does not turn "
                                      "within the data.",
                                      f"转折点（{_g(tp['b'])}）在 x 的观测范围（{_g(tp['x_range'][0])} 至 "
                                      f"{_g(tp['x_range'][1])}）之外：曲线在数据范围内没有转折。"))
    elif fb.get("turning_point_error"):
        spec["warnings"].append(W("turning_point_failed", f"Stata could not compute the turning point: "
                                  f"{fb['turning_point_error']}", f"Stata 无法计算转折点：{fb['turning_point_error']}"))


def _attach_fit(spec: dict, raw: dict, xlab: str, ylab: str, session_id, epoch) -> dict | None:
    if not raw.get("fit"):
        return None
    fb, layers, rs = fit_block(raw["fit"], xlab=xlab, ylab=ylab, session_id=session_id, epoch=epoch, raw=raw)
    spec["layers"] += layers
    spec["fit"] = fb
    spec["results_id"] = rs["id"]
    tp = fb.get("turning_point")
    if tp and tp["in_range"]:
        spec["ref"]["x"].append({"v": tp["b"], "role": "turning_point",
                                 "label": T(f"Turning point {_g(tp['b'])}", f"转折点 {_g(tp['b'])}")})
    _fit_notes(spec, fb)
    return rs


# --------------------------------------------------------------------------- builders ----
def histogram_spec(raw: dict, *, session_id, epoch) -> tuple[dict, None]:
    o, r, info = raw["args"], raw["r"], raw["var_info"]
    y = o["y"][0]
    lab = _lab(info, y)
    sp = _common(raw, kind="chart.xy", recipe="histogram", title=T(f"Histogram of {lab}", f"{lab} 的直方图"),
                 subtitle=None, session_id=session_id, epoch=epoch, rule="per-variable", n=r["N"],
                 source="twoway__histogram_gen", commands=_cmds(raw))
    sp.update(x={"type": "value", "title": T(lab)}, y={"title": SCALE_LABEL[o["scale"]]}, ref={"x": [], "y": []},
              sampling=None, fit=None,
              layers=[{"type": "rect", "id": "hist", "role": "data", "style": 0, "label": T(lab),
                       "bars": [{"mid": b[0], "y": b[1], "x0": b[2], "x1": b[3]} for b in raw["bars"]]}],
              facts={"N": r["N"], "bins": r["n_x"] or r["bin"], "width": r["width"], "start": r["start"],
                     "min": r["min"], "max": r["max"], "area": r["area"], "scale": r["type"]})
    if raw.get("normal"):
        nm = raw["normal"]
        sp["layers"].append({"type": "line", "id": "normal", "role": "normal", "style": 1,
                             "label": T("Normal density", "正态密度"), "pts": nm["pts"]})
        sp["notes"].append(T(f"Normal curve with mean {_g(nm['mean'])} and SD {_g(nm['sd'])} (Stata normalden).",
                             f"正态曲线：均值 {_g(nm['mean'])}，标准差 {_g(nm['sd'])}（Stata normalden）。"))
    nb = r["n_x"] or r["bin"]
    sp["notes"].insert(0, T(f"{_n(nb)} bins{' (discrete)' if o.get('discrete') else ''}, start {_g(r['start'])}, width "
                            f"{_g(r['width'])}; N = {_n(r['N'])}. Bins and heights from Stata twoway__histogram_gen "
                            "(what histogram uses).",
                            f"{_n(nb)} 个分箱{'（离散）' if o.get('discrete') else ''}，起点 {_g(r['start'])}，宽度 "
                            f"{_g(r['width'])}；N = {_n(r['N'])}。分箱和高度由 Stata twoway__histogram_gen 计算"
                            "（histogram 用的就是它）。"))
    _if_note(sp)
    return sp, None


def density_spec(raw: dict, *, session_id, epoch) -> tuple[dict, None]:
    o, info = raw["args"], raw["var_info"]
    ss = raw["series"]
    one = len(ss) == 1
    lab = _lab(info, o["y"][0])
    title = T(f"Kernel density of {lab}", f"{lab} 的核密度") if one or o.get("over") else \
        T("Kernel density", "核密度")
    sub = T(f"by {_lab(info, o['over'])}", f"按 {_lab(info, o['over'])} 分组") if o.get("over") else None
    ns = [s["params"]["N"] for s in ss]
    sp = _common(raw, kind="chart.xy", recipe="density", title=title, subtitle=sub, session_id=session_id,
                 epoch=epoch, rule="per-variable", n=ns[0] if one else None, source="kdensity", commands=_cmds(raw))
    layers = []
    for i, s in enumerate(ss):
        layers.append({"type": "line", "id": f"d{i}", "role": "data", "style": i, "label": T(s["label"]),
                       "pts": [[p[0], p[1]] for p in s["pts"]]})
        if o.get("normal"):
            layers.append({"type": "line", "id": f"n{i}", "role": "normal", "style": min(i + 1, 3) if one else i,
                           "label": T(f"Normal ({s['label']})" if not one else "Normal density",
                                      f"正态（{s['label']}）" if not one else "正态密度"),
                           "pts": [[p[0], p[2]] for p in s["pts"]], "thin": True})
    sp.update(x={"type": "value", "title": T(lab if (one or o.get("over")) else "Value", lab if (one or o.get("over"))
                                              else "数值")},
              y={"title": T("Density", "密度")}, ref={"x": [], "y": []}, sampling=None, fit=None, layers=layers,
              facts={"N": ns, "bwidth": [s["params"]["bwidth"] for s in ss], "kernel": ss[0]["params"]["kernel"]})
    sp["provenance"]["sample"]["n_range"] = [min(x for x in ns if x is not None), max(x for x in ns if x is not None)] \
        if any(x is not None for x in ns) else None
    for s in ss:
        p = s["params"]
        sp["notes"].append(T(f"{s['label']}: {p['kernel']} kernel, bandwidth {_g(p['bwidth'])}, {_n(p['n'])} points, "
                             f"N = {_n(p['N'])} (Stata kdensity).",
                             f"{s['label']}：{p['kernel']} 核，带宽 {_g(p['bwidth'])}，{_n(p['n'])} 个点，"
                             f"N = {_n(p['N'])}（Stata kdensity）。"))
    _if_note(sp)
    return sp, None


def _bar_like(raw: dict, *, kind: str, recipe: str, title: dict, ytitle: dict, session_id, epoch, source: str) -> dict:
    o, info = raw["args"], raw["var_info"]
    over = o.get("over")
    ss = raw["series"]
    if over:
        cats = [{"key": str(c["key"]), "label": T(c["label"])} for c in raw["categories"]]
        series = [{"key": s["var"], "label": T(s["label"]), "vals": s["vals"]} for s in ss]
    else:  # no grouping: one series, one category per variable
        cats = [{"key": s["var"], "label": T(s["label"])} for s in ss]
        series = [{"key": "value", "label": T(STAT_LABEL[raw["stat"]]["en"], STAT_LABEL[raw["stat"]]["zh"]),
                   "vals": [s["vals"][0] for s in ss]}]
    ns = [v["n"] for s in ss for v in s["vals"] if v["n"] is not None]
    sp = _common(raw, kind=kind, recipe=recipe, title=title,
                 subtitle=T(f"by {_lab(info, over)}", f"按 {_lab(info, over)} 分组") if over else None,
                 session_id=session_id, epoch=epoch, rule="per-variable", n=None, source=source, commands=_cmds(raw))
    sp["provenance"]["sample"]["n_range"] = [min(ns), max(ns)] if ns else None
    sp["_series"], sp["_cats"] = series, cats
    if over:
        sp["notes"].append(T(f"Groups by {_lab(info, over)}; observations with a missing {over} are left out.",
                             f"按 {_lab(info, over)} 分组；{over} 缺失的观测不计入。"))
    if raw.get("ci"):
        sp["notes"].append(T(f"Intervals: {_g(raw['level'], 3)}% CI of the mean, mean ± t(n − 1)·SE (as Stata ci means).",
                             f"区间：均值的 {_g(raw['level'], 3)}% 置信区间，均值 ± t(n − 1)·标准误（与 Stata ci means 相同）。"))
    sp["notes"].append(T(f"Each bar uses the non-missing observations of its variable in its group (N {_n_range(ns)}); statistics from Stata collapse.",
                         f"每个柱使用该变量在该组内的非缺失观测（N {_n_range(ns)}）；"
                         "统计量由 Stata collapse 计算。"))
    _if_note(sp)
    del ytitle
    return sp


def bar_spec(raw: dict, *, session_id, epoch) -> tuple[dict, None]:
    o, info = raw["args"], raw["var_info"]
    st = STAT_LABEL[raw["stat"]]
    one = len(o["y"]) == 1
    lab = _lab(info, o["y"][0])
    title = T(f"{st['en']} of {lab}", f"{lab} 的{st['zh']}") if one else T(f"{st['en']} by group", f"分组{st['zh']}")
    sp = _bar_like(raw, kind="chart.xy", recipe="bar", title=title, ytitle=st, session_id=session_id, epoch=epoch,
                   source="collapse")
    series, cats = sp.pop("_series"), sp.pop("_cats")
    sp.update(x={"type": "category", "title": T(_lab(info, o["over"])) if o.get("over") else T(""),
                 "categories": cats},
              y={"title": T(f"{st['en']} of {lab}", f"{lab} 的{st['zh']}") if one else st},
              ref={"x": [], "y": [{"v": 0, "role": "zero"}]}, sampling=None, fit=None,
              layers=[{"type": "bar", "id": f"b{i}", "role": "data", "style": i, "label": s["label"],
                       "bars": [{"cat": c["key"], **v} for c, v in zip(cats, s["vals"])]} for i, s in enumerate(series)],
              facts={"stat": raw["stat"], "ci": raw["ci"], "level": raw["level"]})
    return sp, None


def line_spec(raw: dict, *, session_id, epoch) -> tuple[dict, dict | None]:
    o, info = raw["args"], raw["var_info"]
    x = o["x"]
    ss = raw["series"]
    one = len(o["y"]) == 1
    ylab, xlab = _lab(info, o["y"][0]), _lab(info, x)
    st = o["stat"]
    head = f"{STAT_LABEL[st]['en']} of {ylab}" if st != "none" else ylab
    headz = f"{ylab} 的{STAT_LABEL[st]['zh']}" if st != "none" else ylab
    title = T(f"{head} by {xlab}", f"{headz}（按 {xlab}）") if one else T(f"Lines by {xlab}", f"按 {xlab} 的折线")
    ns = [s["n"] for s in ss]
    sp = _common(raw, kind="chart.xy", recipe="line", title=title,
                 subtitle=T(f"by {_lab(info, o['over'])}", f"按 {_lab(info, o['over'])} 分组") if o.get("over") else None,
                 session_id=session_id, epoch=epoch, rule="per-variable", n=ns[0] if len(ns) == 1 else None,
                 source="collapse" if st != "none" else "data", commands=_cmds(raw))
    known = [n for n in ns if n is not None]
    sp["provenance"]["sample"]["n_range"] = [min(known), max(known)] if known else None
    sp.update(x={"type": "value", "title": T(xlab), "format": info.get(x, {}).get("format")},
              y={"title": T(head, headz) if one else T("Value", "数值")}, ref={"x": [], "y": []}, sampling=None,
              fit=None,
              layers=[{"type": "line", "id": f"l{i}", "role": "data", "style": i, "label": T(s["label"]),
                       "pts": s["pts"], "markers": len(s["pts"]) <= 60} for i, s in enumerate(ss)],
              facts={"N": ns, "stat": st})
    if st != "none":
        sp["notes"].append(T(f"One point per value of {xlab}: the {STAT_LABEL[st]['en'].lower()} of the observations "
                             "with that value (Stata collapse).",
                             f"{xlab} 的每个取值一个点：该取值下观测的{STAT_LABEL[st]['zh']}（Stata collapse）。"))
    else:
        sp["notes"].append(T(f"Observations in the order of {xlab} (no aggregation); the line connects them as they are.",
                             f"按 {xlab} 排序的原始观测（不汇总），折线按原样连接。"))
    sp["notes"].append(T("Lines are straight segments between Stata's values; nothing is smoothed by the chart.",
                         "折线是 Stata 数值之间的直线段，图表本身不做任何平滑。"))
    rs = _attach_fit(sp, raw, xlab, ylab, session_id, epoch)
    _if_note(sp)
    return sp, rs


def scatter_spec(raw: dict, *, session_id, epoch) -> tuple[dict, dict | None]:
    o, info = raw["args"], raw["var_info"]
    y, x = o["y"][0], o["x"]
    ylab, xlab = _lab(info, y), _lab(info, x)
    total = raw["total"]
    sp = _common(raw, kind="chart.xy", recipe="scatter", title=T(f"{ylab} vs {xlab}", f"{ylab} 与 {xlab}"),
                 subtitle=T(f"by {_lab(info, o['over'])}", f"按 {_lab(info, o['over'])} 分组") if o.get("over") else None,
                 session_id=session_id, epoch=epoch, rule="listwise", n=total, source="data", commands=_cmds(raw))
    pts = raw["points"]
    if raw.get("groups"):
        layers = [{"type": "scatter", "id": f"s{i}", "role": "data", "style": i, "label": T(g["label"]),
                   "n": g["n"], "pts": [[p[0], p[1]] for p in pts if p[2] == g["level"]]}
                  for i, g in enumerate(raw["groups"])]
    else:
        layers = [{"type": "scatter", "id": "s0", "role": "data", "style": 0, "label": T(ylab), "n": total,
                   "pts": [[p[0], p[1]] for p in pts]}]
    smp = raw.get("sampled")
    sp.update(x={"type": "value", "title": T(xlab)}, y={"title": T(ylab)}, ref={"x": [], "y": []}, fit=None,
              layers=layers, sampling=smp, facts={"N": total, "rho": raw["stats"]["rho"]})
    if smp:
        sp["warnings"].append(W("sampled",
                                f"Showing {smp['shown']:,} of {smp['total']:,} points (random sample drawn by Stata, "
                                f"seed {smp['seed']}). N, the correlation and any fitted line use all "
                                f"{smp['total']:,} observations.",
                                f"显示 {smp['shown']:,} / {smp['total']:,} 个点（Stata 随机抽样，种子 {smp['seed']}）。"
                                f"N、相关系数和拟合线都用全部 {smp['total']:,} 个观测。"))
    sp["notes"].append(T(f"N = {_n(total)} observations with both variables non-missing; Pearson r = "
                         f"{_g(raw['stats']['rho'], 3)} (Stata correlate, all observations).",
                         f"N = {_n(total)}（两个变量都不缺失的观测）；Pearson r = {_g(raw['stats']['rho'], 3)}"
                         "（Stata correlate，全部观测）。"))
    rs = _attach_fit(sp, raw, xlab, ylab, session_id, epoch)
    _if_note(sp)
    return sp, rs


KEEP_WARN = ("version_changed", "version_unknown", "sample_differs", "same_n_different_sample", "sample_unknown", "data_changed", "vce_differs",
             "untested_command", "no_rtable", "inference_mismatch")
MAX_COEF_ROWS = 80


def _term_match(row: dict, pats: list[str]) -> bool:
    return any(p in (row["key"], row["term"]) for p in pats)


def point_interval_spec(raw: dict, *, session_id, epoch) -> tuple[dict, dict | None]:
    o = raw["args"]
    level = o["level"]
    if raw["source"] == "data":
        info = raw["var_info"]
        one = len(o["y"]) == 1
        lab = _lab(info, o["y"][0])
        title = T(f"Mean of {lab} with {_g(level, 3)}% CI", f"{lab} 的均值及 {_g(level, 3)}% 置信区间") if one else \
            T(f"Means with {_g(level, 3)}% CIs", f"均值及 {_g(level, 3)}% 置信区间")
        sp = _bar_like(raw, kind="chart.point_interval", recipe="point_interval", title=title, ytitle=STAT_LABEL["mean"],
                       session_id=session_id, epoch=epoch, source="collapse")
        series, cats = sp.pop("_series"), sp.pop("_cats")
        sp.update(source="data", level=level, categories=cats, value_title=T(f"Mean of {lab}", f"{lab} 的均值") if one
                  else T("Mean", "均值"), ref=None, orientation="v",
                  series=[{"key": s["key"], "label": s["label"], "style": i,
                           "pts": [{"cat": c["key"], "b": v["y"], "lo": v["lo"], "hi": v["hi"], "n": v["n"]}
                                   for c, v in zip(cats, s["vals"])]} for i, s in enumerate(series)])
        return sp, None
    mspec, rs = specs.models_spec(raw["reg"], session_id=session_id, epoch=epoch)
    models = mspec["models"]
    rows = []
    for r in mspec["rows"]:
        if r["role"] == "aux" or (r["role"] == "cons" and not o.get("cons")):
            continue
        ests = [r["est"].get(m["key"]) for m in models]
        if all(e is None or e.get("omitted") or e.get("se") in (None, 0) for e in ests):
            continue
        if o.get("keep") and not _term_match(r, o["keep"]):
            continue
        if o.get("drop") and _term_match(r, o["drop"]):
            continue
        rows.append(r)
    if not rows:
        raise ValueError("no coefficients left to plot (check keep / drop; omitted and base levels are left out)")
    if len(rows) > MAX_COEF_ROWS:
        raise ValueError(f"{len(rows)} coefficients to plot (limit {MAX_COEF_ROWS}); choose some with keep, e.g. "
                         "keep=['size', 'lev']")
    cats = [{"key": r["key"], "label": (T(f"{r['eq']}: {r['label']['en']}", f"{r['eq']}: {r['label']['zh']}")
                                        if r["eq"] else r["label"])} for r in rows]
    names = [m["estimates_name"] if m["estimates_name"] != "." else m["cmd"] for m in models]
    sp = _common(raw, kind="chart.point_interval", recipe="point_interval",
                 title=T(f"Coefficients with {_g(level, 3)}% CIs", f"回归系数及 {_g(level, 3)}% 置信区间"),
                 subtitle=mspec.get("subtitle"), session_id=session_id, epoch=epoch, rule="e(sample)",
                 n=mspec["provenance"]["sample"]["n"], source="estimates " + " ".join(names),
                 commands=[m["cmdline"] for m in models])
    sp["provenance"]["sample"]["n_range"] = mspec["provenance"]["sample"].get("n_range")
    series = []
    for i, m in enumerate(models):
        pts = []
        for r in rows:
            e = r["est"].get(m["key"])
            ok = e is not None and not e.get("omitted") and e.get("se")
            pts.append({"cat": r["key"], "b": e["b"] if ok else None, "lo": e["ll"] if ok else None,
                        "hi": e["ul"] if ok else None, "se": e["se"] if ok else None, "p": e["p"] if ok else None})
        series.append({"key": m["key"], "label": T(names[i]), "style": i, "pts": pts})
    sp.update(source="estimates", level=level, categories=cats, series=series, orientation="h",
              value_title=T("Coefficient", "系数"), ref=0, results_id=rs["id"],
              models=[{k: m[k] for k in ("key", "estimates_name", "cmd", "cmdline", "label", "xtset", "N", "se_desc",
                                         "inference", "tested")} for m in models],
              rerun_code=mspec.get("rerun_code"))
    sp["sample_check"] = mspec["sample_check"]
    sp["warnings"] = [w for w in mspec["warnings"] if w["code"] in KEEP_WARN]
    for i, m in enumerate(models):
        sp["notes"].append(T(f"{names[i]}: {m['cmd']}, N = {_n(m['N'])}, {m['se_desc']['en']}; intervals from "
                             f"{m['inference']}.",
                             f"{names[i]}：{m['cmd']}，N = {_n(m['N'])}，{m['se_desc']['zh']}；区间来自 {m['inference']}。"))
    sp["notes"].append(T("Read from stored estimates only (no model was fitted); omitted and base levels are left out.",
                         "只读取已保存的估计结果（没有重新估计）；被省略项和基准水平不画。"))
    return sp, rs


BUILDERS = {"histogram": histogram_spec, "density": density_spec, "bar": bar_spec, "line": line_spec,
            "scatter": scatter_spec, "point_interval": point_interval_spec}


def chart_spec(raw: dict, *, session_id, epoch) -> tuple[dict, dict | None]:
    return BUILDERS[raw["recipe"]](raw, session_id=session_id, epoch=epoch)


def text_summary(spec: dict) -> str:
    """Short plain-text answer for the model (and clients without the panel): what was drawn and from what."""
    pv = spec["provenance"]
    lines = [f"[stata-apps session {pv['session_id']} | data epoch {pv['epoch']}] {spec['title']['en']} "
             f"({spec['kind']} / {spec['recipe']}; chart id {spec['id']}; numbers from Stata {pv['source']})"]
    for w in spec.get("warnings") or []:
        severity = "INFO" if w["code"] == "version_unknown" else "WARNING"
        lines.append(f"{severity} [{w['code']}]: {w['en']}")
    for n in spec.get("notes") or []:
        lines.append(f"- {n['en']}")
    fb = spec.get("fit")
    if fb and fb.get("turning_point"):
        tp = fb["turning_point"]
        lines.append(f"Turning point: {_g(tp['b'], 6)} (SE {_g(tp['se'], 4)}, {_g(fb['level'], 3)}% CI {_g(tp['ll'], 6)} "
                     f"to {_g(tp['ul'], 6)}).")
    for e in spec.get("effects") or []:
        est = e.get("est") or {}
        lines.append(f"{e['label']['en']}: {_g(est.get('b'), 6)} (SE {_g(est.get('se'), 4)}, {_g(spec.get('level'), 3)}% CI "
                     f"{_g(est.get('ll'), 6)} to {_g(est.get('ul'), 6)}; {e['source']}).")
    if spec["kind"] == "chart.node_edge" and spec.get("recipe") != "network":
        for ed in spec["edges"]:
            est = ed.get("est") or {}
            lines.append(f"Path {ed['from']} -> {ed['to']}{' (covariance)' if ed['kind'] == 'covariance' else ''}: "
                         f"{_g(est.get('b'), 6)}" + (" (constrained)" if est.get("se") is None else
                                                    f" [{_g(est.get('ll'), 6)}, {_g(est.get('ul'), 6)}]"))
    lines.append("All numbers were computed by Stata; the panel lets the user change variables and options (re-run "
                 "in Stata, no model call) and export SVG / PNG / PDF / chart data CSV / do-file. Do not restate "
                 "numbers that are not in this reply.")
    return "\n".join(lines)


from . import charts_b  # noqa: E402,F401  (registers the B batch builders)

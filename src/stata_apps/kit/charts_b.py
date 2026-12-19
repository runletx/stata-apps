"""Chart Kit B batch: raw recipe results -> ChartSpec. Main process, no Stata.

New kinds next to the A batch's ``chart.xy`` / ``chart.point_interval``:

* ``chart.box`` -- one box per group / variable: quartiles, median, adjacent values, outside values;
* ``chart.heatmap`` -- a grid of cells (correlations, counts / percentages, means), Table Kit's heat scale;
* ``chart.pie`` -- shares of a total;
* ``chart.facet`` -- small multiples: the same A-batch chart per group (shared axes), or a scatter matrix;
* ``chart.node_edge`` -- the 16th kind: mediation and SEM path diagrams (estimates + intervals on the edges, from
  the same ResultSet as tables) and networks (degrees by Stata, deterministic layout from :mod:`.graph_layout`).

Bands, stacked areas, spikes and steps (incl. Kaplan-Meier) are ``chart.xy`` layers: ``band`` (gaps where lo / hi
are missing, optional steps), ``spike`` and ``line`` with ``step``.
"""

from __future__ import annotations

from . import graph_layout, specs
from .charts import STAT_LABEL, _cmds, _common, _g, _if_note, _lab, _n, _n_range, BUILDERS
from .specs import T, W, new_id


def _sub(info: dict, v: str | None, by: str = "by") -> dict | None:
    if not v:
        return None
    return T(f"{by} {_lab(info, v)}", f"按 {_lab(info, v)} 分组")


# ------------------------------------------------------------------------------- box ----
def box_spec(raw: dict, *, session_id, epoch) -> tuple[dict, None]:
    o, info = raw["args"], raw["var_info"]
    gs = raw["groups"]
    one = len(o["y"]) == 1
    lab = _lab(info, o["y"][0])
    ns = [g["n"] for g in gs]
    sp = _common(raw, kind="chart.box", recipe="box", title=T(f"Box plot of {lab}", f"{lab} 的箱线图") if one else
                 T("Box plots", "箱线图"), subtitle=_sub(info, o.get("over")), session_id=session_id, epoch=epoch,
                 rule="per-variable", n=sum(ns) if one else None, source="summarize, detail", commands=_cmds(raw))
    sp["provenance"]["sample"]["n_range"] = [min(ns), max(ns)]
    sp.update(orientation="v", value_title=T(lab) if one else T("Value", "数值"),
              group_title=T(_lab(info, o["over"])) if o.get("over") else T(""),
              groups=[{"key": str(g["level"]) if g["level"] is not None else g["var"], "label": T(g["label"]),
                       **{k: g[k] for k in ("n", "q1", "median", "q3", "mean", "lav", "uav", "outside")}} for g in gs])
    n_out = sum(len(g["outside"]) for g in gs)
    sp["notes"] += [
        T("Box = 25th to 75th percentile, line = median (Stata summarize, detail); whiskers = adjacent values, the most "
          "extreme observations within 1.5 × IQR of the box; dots = outside values (the rules of graph box).",
          "箱体 = 第 25 至第 75 百分位数，中间线 = 中位数（Stata summarize, detail）；须 = 相邻值，即离箱体 1.5 倍四分位距以内"
          "最远的观测；点 = 外点（与 graph box 的规则相同）。"),
        T(f"N per box {_n_range(ns)}; {n_out:,} outside values, all drawn.",
          f"每个箱体 N {_n_range(ns)}；外点 {n_out:,} 个，全部画出。")]
    _if_note(sp)
    return sp, None


# ------------------------------------------------------------------- band / area (xy) ----
def band_spec(raw: dict, *, session_id, epoch) -> tuple[dict, None]:
    o, info = raw["args"], raw["var_info"]
    x, lo, hi = o["x"], o["lo"], o["hi"]
    ys = o.get("y") or []
    ss = raw["series"]
    title = T(f"{_lab(info, lo)} to {_lab(info, hi)} by {_lab(info, x)}", f"{_lab(info, lo)} 至 {_lab(info, hi)}（按 {_lab(info, x)}）")
    if ys:
        title = T(f"{_lab(info, ys[0])} with a {_lab(info, lo)}–{_lab(info, hi)} band by {_lab(info, x)}",
                  f"{_lab(info, ys[0])} 及 {_lab(info, lo)}–{_lab(info, hi)} 区间带（按 {_lab(info, x)}）")
    sp = _common(raw, kind="chart.xy", recipe="band", title=title, subtitle=_sub(info, o.get("over")),
                 session_id=session_id, epoch=epoch, rule="per-variable", n=None, source="data", commands=_cmds(raw))
    layers = []
    for i, s in enumerate(ss):
        layers.append({"type": "band", "id": f"band{i}", "role": "data", "style": i, "label": T(s["label"]),
                       "pts": s["pts"]})
        if ys:
            layers.append({"type": "line", "id": f"l{i}", "role": "data", "style": i,
                           "label": T(f"{_lab(info, ys[0])}{' (' + s['label'] + ')' if o.get('over') else ''}",
                                      f"{_lab(info, ys[0])}{'（' + s['label'] + '）' if o.get('over') else ''}"),
                           "pts": s["line"], "markers": len(s["line"]) <= 60})
    sp.update(x={"type": "value", "title": T(_lab(info, x))}, y={"title": T(_lab(info, ys[0])) if ys else
                                                                     T(f"{_lab(info, lo)} – {_lab(info, hi)}")},
              ref={"x": [], "y": []}, sampling=None, fit=None, layers=layers,
              facts={"rows": [len(s["pts"]) for s in ss], "gaps": [s["gaps"] for s in ss]})
    sp["notes"].append(T(f"Each band runs from {lo} (lower edge) to {hi} (upper edge) at each value of {x}, as stored in "
                         "the data (read by Stata, nothing computed by the chart); rows sorted by "
                         f"{x}{' within ' + o['over'] if o.get('over') else ''}.",
                         f"每条区间带在 {x} 的每个取值处从 {lo}（下沿）到 {hi}（上沿），数值就是数据里的值（由 Stata 读取，图表不做计算）；"
                         f"按 {x} 排序{'（' + o['over'] + ' 组内）' if o.get('over') else ''}。"))
    gaps = sum(s["gaps"] for s in ss)
    if gaps:
        sp["notes"].append(T(f"{gaps:,} rows with a missing {lo} or {hi}: the band is broken there (never bridged).",
                             f"{gaps:,} 行的 {lo} 或 {hi} 缺失：区间带在那里断开（不连接）。"))
    bad = sum(s["lo_gt_hi"] for s in ss)
    if bad:
        sp["warnings"].append(W("lo_gt_hi", f"In {bad:,} rows {lo} is larger than {hi}; they are drawn as stored.",
                                f"有 {bad:,} 行 {lo} 大于 {hi}，按数据原样画出。"))
    _if_note(sp)
    return sp, None


def area_spec(raw: dict, *, session_id, epoch) -> tuple[dict, None]:
    o, info = raw["args"], raw["var_info"]
    y, x, over = o["y"][0], o["x"], o["over"]
    st = STAT_LABEL[o["stat"]]
    pct = o.get("percent")
    sp = _common(raw, kind="chart.xy", recipe="area",
                 title=T(f"{'Shares of ' if pct else ''}{st['en'].lower() if not pct else ''}{' of ' if not pct else ''}{_lab(info, y)} by {_lab(info, x)}".replace("  ", " "),
                         f"{_lab(info, y)} 的{'占比' if pct else st['zh']}（按 {_lab(info, x)}）"),
                 subtitle=T(f"stacked by {_lab(info, over)}", f"按 {_lab(info, over)} 堆叠"), session_id=session_id,
                 epoch=epoch, rule="per-variable", n=None, source="collapse", commands=_cmds(raw))
    layers = [{"type": "band", "id": f"area{i}", "role": "area", "style": i, "label": T(s["label"]), "pts": s["pts"],
               "v": s["v"]} for i, s in enumerate(raw["series"])]
    sp.update(x={"type": "value", "title": T(_lab(info, x))},
              y={"title": T("Percent", "百分比") if pct else T(f"{st['en']} of {_lab(info, y)}", f"{_lab(info, y)} 的{st['zh']}")},
              ref={"x": [], "y": []}, sampling=None, fit=None, layers=layers,
              facts={"stat": o["stat"], "percent": pct, "groups": len(layers)})
    sp["notes"].append(T(f"Stacked {st['en'].lower()} of {y} per value of {x} and group (Stata collapse); each layer starts "
                         "where the one below ends (running sum by Stata)"
                         + ("; heights are percentages of the total at that x" if pct else "")
                         + ". A group without observations at an x value adds 0 there (fillin).",
                         f"{y} 在 {x} 每个取值、每组的{st['zh']}（Stata collapse）逐层堆叠，每层从下一层的顶部开始（累计和由 Stata 计算）"
                         + ("；高度是该 x 处合计的百分比" if pct else "") + "。某组在某个 x 取值上没有观测时按 0 计（fillin）。"))
    if raw.get("negative"):
        sp["warnings"].append(W("negative_area", f"{raw['negative']} group values are negative; stacked areas of negative "
                                "values are hard to read (consider a line chart).",
                                f"有 {raw['negative']} 个分组数值为负；负值堆叠很难读（可以改用折线图）。"))
    _if_note(sp)
    return sp, None


# ------------------------------------------------------------------ spike / step (xy) ----
def _simple_xy(raw: dict, recipe: str, session_id, epoch, layer: dict, title_en: str, title_zh: str) -> dict:
    o, info = raw["args"], raw["var_info"]
    y, x, stat = o["y"][0], o["x"], o["stat"]
    ylab, xlab = _lab(info, y), _lab(info, x)
    head = f"{STAT_LABEL[stat]['en']} of {ylab}" if stat != "none" else ylab
    headz = f"{ylab} 的{STAT_LABEL[stat]['zh']}" if stat != "none" else ylab
    s = raw["series"][0]
    sp = _common(raw, kind="chart.xy", recipe=recipe, title=T(f"{head} by {xlab}", f"{headz}（按 {xlab}）"),
                 subtitle=T(title_en, title_zh), session_id=session_id, epoch=epoch, rule="per-variable",
                 n=len(s["pts"]) if stat == "none" else None, source="collapse" if stat != "none" else "data",
                 commands=_cmds(raw))
    sp.update(x={"type": "value", "title": T(xlab)}, y={"title": T(head, headz)}, ref={"x": [], "y": []}, sampling=None,
              fit=None, layers=[{**layer, "label": T(ylab), "pts": s["pts"]}], facts={"points": len(s["pts"]), "stat": stat})
    if stat != "none":
        sp["notes"].append(T(f"One value per {xlab}: the {STAT_LABEL[stat]['en'].lower()} of {ylab} (Stata collapse).",
                             f"{xlab} 每个取值一个数：{ylab} 的{STAT_LABEL[stat]['zh']}（Stata collapse）。"))
    else:
        sp["notes"].append(T(f"Observations in the order of {xlab} (no aggregation).", f"按 {xlab} 排序的原始观测（不汇总）。"))
    _if_note(sp)
    return sp


def spike_spec(raw: dict, *, session_id, epoch) -> tuple[dict, None]:
    sp = _simple_xy(raw, "spike", session_id, epoch, {"type": "spike", "id": "spike", "role": "data", "style": 0,
                                                      "base": 0}, "Spikes from 0", "从 0 起的针状线")
    sp["ref"]["y"].append({"v": 0, "role": "zero"})
    return sp, None


def step_spec(raw: dict, *, session_id, epoch) -> tuple[dict, None]:
    if raw["source"] == "data":
        sp = _simple_xy(raw, "step", session_id, epoch, {"type": "line", "id": "step", "role": "data", "style": 0,
                                                         "step": "end"}, "Step line", "阶梯线")
        sp["notes"].append(T("Steps: each value holds until the next x (Stata connect(stairstep)).",
                             "阶梯：每个值保持到下一个 x（Stata connect(stairstep)）。"))
        return sp, None
    o, info = raw["args"], raw["var_info"]
    level = raw["level"]
    ss = raw["series"]
    st = raw["meta"].get("st") or {}
    sp = _common(raw, kind="chart.xy", recipe="step", title=T("Kaplan–Meier survival estimate", "Kaplan–Meier 生存估计"),
                 subtitle=_sub(info, o.get("over")), session_id=session_id, epoch=epoch, rule="per-variable",
                 n=sum(s["n"] for s in ss), source="sts generate", commands=_cmds(raw))
    layers = []
    for i, s in enumerate(ss):
        layers.append({"type": "band", "id": f"ci{i}", "role": "ci", "style": i, "step": True,
                       "label": T(f"{_g(level, 3)}% CI{' (' + s['label'] + ')' if o.get('over') else ''}",
                                  f"{_g(level, 3)}% 置信区间{'（' + s['label'] + '）' if o.get('over') else ''}"),
                       "pts": s["band"]})
        layers.append({"type": "line", "id": f"s{i}", "role": "data", "style": i, "step": "end", "label": T(s["label"]),
                       "pts": s["pts"]})
    sp.update(x={"type": "value", "title": T("Analysis time", "分析时间") if not st.get("time") else
                 T(f"Analysis time ({st['time']})", f"分析时间（{st['time']}）")},
              y={"title": T("Survival probability", "生存概率")}, ref={"x": [], "y": []}, sampling=None, fit=None,
              layers=layers, source="km", level=level,
              facts={"N": [s["n"] for s in ss], "events": [s["events"] for s in ss]})
    sp["notes"] += [
        T("Kaplan–Meier product-limit estimate and pointwise " f"{_g(level, 3)}% confidence band (log–log), both from "
          "Stata sts generate s / lb(s) / ub(s) on the stset data; the curve starts at S(0) = 1 and steps down at each "
          "failure time.",
          f"Kaplan–Meier 乘积极限估计及逐点 {_g(level, 3)}% 置信带（log–log 变换），都来自 Stata 对 stset 数据的 "
          "sts generate s / lb(s) / ub(s)；曲线从 S(0) = 1 开始，在每个失效时间下降。"),
        T("; ".join(f"{s['label']}: N = {_n(s['n'])}, {_n(s['events'])} failures" for s in ss) + ".",
          "；".join(f"{s['label']}：N = {_n(s['n'])}，失效 {_n(s['events'])} 次" for s in ss) + "。")]
    _if_note(sp)
    return sp, None


# --------------------------------------------------------------------------- heatmap ----
def heatmap_spec(raw: dict, *, session_id, epoch) -> tuple[dict, None]:
    o, info = raw["args"], raw["var_info"]
    if raw["source"] == "correlation":
        vs = [{"key": v, "label": T(_lab(info, v))} for v in raw["rows"]]
        sp = _common(raw, kind="chart.heatmap", recipe="heatmap", title=T("Correlation heatmap", "相关系数热力图"),
                     subtitle=T("Pearson, listwise", "Pearson，成列删除"), session_id=session_id, epoch=epoch,
                     rule="listwise", n=raw["n"], source="correlate", commands=_cmds(raw))
        sp.update(source="correlation", stat="r", rows=vs, cols=vs, cells=raw["cells"], ns=None,
                  scale={"type": "diverging", "domain": [-1, 1]}, fmt="r2", value_title=T("Correlation", "相关系数"),
                  row_title=T(""), col_title=T(""))
        sp["notes"].append(T(f"Pearson correlations of the observations with every variable non-missing (N = {_n(raw['n'])}; "
                             "Stata correlate, r(C)). Colour shows sign and size only.",
                             f"所有变量都不缺失的观测的 Pearson 相关系数（N = {_n(raw['n'])}；Stata correlate，r(C)）。颜色只表示正负和大小。"))
        _if_note(sp)
        return sp, None
    rv, cv, stat = o["rows"], o["cols"], raw["stat"]
    cells = raw["cells"]
    flat = [v for r in cells for v in r if v is not None]
    if stat == "mean":
        lo, hi = (min(flat), max(flat)) if flat else (0, 1)
        scale = {"type": "diverging", "domain": [-max(abs(lo), abs(hi)), max(abs(lo), abs(hi))]} if lo < 0 < hi else \
            {"type": "sequential", "domain": [lo, hi]}
        fmt = "num"
        vt = T(f"Mean of {_lab(info, o['y'][0])}", f"{_lab(info, o['y'][0])} 的均值")
    else:
        scale = {"type": "sequential", "domain": [0, max(flat) if flat else 1]}
        fmt = "int" if stat == "count" else "pct"
        vt = {"count": T("Count", "频数"), "row_pct": T("Row %", "行百分比"), "col_pct": T("Column %", "列百分比"),
              "cell_pct": T("Cell %", "单元格百分比")}[stat]
    sp = _common(raw, kind="chart.heatmap", recipe="heatmap",
                 title=T(f"{vt['en']} by {_lab(info, rv)} and {_lab(info, cv)}", f"{vt['zh']}（{_lab(info, rv)} × {_lab(info, cv)}）"),
                 subtitle=None, session_id=session_id, epoch=epoch, rule="per-variable",
                 n=sum(n for r in raw["ns"] for n in r if n), source="collapse", commands=_cmds(raw))
    sp.update(source="table", stat=stat, rows=[{"key": r["key"], "label": T(r["label"])} for r in raw["rows"]],
              cols=[{"key": c["key"], "label": T(c["label"])} for c in raw["cols"]], cells=cells, ns=raw["ns"],
              scale=scale, fmt=fmt, value_title=vt, row_title=T(_lab(info, rv)), col_title=T(_lab(info, cv)))
    how = {"count": ("number of observations", "观测数"), "row_pct": ("percent of the row total", "占行合计的百分比"),
           "col_pct": ("percent of the column total", "占列合计的百分比"),
           "cell_pct": ("percent of all observations", "占全部观测的百分比"),
           "mean": (f"mean of {o['y'][0] if o.get('y') else ''} (empty cell = no observations)",
                    f"{o['y'][0] if o.get('y') else ''} 的均值（空格 = 没有观测）")}[stat]
    sp["notes"].append(T(f"Each cell: {how[0]} for {rv} × {cv} (Stata collapse + fillin); observations with a missing {rv} "
                         f"or {cv} are left out. Colour shows size only.",
                         f"每个格子：{rv} × {cv} 的{how[1]}（Stata collapse + fillin）；{rv} 或 {cv} 缺失的观测不计入。颜色只表示大小。"))
    if fmt == "pct":  # 30.6 + 27.8 + 41.7 = 100.1 is rounding, not an error
        tot = {"row_pct": ("each row", "每行"), "col_pct": ("each column", "每列"), "cell_pct": ("all cells", "全部格子")}[stat]
        sp["notes"].append(T(f"Cell numbers are rounded to 1 decimal, so {tot[0]} may not add up to exactly 100 (hover "
                             "a cell for more digits; the CSV export keeps full precision).",
                             f"格子里的数值四舍五入到 1 位小数，{tot[1]}合计可能不是正好 100（悬停看更多位数；导出 CSV 保留全精度）。"))
    _if_note(sp)
    return sp, None


# ------------------------------------------------------------------------------- pie ----
def pie_spec(raw: dict, *, session_id, epoch) -> tuple[dict, None]:
    o, info = raw["args"], raw["var_info"]
    over = o["over"]
    ys = o.get("y") or []
    total = sum(s["v"] for s in raw["slices"])
    what = T(f"Sum of {_lab(info, ys[0])}", f"{_lab(info, ys[0])} 的合计") if ys else T("Observations", "观测数")
    sp = _common(raw, kind="chart.pie", recipe="pie",
                 title=T(f"Shares of {what['en'].lower()} by {_lab(info, over)}", f"{what['zh']}的构成（按 {_lab(info, over)}）"),
                 subtitle=None, session_id=session_id, epoch=epoch, rule="per-variable",
                 n=sum(s["n"] for s in raw["slices"]), source="collapse", commands=_cmds(raw))
    sp.update(slices=[{**s, "label": T(s["label"])} for s in raw["slices"]], total=total, value_title=what,
              group_title=T(_lab(info, over)))
    sp["notes"].append(T(f"Slices: {what['en'].lower()} per {over} and its percent of the total {_g(total)} (Stata collapse "
                         f"+ egen total); observations with a missing {over} are left out.",
                         f"每块：每个 {over} 的{what['zh']}及其占合计 {_g(total)} 的百分比（Stata collapse + egen total）；"
                         f"{over} 缺失的观测不计入。"))
    _if_note(sp)
    return sp, None


# ------------------------------------------------------------------------------ facet ----
def facet_spec(raw: dict, *, session_id, epoch) -> tuple[dict, None]:
    o, info = raw["args"], raw["var_info"]
    of = o["of"]
    panels = []
    cmds: list[str] = []
    for p in raw["panels"]:
        ps, _ = BUILDERS["scatter" if of == "matrix" else of](p["raw"], session_id=session_id, epoch=epoch)
        ps["id"] = f"{ps['id']}"
        sk = p.get("fit_skipped")
        panels.append({"key": p["key"], "label": T(p["label"]), "row": p.get("row"), "col": p.get("col"), "spec": ps,
                       "note": T(sk["en"], sk["zh"]) if sk else None})
        cmds += ps["provenance"]["commands"][:6]
    if of == "matrix":
        title = T("Scatter matrix", "散点矩阵")
        sub = T(", ".join(_lab(info, v) for v in o["y"]))
    else:
        first = next((p["spec"] for p in panels if not p["note"]), panels[0]["spec"])   # a panel with its curve
        title = T(f"{first['title']['en'].split(' (')[0]}", f"{first['title']['zh']}")
        sub = T(f"by {_lab(info, o['by'])}", f"按 {_lab(info, o['by'])} 分面")
    sp = _common(raw, kind="chart.facet", recipe="facet", title=title, subtitle=sub, session_id=session_id, epoch=epoch,
                 rule="listwise" if of == "matrix" else "per-variable", n=None, source=of, commands=cmds[:30])
    ns = [p["spec"]["provenance"]["sample"].get("n") for p in panels]
    known = [n for n in ns if n is not None]
    sp["provenance"]["sample"]["n_range"] = [min(known), max(known)] if known else None
    sp.update(of=of, by={"var": o["by"], "label": T(_lab(info, o["by"]))} if o.get("by") else None,
              layout="matrix" if of == "matrix" else "wrap", panels=panels,
              vars=[{"key": v, "label": T(_lab(info, v))} for v in o["y"]] if of == "matrix" else None,
              cols=o.get("cols") or (len(o["y"]) - 1 if of == "matrix" else min(3, len(panels))),
              shared={"x": True, "y": True}, common_bins=raw.get("common_bins"))
    if of == "matrix":
        sp["notes"].append(T(f"Lower triangle of the scatter matrix: every pair of {', '.join(o['y'])}, on the observations "
                             "with all of them non-missing (listwise); each panel samples at most "
                             f"{o['max_points']:,} points (Stata, fixed seed) and says so.",
                             f"散点矩阵的下三角：{', '.join(o['y'])} 两两组合，用所有变量都不缺失的观测（成列删除）；每个小图最多抽样 "
                             f"{o['max_points']:,} 个点（Stata，固定种子），抽样时会注明。"))
    else:
        sp["notes"].append(T(f"One panel per value of {o['by']} (the same Stata recipe run with if {o['by']} == value); "
                             "axes are shared so panels compare directly.",
                             f"{o['by']} 的每个取值一个小图（同一个 Stata 配方加 if {o['by']} == 取值 运行）；坐标轴共用，便于直接比较。"))
        cb = raw.get("common_bins")
        if cb:
            sp["notes"].append(T(f"Common bins from the pooled sample: start {_g(cb['start'])}, width {_g(cb['width'])} "
                                 f"({_n(cb['bins'])} bins; Stata twoway__histogram_gen).",
                                 f"共用分箱来自合并样本：起点 {_g(cb['start'])}，宽度 {_g(cb['width'])}（{_n(cb['bins'])} 个分箱；"
                                 "Stata twoway__histogram_gen）。"))
        skipped = [p for p in panels if p["note"]]
        if skipped:
            names = ", ".join(p["label"]["en"] for p in skipped)
            names_zh = "、".join(p["label"]["zh"] for p in skipped)
            sp["notes"].append(T(f"Panels without a fitted curve ({names}): Stata could not fit it there (too few "
                                 "observations or no variation); their data are drawn and the other panels are fitted "
                                 "as usual.",
                                 f"没有拟合线的小图（{names_zh}）：这些小图里 Stata 不能拟合（观测太少或没有变化），只画数据；"
                                 "其他小图照常拟合。"))
    for p in panels:
        for w in p["spec"]["warnings"]:
            if w["code"] not in {x["code"] for x in sp["warnings"]}:
                sp["warnings"].append({**w, "en": f"{p['label']['en']}: {w['en']}", "zh": f"{p['label']['zh']}：{w['zh']}"})
    _if_note(sp)
    return sp, None


# ------------------------------------------------------------- node-and-edge (16th) ----
def _est(e: dict | None) -> dict | None:
    if not e:
        return None
    return {"b": e["b"], "se": e["se"], "stat": e["stat"], "p": e["p"], "ll": e["ll"], "ul": e["ul"], "df": None,
            "dist": "z", "source": e.get("source", "r(table)")}


def _sem_rs(model: dict, coefs: dict, derived: list[dict], session_id, epoch, level, commands) -> dict:
    return {"id": new_id("rs"), "kind": "sem", "level": level,
            "models": [{"key": "sem", "cmd": model["cmd"], "cmdline": model["cmdline"], "N": model["N"]}],
            "coefs": [{"model": "sem", "eq": k.partition(":")[0], "term": k.partition(":")[2], "est": _est(v)}
                      for k, v in coefs.items()],
            "derived": derived, "provenance": {"session_id": session_id, "epoch": epoch, "commands": commands}}


def mediation_spec(raw: dict, *, session_id, epoch) -> tuple[dict, dict]:
    o, info = raw["args"], raw["var_info"]
    y, x, meds, level = o["y"][0], o["x"], o["mediators"], o["level"]
    P = raw["paths"]
    md = raw["model"]
    pos = graph_layout.mediation(x, y, meds)
    nodes = [{"id": v, "label": T(_lab(info, v)), "var": v, "shape": "observed", "pos": {"x": pos[v][0], "y": pos[v][1]},
              "role": "x" if v == x else "y" if v == y else "m"} for v in [x] + meds + [y]]
    edges = []
    for m in meds:
        edges.append({"id": f"{m}:{x}", "from": x, "to": m, "kind": "path", "est": _est(P[f"{m}:{x}"]), "label": T("a")})
        edges.append({"id": f"{y}:{m}", "from": m, "to": y, "kind": "path", "est": _est(P[f"{y}:{m}"]), "label": T("b")})
    edges.append({"id": f"{y}:{x}", "from": x, "to": y, "kind": "path", "est": _est(P[f"{y}:{x}"]), "label": T("c′"),
                  "bend": graph_layout.mediation_bend(meds)})
    eff = {(e["kind"], e["path"]): e for e in raw["effects"]}
    effects = []
    for kind, lab in (("indirect", T("Indirect effect", "间接效应")), ("direct", T("Direct effect", "直接效应")),
                      ("total", T("Total effect", "总效应"))):
        e = eff.get((kind, f"{y}:{x}"))
        if e:
            effects.append({"key": kind, "label": lab, "est": _est({**e, "source": "estat teffects"}),
                            "source": "estat teffects"})
    for s in raw.get("specific") or []:
        effects.append({"key": f"indirect_{s['mediator']}", "label": T(f"Indirect via {_lab(info, s['mediator'])}",
                                                                      f"经 {_lab(info, s['mediator'])} 的间接效应"),
                        "est": _est({**s, "source": "nlcom"}), "source": "nlcom"})
    derived = [{"model": "sem", "key": e["key"], "label": e["label"], "source": e["source"], "est": e["est"]} for e in effects]
    cmds = _cmds(raw)
    rs = _sem_rs(md, P, derived, session_id, epoch, level, cmds)
    sp = _common(raw, kind="chart.node_edge", recipe="mediation",
                 title=T(f"Mediation: {_lab(info, x)} → {' / '.join(_lab(info, m) for m in meds)} → {_lab(info, y)}",
                         f"中介效应：{_lab(info, x)} → {' / '.join(_lab(info, m) for m in meds)} → {_lab(info, y)}"),
                 subtitle=T(f"sem, N = {_n(md['N'])}, delta-method {_g(level, 3)}% CIs",
                            f"sem，N = {_n(md['N'])}，delta 方法 {_g(level, 3)}% 置信区间"),
                 session_id=session_id, epoch=epoch, rule="listwise", n=md["N"], source="sem + estat teffects",
                 commands=cmds)
    sp.update(nodes=nodes, edges=edges, layout="manual", directed=True, effects=effects, level=level, standardized=False,
              results_id=rs["id"], model={k: md.get(k) for k in ("cmd", "cmdline", "N")},
              controls=[{"var": c, "label": T(_lab(info, c))} for c in o["controls"]])
    sp["notes"] += [
        T("The model is estimated by Stata sem with a fixed template; changing a variable in the panel re-estimates it "
          "the same way.",
          "模型由 Stata sem 按固定模板估计；在面板里换变量会用同样的模板重新估计。"),
        T(f"Command: {md['cmdline']} on the {_n(md['N'])} observations with every variable non-missing; e() and the "
          "stored estimates were held and restored (nothing stored), the data and variable order were not changed.",
          f"命令：{md['cmdline']}，用所有变量都不缺失的 {_n(md['N'])} 个观测；e() 和已存估计已保存并恢复（不 estimates "
          "store），数据和变量顺序没有改动。"),
        T("Edges: path coefficients with their standard errors and intervals (r(table) of sem). Direct, indirect and "
          "total effects: estat teffects, intervals b ± z·SE (delta method)"
          + ("; the indirect effect through each mediator: nlcom (delta method)" if len(meds) > 1 else "")
          + ". No bootstrap.",
          "连线：路径系数及其标准误和区间（sem 的 r(table)）。直接、间接、总效应：estat teffects，区间 = b ± z·标准误（delta 方法）"
          + ("；经每个中介变量的间接效应：nlcom（delta 方法）" if len(meds) > 1 else "") + "。没有使用 bootstrap。")]
    if o["controls"]:
        sp["notes"].append(T(f"Controls in every equation (not drawn): {', '.join(o['controls'])}.",
                             f"每个方程都包含控制变量（图中不画）：{', '.join(o['controls'])}。"))
    _if_note(sp)
    return sp, rs


def path_spec(raw: dict, *, session_id, epoch) -> tuple[dict, dict]:
    o = raw["args"]
    md, C = raw["model"], raw["coefs"]
    obs, labels = raw["observed"], raw["labels"]
    level = o["level"]
    paths, covs, evar = [], [], {}
    for k, e in C.items():
        eq, _, term = k.partition(":")
        if k.startswith("/"):
            eq, term = "/", k[1:].removeprefix(":")
            if term.startswith("var(e.") and term.endswith(")"):
                evar[term[6:-1]] = e
            elif term.startswith("cov(") and term.endswith(")"):
                a, _, b = term[4:-1].partition(",")
                covs.append((a.removeprefix("e."), b.removeprefix("e."), k, e, a.startswith("e.")))
            continue
        if term == "_cons" or not eq:
            continue
        paths.append((term, eq, k, e))
    names = sorted({a for a, b, _, _ in paths} | {b for a, b, _, _ in paths} | {a for a, b, *_ in covs} | {b for a, b, *_ in covs})
    latent = {n for n in names if not obs.get(n)}
    if len(names) > 40 or len(paths) + len(covs) > 80:
        raise ValueError(f"the model has {len(names)} variables and {len(paths) + len(covs)} paths (limit 40 / 80); use "
                         "Stata's sem diagram (Graph Viewer) for larger models")
    pos = graph_layout.layered(names, [(a, b) for a, b, _, _ in paths], latent)
    endo = {b for _, b, _, _ in paths}
    parents: dict[str, set] = {}
    for a, b, _, _ in paths:
        parents.setdefault(b, set()).add(a)
    outs = {a for a, _, _, _ in paths}
    items = {n for n in names if n not in latent and parents.get(n) and n not in outs and parents[n] <= latent}
    nodes = [{"id": n, "label": T(labels.get(n) or n), "var": n, "shape": "latent" if n in latent else "observed",
              "role": "item" if n in items else None,
              "pos": {"x": pos[n][0], "y": pos[n][1]}, "error_var": _est(evar.get(n)) if n in endo else None}
             for n in names]
    edges = [{"id": k, "from": a, "to": b, "kind": "path", "est": _est(e),
              "constrained": e["se"] is None, "label": None, "measure": a in latent and b in items}
             for a, b, k, e in paths]
    edges += [{"id": k, "from": a, "to": b, "kind": "covariance", "est": _est(e), "constrained": e["se"] is None,
               "error": err, "label": None} for a, b, k, e, err in covs]
    effects = []
    for e in raw.get("effects") or []:
        if e["kind"] != "indirect" or not e["b"]:
            continue
        eq, _, term = e["path"].partition(":")
        effects.append({"key": f"indirect:{e['path']}", "label": T(f"Indirect {term} → {eq}", f"间接效应 {term} → {eq}"),
                        "est": _est({**e, "source": "estat teffects"}), "source": "estat teffects"})
    cmds = [md["cmdline"], md["replay"]] + list(raw.get("effect_lines") or [])[:1]
    derived = [{"model": "sem", "key": e["key"], "label": e["label"], "source": e["source"], "est": e["est"]} for e in effects]
    rs = _sem_rs(md, C, derived, session_id, epoch, level, cmds)
    nm = md["estimates_name"] if md["estimates_name"] != "." else "e()"
    sp = _common(raw, kind="chart.node_edge", recipe="path", title=T(f"Path diagram ({nm})", f"路径图（{nm}）"),
                 subtitle=T(f"{md['cmd']}, N = {_n(md['N'])}{', standardized' if o['standardized'] else ''}",
                            f"{md['cmd']}，N = {_n(md['N'])}{'，标准化系数' if o['standardized'] else ''}"),
                 session_id=session_id, epoch=epoch, rule="e(sample)", n=md["N"], source=f"estimates {nm}", commands=cmds)
    sp.update(nodes=nodes, edges=edges, layout="manual", directed=True, effects=effects, level=level,
              standardized=o["standardized"], results_id=rs["id"],
              model={k: md.get(k) for k in ("cmd", "cmdline", "N", "estimates_name", "chi2_ms", "df_ms", "p_ms")})
    sp["notes"].append(T(f"Read from the stored {md['cmd']} result {nm} (no model was fitted): {md['cmdline']}. Edges: "
                         f"{'standardized ' if o['standardized'] else ''}coefficients with {_g(level, 3)}% intervals from the "
                         "replay's r(table); a coefficient fixed at 1 is the scale of a latent variable (constrained). "
                         "Ovals: latent variables; boxes: observed.",
                         f"读取已保存的 {md['cmd']} 结果 {nm}（没有重新估计）：{md['cmdline']}。连线：{'标准化' if o['standardized'] else ''}"
                         f"系数及 {_g(level, 3)}% 区间，来自重放结果的 r(table)；固定为 1 的系数是潜变量的尺度（约束）。"
                         "椭圆：潜变量；方框：观测变量。"))
    if md["cmd"] == "gsem":
        sp["warnings"].append(W("gsem_paths_only", "gsem: paths and their intervals only; indirect effects are not "
                                "available (Stata's estat teffects does not support gsem).",
                                "gsem：只画路径及其区间；没有间接效应（Stata 的 estat teffects 不支持 gsem）。"))
    elif effects:
        sp["notes"].append(T("Indirect effects: estat teffects, intervals b ± z·SE (delta method).",
                             "间接效应：estat teffects，区间 = b ± z·标准误（delta 方法）。"))
    return sp, rs


def network_spec(raw: dict, *, session_id, epoch) -> tuple[dict, None]:
    o, info = raw["args"], raw["var_info"]
    directed = o["directed"]
    nodes_raw = sorted(raw["nodes"], key=lambda n: (-(n["degree"] or 0), n["id"]))
    edges_raw = raw["edges"]
    pos = graph_layout.force([n["id"] for n in nodes_raw], [(e["from"], e["to"], e["w"]) for e in edges_raw])
    nodes = [{"id": n["id"], "label": T(n["label"]), "shape": "observed", "pos": {"x": pos[n["id"]][0], "y": pos[n["id"]][1]},
              "stats": {"degree": n["degree"], "in": n["in"] if directed else None, "out": n["out"] if directed else None,
                        "strength": n["strength"]}} for n in nodes_raw]
    edges = [{"id": f"{e['from']}->{e['to']}", "from": e["from"], "to": e["to"], "kind": "link", "weight": e["w"],
              "k": e["k"]} for e in edges_raw]
    sp = _common(raw, kind="chart.node_edge", recipe="network",
                 title=T(f"Network of {_lab(info, o['from'])} → {_lab(info, o['to'])}" if directed else
                         f"Network of {_lab(info, o['from'])} – {_lab(info, o['to'])}",
                         f"网络：{_lab(info, o['from'])} {'→' if directed else '–'} {_lab(info, o['to'])}"),
                 subtitle=T(f"{len(nodes)} nodes, {len(edges)} ties{', weighted by ' + o['weight'] if o.get('weight') else ''}",
                            f"{len(nodes)} 个节点，{len(edges)} 条连线{'，权重 ' + o['weight'] if o.get('weight') else ''}"),
                 session_id=session_id, epoch=epoch, rule="listwise", n=len(edges), source="collapse",
                 commands=_cmds(raw))
    top = nodes_raw[:3]
    sp.update(nodes=nodes, edges=edges, layout="force", directed=directed, effects=[], level=None, standardized=False,
              weighted=bool(o.get("weight")), facts={"nodes": len(nodes), "edges": len(edges), "loops": raw["loops"]})
    sp["notes"] += [
        T(f"Ties from {o['from']} to {o['to']}{' (direction ignored: A–B and B–A are one tie)' if not directed else ''}; "
          f"repeated ties are merged (count and {'summed ' + o['weight'] if o.get('weight') else 'number'} kept); "
          f"degree = number of distinct ties of a node{', in / out by direction' if directed else ''}"
          f"{', strength = sum of ' + o['weight'] if o.get('weight') else ''} (all by Stata collapse).",
          f"连线从 {o['from']} 到 {o['to']}{'（不分方向：A–B 与 B–A 算一条）' if not directed else ''}；重复的连线合并"
          f"（保留次数和{o['weight'] + ' 之和' if o.get('weight') else '条数'}）；度数 = 节点的不同连线数"
          f"{'，按方向分入度 / 出度' if directed else ''}{'，强度 = ' + o['weight'] + ' 之和' if o.get('weight') else ''}"
          "（都由 Stata collapse 计算）。"),
        T("Layout: deterministic force-directed placement (same data, same picture); positions carry no statistical "
          "meaning. Highest degree: " + ", ".join(f"{n['label']} ({_n(n['degree'])})" for n in top) + ".",
          "布局：确定性的力导向布局（同一份数据每次结果一样）；位置本身没有统计含义。度数最高："
          + "，".join(f"{n['label']}（{_n(n['degree'])}）" for n in top) + "。")]
    if raw["loops"]:
        sp["notes"].append(T(f"{raw['loops']} self-ties (from = to) are left out.", f"{raw['loops']} 条自环（起点 = 终点）未计入。"))
    _if_note(sp)
    return sp, None


BUILDERS_B = {"box": box_spec, "band": band_spec, "area": area_spec, "spike": spike_spec, "step": step_spec,
              "heatmap": heatmap_spec, "pie": pie_spec, "facet": facet_spec, "mediation": mediation_spec,
              "path": path_spec, "network": network_spec}
BUILDERS.update(BUILDERS_B)

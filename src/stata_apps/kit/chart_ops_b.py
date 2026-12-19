"""Chart Kit B batch recipes inside the Stata worker: box plots, interval bands and stacked areas, heatmaps,
pie charts, spikes and steps (incl. Kaplan-Meier), facets / scatter matrices and node-and-edge diagrams (mediation,
SEM paths, networks). Same rules as :mod:`.chart_ops` (A batch):

* every number is computed by Stata (``summarize, detail`` quartiles and adjacent values = what ``graph box`` uses,
  ``collapse`` / ``fillin``, ``correlate``, ``sts generate``, ``sem`` + ``estat teffects`` + ``nlcom``, degrees by
  ``collapse``); the frontend only draws;
* read-only: a temporary frame (``frame put``), ``_return hold`` (and ``_estimates hold, copy`` whenever a model is
  read or fitted), ``set type double`` while a recipe runs; the user's data, sort order, e(), r(), stored estimates,
  matrices, scalars and frames are not touched;
* each command group records its frame-put line and the lines run inside the frame, verbatim, so the paper-figure
  do-file can replay them in a fresh Stata and assert every number.

Only ``mediation`` fits a model (``sem``), always with the same fixed template (the model call and, the panel's re-fit with other variables; :data:`.chart_guard.MEDIATION_PATCH`), inside ``_estimates hold``. ``path`` reads a stored ``sem`` / ``gsem`` result (replay, ``estat teffects``).
"""

from __future__ import annotations

import re

from ..inspect_ops import _mx
from . import chart_guard as cg
from .chart_ops import OPS, FitDataError, Frame, _cat_text, _cols, _level_label, _lit, _obs, _rnum, _run
from .guard import KitInputError, check_if
from .ops import Guarded, _matrix, _scalar, _var_info, data_meta


def _info(worker, o: dict, numeric: list[str], other: list[str] = ()) -> tuple[dict, dict]:
    cond, cvars = check_if(o.get("if_"))
    info = _var_info([v for v in numeric if v])
    if other:
        info.update(_var_info([v for v in other if v], numeric=False))
    _var_info(cvars, numeric=False)
    return info, data_meta(worker)


def _levels_max(worker, var: str, cond: str | None, mx: int, what: str) -> list[int]:
    r = worker.run_capture(f"quietly levelsof {var}{' if ' + cond if cond else ''}", echo=False, limit=4000)
    if r["rc"]:
        raise KitInputError(f"Stata could not list the groups of {var} r({r['rc']}): {r['error']}")
    levs = _mx("`r(levels)'").split()
    if not levs:
        raise KitInputError(f"{var} has no non-missing values in the sample")
    if len(levs) > mx:
        raise KitInputError(f"{var} has {len(levs)} groups; at most {mx} {what}")
    out = []
    for v in levs:
        if not re.fullmatch(r"-?\d+", v):
            raise KitInputError(f"{var} must have integer codes to define groups (got {v})")
        out.append(int(v))
    return out


def _and(*conds: str | None) -> str | None:
    cs = [c for c in conds if c]
    if not cs:
        return None
    return " & ".join(f"({c})" if len(cs) > 1 else c for c in cs)


# ----------------------------------------------------------------------------- box ----
def op_box(worker, o: dict) -> dict:
    over, cond = o.get("over"), o.get("if_")
    info, meta = _info(worker, o, list(o["y"]) + ([over] if over else []))
    with Guarded(worker), Frame(worker, list(o["y"]) + ([over] if over else []), cond) as fr:
        if over:
            levs = _levels_max(worker, over, f"!missing({o['y'][0]})", cg.MAX_BOX_GROUPS, "boxes can be drawn")
            series = [(o["y"][0], f"{over} == {lv}", _level_label(over, lv), lv) for lv in levs]
        else:
            series = [(v, None, info[v]["label"] or v, None) for v in o["y"]]
        S = len(series)
        lines = [f"set obs {S}"] if _obs() < S else []
        lines += [f"generate double {v} = ." for v in ("__n", "__q1", "__md", "__q3", "__mean", "__lav", "__uav")]
        _run(worker, lines, "prepare the box statistics")
        for j, (v, c, _, _) in enumerate(series, 1):
            cc = f"!missing({v})" + (f" & {c}" if c else "")
            iqr = f"(__q3[{j}] - __q1[{j}])"
            L = [f"summarize {v} if {cc}, detail", f"replace __n = r(N) in {j}", f"replace __q1 = r(p25) in {j}",
                 f"replace __md = r(p50) in {j}", f"replace __q3 = r(p75) in {j}", f"replace __mean = r(mean) in {j}",
                 f"summarize {v} if {cc} & {v} >= __q1[{j}] - 1.5*{iqr}", f"replace __lav = r(min) in {j}",
                 f"summarize {v} if {cc} & {v} <= __q3[{j}] + 1.5*{iqr}", f"replace __uav = r(max) in {j}",
                 f"generate byte __o{j} = {cc} & ({v} < __lav[{j}] | {v} > __uav[{j}])"]
            _run(worker, L, f"compute the box of {v}")
            lines += L
        stats = _cols(["__n", "__q1", "__md", "__q3", "__mean", "__lav", "__uav"], 0, S)
        groups, n_out = [], 0
        for j, (v, _, lab, lv) in enumerate(series, 1):
            outs = sorted(r[0] for r in _cols([v, f"__o{j}"]) if r[1] == 1 and r[0] is not None)
            n_out += len(outs)
            st = stats[j - 1]
            if not st[0]:
                raise KitInputError(f"no observations for {lab}")
            groups.append({"var": v, "level": lv, "label": lab, "n": st[0], "q1": st[1], "median": st[2], "q3": st[3],
                           "mean": st[4], "lav": st[5], "uav": st[6], "outside": outs})
        if n_out > cg.MAX_OUTSIDE:
            raise KitInputError(f"{n_out:,} outside values (limit {cg.MAX_OUTSIDE:,}); restrict the sample with if_")
        cmds = {"put": fr.put, "lines": lines}
    return {"recipe": "box", "args": o, "var_info": info, "meta": meta, "groups": groups, "commands": [cmds]}


# ------------------------------------------------------------------------ band / area ----
def op_band(worker, o: dict) -> dict:
    x, lo, hi, over, cond = o["x"], o["lo"], o["hi"], o.get("over"), o.get("if_")
    ys = list(o.get("y") or [])
    vars_ = [x, lo, hi] + ys + ([over] if over else [])
    info, meta = _info(worker, o, vars_)
    with Guarded(worker), Frame(worker, vars_, cond) as fr:
        lines = [f"drop if missing({x})"] + ([f"drop if missing({over})"] if over else [])
        _run(worker, lines, "drop rows without x")
        levs = _levels_max(worker, over, None, cg.MAX_SERIES, "bands can be overlaid") if over else [None]
        srt = [f"sort {over + ' ' if over else ''}{x}, stable"]
        _run(worker, srt, "sort")
        lines += srt
        data = _cols(vars_)
        cmds = {"put": fr.put, "lines": lines}
    series = []
    for i, lv in enumerate(levs):
        sel = [(j + 1, r) for j, r in enumerate(data) if lv is None or r[-1] == lv]
        if len(sel) > cg.MAX_LINE_POINTS:
            raise KitInputError(f"{len(sel):,} rows in one band (limit {cg.MAX_LINE_POINTS:,}); use if_ or collapse first")
        if not sel:
            continue
        bad = sum(1 for _, r in sel if r[1] is not None and r[2] is not None and r[1] > r[2])
        series.append({"level": lv, "label": _level_label(over, lv) if over else (info[lo]["label"] or f"{lo}–{hi}"),
                       "obs": [j for j, _ in sel], "pts": [[r[0], r[1], r[2]] for _, r in sel],
                       "line": [[r[0], r[3]] for _, r in sel] if ys else None,
                       "gaps": sum(1 for _, r in sel if r[1] is None or r[2] is None), "lo_gt_hi": bad})
    if not series:
        raise KitInputError("no observations in the sample")
    return {"recipe": "band", "args": o, "var_info": info, "meta": meta, "series": series, "commands": [cmds]}


def op_area(worker, o: dict) -> dict:
    y, x, over, cond, stat = o["y"][0], o["x"], o["over"], o.get("if_"), o["stat"]
    info, meta = _info(worker, o, [y, x, over])
    with Guarded(worker), Frame(worker, [y, x, over], cond) as fr:
        lines = [f"drop if missing({x}, {over})"]
        _run(worker, lines, "drop rows without x or group")
        levs = _levels_max(worker, over, None, cg.MAX_SERIES, "areas can be stacked")
        L = [f"collapse ({stat}) __v = {y}, by({x} {over})", f"fillin {x} {over}", "replace __v = 0 if _fillin",
             "drop _fillin", f"sort {x} {over}", f"by {x}: generate double __hi = sum(__v)",
             "generate double __lo = __hi - __v"]
        if o.get("percent"):
            L += [f"by {x}: egen double __tot = total(__v)", "replace __lo = 100*__lo/__tot",
                  "replace __hi = 100*__hi/__tot"]
        _run(worker, L, "stack the areas")
        lines += L
        r = worker.run_capture("quietly count if __v < 0", echo=False, limit=1000)
        neg = int(_rnum("N") or 0) if not r["rc"] else 0
        data = _cols([x, over, "__v", "__lo", "__hi"])
        cmds = {"put": fr.put, "lines": lines}
    nx = len({r[0] for r in data})
    if nx > cg.MAX_LINE_POINTS:
        raise KitInputError(f"{nx:,} x values (limit {cg.MAX_LINE_POINTS:,})")
    series = []
    for lv in levs:
        sel = [(j + 1, r) for j, r in enumerate(data) if r[1] == lv]
        series.append({"level": lv, "label": _level_label(over, lv), "obs": [j for j, _ in sel],
                       "pts": [[r[0], r[3], r[4]] for _, r in sel], "v": [r[2] for _, r in sel]})
    return {"recipe": "area", "args": o, "var_info": info, "meta": meta, "series": series, "negative": neg,
            "commands": [cmds]}


# ------------------------------------------------------------------------ spike / step ----
def _xy_simple(worker, o: dict, recipe: str) -> dict:
    y, x, stat, cond = o["y"][0], o["x"], o["stat"], o.get("if_")
    info, meta = _info(worker, o, [y, x])
    with Guarded(worker), Frame(worker, [y, x], cond) as fr:
        if stat == "none":
            lines = [f"drop if missing({y}, {x})", f"sort {x}, stable"]
        else:
            lines = [f"drop if missing({x})", f"collapse ({stat}) {y}, by({x})"]
        _run(worker, lines, "compute the values")
        if _obs() > cg.MAX_LINE_POINTS:
            raise KitInputError(f"{_obs():,} points (limit {cg.MAX_LINE_POINTS:,}); use a statistic per x value")
        if _obs() == 0:
            raise KitInputError("no observations in the sample")
        data = _cols([x, y])
        cmds = {"put": fr.put, "lines": lines}
    return {"recipe": recipe, "args": o, "var_info": info, "meta": meta, "source": "data",
            "series": [{"var": y, "label": info[y]["label"] or y, "level": None, "obs": list(range(1, len(data) + 1)),
                        "pts": data}], "commands": [cmds]}


def op_spike(worker, o: dict) -> dict:
    return _xy_simple(worker, o, "spike")


def op_step(worker, o: dict) -> dict:
    if o["source"] == "data":
        return _xy_simple(worker, o, "step")
    if _mx("`: char _dta[_dta]'") != "st":
        raise KitInputError("the data are not stset: run stset first (Kaplan-Meier needs survival-time data)")
    if _mx("`: char _dta[st_wv]'"):
        raise KitInputError("weighted survival data (stset with weights) are not supported by this chart; use sts "
                            "graph and stata_graph_view")
    over, cond, level = o.get("over"), o.get("if_"), o["level"]
    info, meta = _info(worker, o, [over] if over else [])
    meta["st"] = {"time": _mx("`: char _dta[st_bt]'"), "failure": _mx("`: char _dta[st_bd]'"),
                  "id": _mx("`: char _dta[st_id]'")}
    with Guarded(worker), Frame(worker, ["_t", "_t0", "_d"] + ([over] if over else []), _and("_st == 1", cond)) as fr:
        lines = [f"drop if missing({over})"] if over else []
        lines += ["rename (_t _t0 _d) (__t __t0 __d)", "stset __t, failure(__d) time0(__t0)"]
        _run(worker, lines, "set the survival data")
        levs = _levels_max(worker, over, None, cg.MAX_SERIES, "survival curves can be drawn") if over else [None]
        groups = []
        for lv in levs:
            c = [f"count{' if ' + over + ' == ' + str(lv) if over else ''}",
                 f"count if __d == 1{' & ' + over + ' == ' + str(lv) if over else ''}"]
            _run(worker, c[:1], "count")
            n = _rnum("N")
            _run(worker, c[1:], "count")
            groups.append({"level": lv, "label": _level_label(over, lv) if over else "S(t)", "n": n,
                           "events": _rnum("N")})
            lines += c
        L = [f"sts generate __s = s __lb = lb(s) __ub = ub(s){', by(' + over + ')' if over else ''} level({_lit(level)})",
             f"bysort {over + ' ' if over else ''}__t: keep if _n == 1"]
        _run(worker, L, "compute the Kaplan-Meier estimate")
        n0 = _obs()
        G = len(levs)
        L2 = [f"set obs {n0 + G}"]
        if over:
            L2 += [f"replace {over} = {lv} in {n0 + j}" for j, lv in enumerate(levs, 1)]
        L2 += [f"replace __t = 0 in {n0 + 1}/{n0 + G}", f"replace __s = 1 in {n0 + 1}/{n0 + G}",
               f"sort {over + ' ' if over else ''}__t"]
        _run(worker, L2, "add the origin")
        lines += L + L2
        data = _cols(["__t", "__s", "__lb", "__ub"] + ([over] if over else []))
        cmds = {"put": fr.put, "lines": lines}
    series = []
    for g in groups:
        sel = [(j + 1, r) for j, r in enumerate(data) if g["level"] is None or r[4] == g["level"]]
        if len(sel) > cg.MAX_LINE_POINTS:
            raise KitInputError(f"{len(sel):,} distinct times (limit {cg.MAX_LINE_POINTS:,})")
        series.append({**g, "obs": [j for j, _ in sel], "pts": [[r[0], r[1]] for _, r in sel],
                       "band": [[r[0], r[2], r[3]] for _, r in sel]})
    return {"recipe": "step", "args": o, "var_info": info, "meta": meta, "source": "km", "series": series,
            "level": level, "commands": [cmds]}


# ---------------------------------------------------------------------------- heatmap ----
def op_heatmap(worker, o: dict) -> dict:
    cond = o.get("if_")
    if o["source"] == "correlation":
        info, meta = _info(worker, o, o["y"])
        with Guarded(worker), Frame(worker, o["y"], cond) as fr:
            lines = [f"correlate {' '.join(o['y'])}"]
            _run(worker, lines, "compute the correlations")
            C = _matrix("r(C)")
            n = _rnum("N")
            cmds = {"put": fr.put, "lines": lines}
        return {"recipe": "heatmap", "args": o, "var_info": info, "meta": meta, "source": "correlation",
                "rows": o["y"], "cols": o["y"], "cells": C["values"], "n": n, "commands": [cmds]}
    rv, cv, stat = o["rows"], o["cols"], o["stat"]
    ys = list(o.get("y") or [])
    info, meta = _info(worker, o, ys, [rv, cv])
    with Guarded(worker), Frame(worker, [rv, cv] + ys, cond) as fr:
        lines = [f"drop if missing({rv}, {cv})"]
        if stat == "mean":
            lines += [f"collapse (mean) __v = {ys[0]} (count) __n = {ys[0]}, by({rv} {cv})", f"fillin {rv} {cv}",
                      "replace __n = 0 if _fillin"]
        else:
            lines += ["generate byte __one = 1", f"collapse (count) __n = __one, by({rv} {cv})", f"fillin {rv} {cv}",
                      "replace __n = 0 if _fillin", "generate double __v = __n"]
            by = {"row_pct": f"bysort {rv}: ", "col_pct": f"bysort {cv}: ", "cell_pct": ""}.get(stat)
            if by is not None:
                lines += [f"{by}egen double __t = total(__n)", "replace __v = 100*__n/__t"]
        lines += ["drop _fillin", f"sort {rv} {cv}"]
        _run(worker, lines, "compute the cells")
        data = _cols([rv, cv, "__v", "__n"])
        lab = _cols([rv, cv], labels=True)
        cmds = {"put": fr.put, "lines": lines}
    rkeys = list(dict.fromkeys(r[0] for r in data))
    ckeys = list(dict.fromkeys(r[1] for r in data))
    if len(rkeys) > cg.MAX_HEAT or len(ckeys) > cg.MAX_HEAT:
        raise KitInputError(f"{len(rkeys)} x {len(ckeys)} categories (limit {cg.MAX_HEAT} x {cg.MAX_HEAT})")
    rlab = {r[0]: _cat_text(l[0]) for r, l in zip(data, lab)}
    clab = {r[1]: _cat_text(l[1]) for r, l in zip(data, lab)}
    ckeys = sorted(ckeys, key=lambda k: (isinstance(k, str), k))
    cells = [[None] * len(ckeys) for _ in rkeys]
    ns = [[0] * len(ckeys) for _ in rkeys]
    obs = [[None] * len(ckeys) for _ in rkeys]
    ri, ci = {k: i for i, k in enumerate(rkeys)}, {k: i for i, k in enumerate(ckeys)}
    for j, r in enumerate(data):
        cells[ri[r[0]]][ci[r[1]]] = r[2]
        ns[ri[r[0]]][ci[r[1]]] = r[3]
        obs[ri[r[0]]][ci[r[1]]] = j + 1
    return {"recipe": "heatmap", "args": o, "var_info": info, "meta": meta, "source": "table", "stat": stat,
            "rows": [{"key": _cat_text(k), "label": rlab[k]} for k in rkeys],
            "cols": [{"key": _cat_text(k), "label": clab[k]} for k in ckeys],
            "cells": cells, "ns": ns, "obs": obs, "commands": [cmds]}


# -------------------------------------------------------------------------------- pie ----
def op_pie(worker, o: dict) -> dict:
    over, cond = o["over"], o.get("if_")
    ys = list(o.get("y") or [])
    info, meta = _info(worker, o, ys, [over])
    with Guarded(worker), Frame(worker, [over] + ys, cond) as fr:
        lines = [f"drop if missing({over})"]
        if ys:
            lines += [f"collapse (sum) __v = {ys[0]} (count) __n = {ys[0]}, by({over})"]
        else:
            lines += ["generate byte __one = 1", f"collapse (sum) __v = __one, by({over})", "generate double __n = __v"]
        lines += ["egen double __tot = total(__v)", "generate double __pct = 100*__v/__tot"]
        _run(worker, lines, "compute the shares")
        if _obs() > cg.MAX_PIE:
            raise KitInputError(f"{over} has {_obs()} categories (limit {cg.MAX_PIE} slices); use a bar chart")
        data = _cols([over, "__v", "__n", "__pct"])
        lab = _cols([over], labels=True)
        cmds = {"put": fr.put, "lines": lines}
    if any(r[1] is not None and r[1] < 0 for r in data):
        raise KitInputError("a pie chart needs non-negative values (some groups have a negative sum); use a bar chart")
    if not data or not sum(r[1] or 0 for r in data):
        raise KitInputError("nothing to draw (the total is zero)")
    return {"recipe": "pie", "args": o, "var_info": info, "meta": meta,
            "slices": [{"key": _cat_text(r[0]), "label": _cat_text(l[0]), "v": r[1], "n": r[2], "pct": r[3]}
                       for r, l in zip(data, lab)], "commands": [cmds]}


# ------------------------------------------------------------------------------ facets ----
def op_facet(worker, o: dict) -> dict:
    with Guarded(worker):   # levelsof (the panels) leaves r(); the panel recipes hold r() themselves
        return _facet(worker, o)


def _facet(worker, o: dict) -> dict:
    cond = o.get("if_")
    sub = dict(o.get("sub") or {})
    of = o["of"]
    panels = []
    if of == "matrix":
        ys = o["y"]
        info, meta = _info(worker, o, ys)
        allc = _and(" & ".join(f"{v} < ." for v in ys), cond)   # listwise (restricted if: no function calls)
        for i in range(1, len(ys)):
            for j in range(i):
                po = {"kind": "scatter", "y": [ys[i]], "x": ys[j], "over": None, "fit": None,
                      "max_points": o["max_points"], "if_": allc}
                raw = OPS["scatter"](worker, po)
                panels.append({"key": f"{ys[i]}|{ys[j]}", "row": i, "col": j, "label": f"{ys[i]} × {ys[j]}", "raw": raw})
        return {"recipe": "facet", "args": o, "var_info": info, "meta": meta, "panels": panels, "commands": []}
    by = o["by"]
    info, meta = _info(worker, o, [by] + list(sub.get("y") or []) + ([sub["x"]] if sub.get("x") else []))
    levs = _levels_max(worker, by, _and(f"{by} < .", cond), cg.MAX_FACETS, "panels can be drawn")
    common = None
    if of == "histogram" and not sub.get("discrete"):
        pooled = OPS["histogram"](worker, {**sub, "kind": "histogram", "if_": _and(f"{by} < .", cond)})
        common = {"width": pooled["r"]["width"], "start": pooled["r"]["start"], "bins": pooled["r"]["n_x"] or pooled["r"]["bin"]}
        sub = {**sub, "bins": None, "width": common["width"], "start": common["start"]}
    for lv in levs:
        po = {**sub, "kind": of, "if_": _and(cond, f"{by} == {lv}")}
        skipped = None
        try:
            raw = OPS[of](worker, po)
        except FitDataError as e:   # this panel cannot carry the curve: draw its data, say so on the panel
            if not po.get("fit"):
                raise
            few = str(e).startswith("too few observations")
            skipped = {"en": "Too few observations; not fitted" if few else f"Not fitted: {e}",
                       "zh": "观测太少，未拟合" if few else f"未拟合：{e.zh or e}", "why": str(e)}
            raw = OPS[of](worker, {**po, "fit": None})
        panels.append({"key": str(lv), "level": lv, "label": _level_label(by, lv), "raw": raw, "fit_skipped": skipped})
    return {"recipe": "facet", "args": o, "var_info": info, "meta": meta, "panels": panels, "common_bins": common,
            "commands": []}


# ---------------------------------------------------------------- node-and-edge (16th) ----
def _rtable() -> dict:
    t = _matrix("r(table)")
    if t is None:
        raise KitInputError("Stata did not leave a results table (r(table))")
    cols = _mx("`:colfullnames r(table)'").split()
    rows = {k: i for i, k in enumerate(t["rows"])}
    out = {}
    for j, c in enumerate(cols):
        g = (lambda k: t["values"][rows[k]][j] if k in rows else None)
        out[c] = {"b": g("b"), "se": g("se"), "stat": g("z") if "z" in rows else g("t"), "p": g("pvalue"),
                  "ll": g("ll"), "ul": g("ul"), "j": j + 1}
    return out


def _effects_frame(worker, names: list[str] | None, level: float,
                   kinds: tuple[str, ...] = ("direct", "indirect", "total")) -> tuple[list[str], list[dict]]:
    """Direct / indirect / total effects of ``estat teffects`` (r(direct) ... r(V_total)) with their delta-method
    intervals, computed by Stata in a scratch frame (one row per effect column). ``names`` None: every column that
    is not omitted (``o.``), e.g. the indirect effect of a latent variable on an item it has no direct path to."""
    a = (100.0 - level) / 200.0
    rows = []
    for kind in kinds:
        m = _matrix(f"r({kind})")
        if m is None:
            continue
        cn = _mx(f"`:colfullnames r({kind})'").split()
        for j, c in enumerate(cn):
            if (c in names) if names is not None else ("o." not in c and m["values"][0][j] not in (None, 0.0)):
                rows.append((kind, c, j + 1))
    if not rows:
        return [], []
    L = ([f"set obs {len(rows)}"] if _obs() < len(rows) else []) + ["generate str8 __kind = \"\"", "generate str80 __path = \"\"",
         "generate double __b = .", "generate double __se = ."]
    for i, (kind, c, j) in enumerate(rows, 1):
        L += [f'replace __kind = "{kind}" in {i}', f'replace __path = "{c}" in {i}',
              f"replace __b = el(r({kind}), 1, {j}) in {i}", f"replace __se = sqrt(el(r(V_{kind}), {j}, {j})) in {i}"]
    L += ["generate double __z = __b/__se", "generate double __p = 2*normal(-abs(__z))",
          f"generate double __lo = __b - invnormal(1 - {_lit(a)})*__se",
          f"generate double __hi = __b + invnormal(1 - {_lit(a)})*__se"]
    _run(worker, L, "compute the effects")
    vals = _cols(["__b", "__se", "__z", "__p", "__lo", "__hi"], 0, len(rows))
    out = [{"kind": k, "path": c, "obs": i + 1, "b": v[0], "se": v[1], "stat": v[2], "p": v[3], "ll": v[4], "ul": v[5]}
           for i, ((k, c, _), v) in enumerate(zip(rows, vals))]
    return L, out


class Scratch:
    """An empty temporary frame (``frame create`` + ``frame change``), always changed back and dropped."""

    def __init__(self, worker) -> None:
        import uuid

        self.w = worker
        self.name = "__ck_" + uuid.uuid4().hex[:8]

    def __enter__(self):
        self.orig = _mx("`c(frame)'")
        self.type = _mx("`c(type)'")
        self.w.q("set type double")
        self.w.q(f"frame create {self.name}")
        self.w.q(f"frame change {self.name}")
        return self

    def __exit__(self, *exc):
        self.w.run_capture(f"set type {self.type or 'float'}", echo=False, limit=1000)
        self.w.run_capture(f"frame change {self.orig}", echo=False, limit=1000)
        self.w.run_capture(f"capture frame drop {self.name}", echo=False, limit=1000)
        return False


def op_mediation(worker, o: dict) -> dict:
    y, x, meds, ctl, level = o["y"][0], o["x"], o["mediators"], o["controls"], o["level"]
    vars_ = [y, x] + meds + ctl
    info, meta = _info(worker, o, vars_)
    cs = (" " + " ".join(ctl)) if ctl else ""
    eqs = [f"({m} <- {x}{cs})" for m in meds] + [f"({y} <- {' '.join(meds)} {x}{cs})"]
    cond = _and(f"!missing({', '.join(vars_)})", o.get("if_"))
    groups = []
    with Guarded(worker, estimates=True):
        with Frame(worker, vars_, cond) as fr:
            if _obs() < 10 + 2 * len(vars_):
                raise KitInputError(f"too few complete observations for a mediation model ({_obs()})")
            est = [f"sem {' '.join(eqs)}, nocapslatent level({_lit(level)})", f"sem, level({_lit(level)})"]
            _run(worker, est, "fit the mediation model (sem)")
            model = {"cmd": "sem", "cmdline": est[0], "N": _scalar("e(N)"), "converged": _scalar("e(converged)"),
                     "chi2_ms": _scalar("e(chi2_ms)"), "vce": _mx("`e(vce)'")}
            paths = _rtable()
            groups.append({"put": fr.put, "lines": est})
        with Frame(worker, vars_, cond) as fr:
            names = [f"{m}:{x}" for m in meds] + [f"{y}:{m}" for m in meds] + [f"{y}:{x}"]
            te = ["estat teffects"]
            _run(worker, te, "compute the direct and indirect effects (estat teffects)")
            want = [f"{y}:{x}"] + [f"{y}:{m}" for m in meds] + [f"{m}:{x}" for m in meds]
            L, effects = _effects_frame(worker, want, level)
            lines = te + L
            specific = []
            if len(meds) > 1:
                L2 = ["generate double __sb = .", "generate double __sse = .", "generate double __slo = .",
                      "generate double __shi = ."]
                _run(worker, L2, "prepare")
                for i, m in enumerate(meds, 1):
                    nl = [f"nlcom (_b[{m}:{x}]*_b[{y}:{m}]), level({_lit(level)})",
                          f"replace __sb = el(r(table), 1, 1) in {i}", f"replace __sse = el(r(table), 2, 1) in {i}",
                          f"replace __slo = el(r(table), 5, 1) in {i}", f"replace __shi = el(r(table), 6, 1) in {i}"]
                    _run(worker, nl[:1], f"compute the indirect effect through {m}")
                    p = _matrix("r(table)")
                    _run(worker, nl[1:], "store")
                    specific.append({"mediator": m, "obs": i, "b": p["values"][0][0], "se": p["values"][1][0],
                                     "stat": p["values"][2][0], "p": p["values"][3][0], "ll": p["values"][4][0],
                                     "ul": p["values"][5][0]})
                    L2 += nl
                lines += L2
            groups.append({"put": fr.put, "lines": lines})
    for k in names:
        if k not in paths:
            raise KitInputError(f"sem did not estimate the path {k}")
    return {"recipe": "mediation", "args": o, "var_info": info, "meta": meta, "model": model, "paths": paths,
            "effects": effects, "specific": specific, "commands": groups}


def op_path(worker, o: dict) -> dict:
    meta = data_meta(worker)
    est, level, std = o["estimates"], o["level"], o["standardized"]
    with Guarded(worker, estimates=True):
        if est != ".":
            r = worker.run_capture(f"quietly estimates restore {est}", echo=False, limit=4000)
            if r["rc"]:
                raise KitInputError(f"no stored estimates named {est} (estimates store {est} first); the panel never "
                                    "fits a model")
        cmd = _mx("`e(cmd)'")
        if cmd not in ("sem", "gsem"):
            raise KitInputError(f"{est if est != '.' else 'the active estimates'} is {cmd or 'empty'}, not a sem / gsem "
                                "result; fit the model with sem (or gsem) and estimates store it")
        if std and cmd == "gsem":
            raise KitInputError("standardized coefficients are not available for gsem (Stata's gsem has no "
                                "standardized option); draw the unstandardized paths")
        rep = f"{cmd}, level({_lit(level)})" + (" standardized" if std else "")
        _run(worker, [rep], "replay the model")
        coefs = _rtable()
        model = {"cmd": cmd, "cmdline": _mx("`e(cmdline)'"), "N": _scalar("e(N)"), "estimates_name": est,
                 "vce": _mx("`e(vce)'"), "replay": rep}
        if cmd == "sem":
            model["chi2_ms"], model["df_ms"], model["p_ms"] = _scalar("e(chi2_ms)"), _scalar("e(df_ms)"), _scalar("e(p_ms)")
        names = set()
        for c in coefs:
            if c.startswith("/"):
                continue
            eq, _, term = c.partition(":")
            if eq and term and term != "_cons":
                names.update([eq, term])
        observed = {}
        for n in sorted(names):
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", n):
                rr = worker.run_capture(f"capture confirm variable {n}, exact", echo=False, limit=500)
                observed[n] = not rr["rc"] and _mx("`=_rc'") == "0"
        effects, eff_lines = [], []
        if cmd == "sem":
            te = "estat teffects" + (", standardized" if std else "")
            r = worker.run_capture(f"quietly {te}", echo=False, limit=4000)
            if not r["rc"]:
                with Scratch(worker):
                    L, effects = _effects_frame(worker, None, level, ("indirect",))
                eff_lines = [te] + L
        labels = {n: (_mx(f"`:variable label {n}'") if observed.get(n) else "") for n in names}
    return {"recipe": "path", "args": o, "meta": meta, "var_info": {}, "model": model, "coefs": coefs,
            "observed": observed, "labels": labels, "effects": effects, "effect_lines": eff_lines, "commands": []}


def op_network(worker, o: dict) -> dict:
    f, t, w, cond = o["from"], o["to"], o.get("weight"), o.get("if_")
    info, meta = _info(worker, o, [w] if w else [], [f, t])
    if info[f]["is_string"] != info[t]["is_string"]:
        raise KitInputError(f"{f} and {t} must both be string or both numeric node identifiers")
    is_str = info[f]["is_string"]
    keep = _and(f"!missing({f})", f"!missing({t})", f"!missing({w})" if w else None, cond)
    vars_ = [f, t] + ([w] if w else [])
    wv = w or "__one"
    prep = [f"count if {f} == {t}", f"drop if {f} == {t}", "generate byte __one = 1"]
    if not o["directed"]:
        prep += [f"generate {'str244 ' if is_str else 'double '}__a = cond({f} <= {t}, {f}, {t})",
                 f"generate {'str244 ' if is_str else 'double '}__b = cond({f} <= {t}, {t}, {f})",
                 f"replace {f} = __a", f"replace {t} = __b", "drop __a __b"]
    prep += [f"collapse (sum) __w = {wv} (count) __k = __one, by({f} {t})", f"sort {f} {t}"]
    groups = []
    with Guarded(worker):
        with Frame(worker, vars_, keep) as fr:
            _run(worker, prep[:1], "count self-ties")
            loops = int(_rnum("N") or 0)
            _run(worker, prep[1:], "build the edge list")
            if _obs() > cg.MAX_NET_EDGES:
                raise KitInputError(f"{_obs():,} distinct ties (limit {cg.MAX_NET_EDGES:,}); restrict the sample with if_")
            if _obs() == 0:
                raise KitInputError("no ties in the sample")
            edges = _cols([f, t, "__w", "__k"])
            groups.append({"put": fr.put, "lines": prep})
        with Frame(worker, vars_, keep) as fr:
            nodes_l = prep[1:] + ["expand 2", f"bysort {f} {t}: generate byte __end = _n",
                                  f"generate {'str244 ' if is_str else 'double '}__node = cond(__end == 1, {f}, {t})",
                                  "generate double __out = __end == 1", "generate double __in = __end == 2",
                                  "collapse (sum) __out __in __sw = __w, by(__node)",
                                  "generate double __deg = __out + __in", "sort __node"]
            _run(worker, nodes_l, "compute the degrees")
            if _obs() > cg.MAX_NET_NODES:
                raise KitInputError(f"{_obs():,} nodes (limit {cg.MAX_NET_NODES:,}); restrict the sample with if_")
            nodes = _cols(["__node", "__deg", "__out", "__in", "__sw"])
            groups.append({"put": fr.put, "lines": nodes_l})
    vl = None if is_str else _mx(f"`:value label {f}'")
    nodes_out = []
    for i, r in enumerate(nodes):
        key = _cat_text(r[0])
        lab = key
        if vl and isinstance(r[0], float) and r[0].is_integer():
            lab = _mx(f"`:label {vl} {int(r[0])}'") or key
        nodes_out.append({"id": key, "label": lab, "obs": i + 1, "degree": r[1], "out": r[2], "in": r[3],
                          "strength": r[4]})
    return {"recipe": "network", "args": o, "var_info": info, "meta": meta, "loops": loops,
            "edges": [{"from": _cat_text(e[0]), "to": _cat_text(e[1]), "w": e[2], "k": e[3], "obs": i + 1}
                      for i, e in enumerate(edges)],
            "nodes": nodes_out, "commands": groups}


OPS_B = {"box": op_box, "band": op_band, "area": op_area, "spike": op_spike, "step": op_step, "heatmap": op_heatmap,
         "pie": op_pie, "facet": op_facet, "mediation": op_mediation, "path": op_path, "network": op_network}
OPS.update(OPS_B)

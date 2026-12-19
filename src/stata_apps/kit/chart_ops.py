"""Chart Kit recipes inside the Stata worker (``op_kit`` with ``recipe="chart"``): read-only, fixed code templates.

Every number a chart shows is computed here by Stata -- histogram bins (``twoway__histogram_gen``, what
``histogram`` itself uses), kernel densities (``kdensity, nograph generate()``), group statistics
(``collapse``), fitted curves and their confidence bands (``regress`` + ``predict``, ``mkspline``, ``lpoly``,
``lowess``), the turning point of a quadratic fit and its delta-method interval (``nlcom``). The frontend only
draws (no smoothing, no binning, no statistics).

Read-only guarantee (tests/test_chartkit.py asserts it): each recipe copies the variables it needs into a
temporary frame (``frame put``) and runs there; the user's frame, data, sort order and "data changed" flag are
not touched (nor ``c(type)``, set to double while a recipe runs). r() is held (``_return hold``) and, for fits, e() is held as a copy (``_estimates hold, copy``);
the scatter sample uses a fixed seed and puts ``c(rngstate)`` back. The temporary frame is dropped afterwards.

Each recipe records its Stata lines (``commands``): the frame-put line (``{F}`` = frame name) and the lines run
inside the frame, verbatim. The paper-figure do-file (:mod:`.chart_dofile`) replays exactly these lines in a
fresh Stata and asserts every number.
"""

from __future__ import annotations

import re
import uuid

from ..inspect_ops import _mx
from . import chart_guard as cg
from .guard import KitInputError, check_if
from .ops import Guarded, _matrix, _num, _scalar, _var_info, data_meta


def _lit(x: float) -> str:
    """Exact Stata numeric literal of a double (round-trips)."""
    return repr(float(x))


class Frame:
    """``frame put <vars> if <cond>, into(__ck_<tag>)`` + ``frame change``; always changed back and dropped."""

    def __init__(self, worker, vars_: list[str], cond: str | None) -> None:
        self.w = worker
        self.name = "__ck_" + uuid.uuid4().hex[:8]
        self.put = f"frame put {' '.join(vars_)}{' if ' + cond if cond else ''}, into({{F}})"
        self.orig = None

    def __enter__(self):
        self.orig = _mx("`c(frame)'")
        self.type = _mx("`c(type)'")
        # generate() of twoway__histogram_gen / kdensity / lpoly / lowess makes the default storage type (float):
        # double keeps the full precision of Stata's numbers (the do-file sets it too). Put back on exit.
        self.w.q("set type double")
        self.w.q(self.put.replace("{F}", self.name))
        try:
            self.w.q(f"frame change {self.name}")
        except Exception:
            self.w.run_capture(f"capture frame drop {self.name}", echo=False, limit=1000)
            raise
        return self

    def __exit__(self, *exc):
        self.w.run_capture(f"set type {self.type or 'float'}", echo=False, limit=1000)
        self.w.run_capture(f"frame change {self.orig}", echo=False, limit=1000)
        self.w.run_capture(f"capture frame drop {self.name}", echo=False, limit=1000)
        return False


def _run(worker, lines: list[str], what: str) -> None:
    for ln in lines:
        r = worker.run_capture(f"quietly {ln}", echo=False, limit=6000)
        if r["rc"]:
            raise KitInputError(f"Stata could not {what} r({r['rc']}): {r['error']} [{ln}]")


def _obs() -> int:
    from sfi import Data  # type: ignore[import-not-found]

    return int(Data.getObsTotal())


def _cols(vars_: list[str], start: int = 0, stop: int | None = None, *, labels: bool = False) -> list[list]:
    """Rows [start, stop) of ``vars_`` in the current (temporary) frame; Stata missing -> None."""
    from sfi import Data  # type: ignore[import-not-found]

    stop = _obs() if stop is None else min(stop, _obs())
    if stop <= start:
        return []
    rows = Data.get(vars_, list(range(start, stop)), valuelabel=labels)
    if rows and not isinstance(rows[0], list):
        rows = [[v] for v in rows]
    return [[v if isinstance(v, str) else _num(v) for v in r] for r in rows]


def _rnum(name: str) -> float | None:
    return _scalar(f"r({name})")


def _levels(worker, var: str, cond: str | None) -> list[int]:
    """Integer codes of a grouping variable (series), at most four."""
    r = worker.run_capture(f"quietly levelsof {var}{' if ' + cond if cond else ''}", echo=False, limit=4000)
    if r["rc"]:
        raise KitInputError(f"Stata could not list the groups of {var} r({r['rc']}): {r['error']}")
    levs = _mx("`r(levels)'").split()
    if len(levs) > cg.MAX_SERIES:
        raise KitInputError(f"{var} has {len(levs)} groups; at most {cg.MAX_SERIES} series can be drawn (use a bar "
                            "chart for more groups, or build a variable with fewer groups)")
    if not levs:
        raise KitInputError(f"{var} has no non-missing values in the sample")
    out = []
    for v in levs:
        if not re.fullmatch(r"-?\d+", v):
            raise KitInputError(f"{var} must have integer codes to define series (got {v})")
        out.append(int(v))
    return out


def _cat_text(v) -> str:
    if v is None:
        return "."
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _level_label(var: str, lev: int) -> str:
    vl = _mx(f"`:value label {var}'")
    if vl:
        txt = _mx(f"`:label {vl} {lev}'")
        if txt:
            return txt
    return f"{var} = {lev}"


# ------------------------------------------------------------------------------- fits ----
class FitDataError(KitInputError):
    """The data cannot carry a fitted curve (too few observations, x does not vary, no room for spline knots).
    A single chart reports it; a facet panel is drawn without its curve and says so."""


def fit_curve(worker, y: str, x: str, cond: str | None, f: dict) -> dict:
    """Fitted curve of y on x with Stata's confidence band, on the full applicable sample (non-missing y and x
    and the user's condition). Runs in its own temporary frame, inside ``_estimates hold``."""
    m = f["method"]
    a = (100.0 - f.get("level", 95.0)) / 200.0
    fcond = f"!missing({y}, {x})" + (f" & ({cond})" if cond else "")
    out: dict = {"method": m, "level": f.get("level"), "params": {}, "model": None, "turning_point": None}
    with Guarded(worker, estimates=True), Frame(worker, [y, x], fcond) as fr:
        n0 = _obs()
        if n0 < 5:
            raise FitDataError(f"too few observations for a fitted curve ({n0})", f"观测太少，不能拟合曲线（{n0} 个）")
        if m == "lowess" and n0 > cg.MAX_LOWESS_N:
            raise KitInputError(f"lowess on {n0:,} observations is too slow here (limit {cg.MAX_LOWESS_N:,}); use "
                                "fit lpoly (local polynomial) instead")
        lines = [f"summarize {x}"]
        _run(worker, lines, "summarize x")
        mn, mx = _rnum("min"), _rnum("max")
        if mn is None or mx is None or not mx > mn:
            raise FitDataError(f"{x} does not vary in the sample; no curve can be fitted", f"{x} 在样本里没有变化，不能拟合曲线")
        out["x_range"] = [mn, mx]
        n = int(f.get("n") or 100)
        if m in ("linear", "quadratic", "spline"):
            grid = [f"recast double {x}", f"set obs {n0 + n}", f"generate byte __grid = _n > {n0}",
                    f"replace {x} = {_lit(mn)} + (_n - {n0} - 1)*({_lit(mx)} - {_lit(mn)})/{n - 1} if __grid"]
            _run(worker, grid, "build the evaluation grid")
            lines += grid
            if m == "linear":
                est = [f"regress {y} {x} if !__grid"]
            elif m == "quadratic":
                est = [f"regress {y} c.{x}##c.{x} if !__grid"]
            else:
                k = int(f.get("knots") or 4)
                first = f"mkspline __s = {x} if !__grid, cubic nknots({k})"
                _run(worker, [first], "place the spline knots")
                km = _matrix("r(knots)")
                knots = [v for v in (km["values"][0] if km else []) if v is not None]
                if len(knots) < 3:
                    raise FitDataError("Stata could not place the spline knots (too few distinct values of x)",
                                       "x 的不同取值太少，Stata 放不下样条节点")
                out["params"]["knots"] = knots
                rest = ["drop __s*", f"mkspline __s = {x}, cubic knots({' '.join(_lit(v) for v in knots)})"]
                _run(worker, rest, "build the spline basis")
                lines += [first] + rest
                est = [f"regress {y} __s* if !__grid"]
            _run(worker, est, "fit the curve")
            lines += est
            model = {"cmd": "regress", "cmdline": est[0], "N": _scalar("e(N)"), "r2": _scalar("e(r2)"),
                     "df_r": _scalar("e(df_r)"), "rtable": None}
            from sfi import Matrix  # type: ignore[import-not-found]

            names = _mx("`:colfullnames e(b)'").split()
            b = [_num(v) for v in Matrix.get("e(b)")[0]]
            V = Matrix.get("e(V)")
            model["coefs"] = [{"term": t, "b": b[i], "var": _num(V[i][i])} for i, t in enumerate(names)]
            rt = _matrix("r(table)")
            if rt is not None:
                model["rtable"] = {"rows": rt["rows"], "cols": _mx("`:colfullnames r(table)'").split(),
                                   "values": rt["values"]}
            out["model"] = model
            pred = [f"predict double __f if __grid, xb", f"predict double __se if __grid, stdp",
                    f"generate double __lo = __f - invttail(e(df_r), {_lit(a)})*__se if __grid",
                    f"generate double __hi = __f + invttail(e(df_r), {_lit(a)})*__se if __grid"]
            _run(worker, pred, "predict the fitted values")
            lines += pred
            if m == "quadratic":
                nl = f"nlcom (turning_point: -_b[{x}]/(2*_b[c.{x}#c.{x}]))"
                r = worker.run_capture(f"quietly {nl}", echo=False, limit=4000)
                if not r["rc"]:
                    t = _matrix("r(table)")
                    rows = {k: i for i, k in enumerate(t["rows"])} if t else {}
                    g = (lambda k: t["values"][rows[k]][0] if k in rows else None)
                    out["turning_point"] = {"b": g("b"), "se": g("se"), "stat": g("z"), "p": g("pvalue"),
                                            "ll": g("ll"), "ul": g("ul"), "crit": g("crit"), "dist": "z",
                                            "expr": f"-_b[{x}]/(2*_b[c.{x}#c.{x}])", "cmd": nl}
                    lines.append(nl)
                else:
                    out["turning_point"] = {"error": r["error"] or f"r({r['rc']})", "cmd": nl}
            out["points"] = _cols([x, "__f", "__lo", "__hi"], n0, n0 + n)
            out["obs"] = list(range(n0 + 1, n0 + n + 1))
            out["n_obs"] = model["N"]
        elif m == "lpoly":
            if n0 < n:
                grow = [f"set obs {n}"]
                _run(worker, grow, "extend the frame")
                lines += grow
            bw = f" bwidth({_lit(f['bwidth'])})" if f.get("bwidth") else ""
            lp = [f"lpoly {y} {x}, nograph generate(__at __s) se(__se) n({n}) degree({f['degree']}) "
                  f"kernel({f['kernel']}){bw}"]
            _run(worker, lp, "fit the local polynomial")
            out["params"] = {"bwidth": _rnum("bwidth"), "pwidth": _rnum("pwidth"), "degree": _rnum("degree"),
                             "kernel": _mx("`r(kernel)'"), "n": _rnum("ngrid")}
            out["n_obs"] = _rnum("N")
            band = [f"generate double __lo = __s - invnormal(1 - {_lit(a)})*__se",
                    f"generate double __hi = __s + invnormal(1 - {_lit(a)})*__se"]
            _run(worker, band, "compute the band")
            lines += lp + band
            rows_ = _cols(["__at", "__s", "__lo", "__hi"], 0, n)
            out["obs"] = [j + 1 for j, r in enumerate(rows_) if r[0] is not None]
            out["points"] = [r for r in rows_ if r[0] is not None]
        else:  # lowess
            lw = [f"lowess {y} {x}, generate(__lw) nograph bwidth({_lit(f['bwidth'])})", f"sort {x}, stable"]
            _run(worker, lw, "compute lowess")
            lines += lw
            out["params"] = {"bwidth": f["bwidth"]}
            out["n_obs"] = n0
            pts, obs, last = [], [], None
            for j, (xv, yv) in enumerate(_cols([x, "__lw"])):
                if xv is None or yv is None or xv == last:
                    continue
                pts.append([xv, yv, None, None])
                obs.append(j + 1)
                last = xv
            out["obs"] = obs
            if len(pts) > cg.MAX_LINE_POINTS:
                raise KitInputError(f"lowess gives {len(pts):,} distinct x values (limit {cg.MAX_LINE_POINTS:,}); use "
                                    "fit lpoly instead")
            out["points"] = pts
        out["commands"] = {"put": fr.put, "lines": lines}
    return out


# ---------------------------------------------------------------------------- recipes ----
def _base(worker, o: dict) -> tuple[dict, dict]:
    cond, cvars = check_if(o.get("if_"))
    numeric = [v for v in (o.get("y") or [])] + ([o["x"]] if o.get("x") else [])
    info = _var_info(numeric)
    if o.get("over"):
        info.update(_var_info([o["over"]], numeric=o["kind"] not in ("bar", "point_interval")))
    _var_info(cvars, numeric=False)
    return info, data_meta(worker)


def op_histogram(worker, o: dict) -> dict:
    info, meta = _base(worker, o)
    y = o["y"][0]
    cond = o.get("if_")
    with Guarded(worker), Frame(worker, [y], f"!missing({y})" + (f" & ({cond})" if cond else "")) as fr:
        if _obs() == 0:
            raise KitInputError(f"{y} has no non-missing values in the sample")
        opts = []
        if o.get("bins"):
            opts.append(f"bin({o['bins']})")
        if o.get("width"):
            opts.append(f"width({_lit(o['width'])})")
        if o.get("start") is not None:
            opts.append(f"start({_lit(o['start'])})")
        opts.append(o["scale"])
        if o.get("discrete"):
            opts.append("discrete")
        lines = [f"twoway__histogram_gen {y}, gen(__h __m) {' '.join(opts)}"]
        _run(worker, lines, "compute the histogram")
        r = {k: _rnum(k) for k in ("bin", "n_x", "width", "start", "min", "max", "N", "area")}
        r["type"] = _mx("`r(type)'")
        nb = int(r["n_x"] or r["bin"] or 0)
        edges = [f"generate double __x0 = __m - {_lit(r['width'])}/2 in 1/{nb}",
                 f"generate double __x1 = __m + {_lit(r['width'])}/2 in 1/{nb}"]
        _run(worker, edges, "compute the bin edges")
        lines += edges
        bars = _cols(["__m", "__h", "__x0", "__x1"], 0, nb)
        # with start() Stata lists the non-empty bins and then one anchor row (start, missing height): drop it
        while bars and bars[-1][1] is None:
            bars.pop()
        if any(b[1] is None for b in bars):
            raise KitInputError("Stata returned an unexpected histogram layout (missing heights inside the bins)")
        normal = None
        if o.get("normal"):
            nl = [f"summarize {y}"]
            _run(worker, nl, "summarize")
            mean, sd, n = _rnum("mean"), _rnum("sd"), _rnum("N")
            factor = {"density": "1", "fraction": _lit(r["width"]),
                      "frequency": f"{_lit(r['width'])}*{_lit(n)}", "percent": f"100*{_lit(r['width'])}"}[o["scale"]]
            if _obs() < 100:
                nl.append("set obs 100")
            nl += [f"generate double __nx = {_lit(r['min'])} + (_n - 1)*({_lit(r['max'])} - {_lit(r['min'])})/99 in 1/100",
                   f"generate double __ny = normalden(__nx, {_lit(mean)}, {_lit(sd)})*{factor} in 1/100"]
            _run(worker, nl[1:], "compute the normal curve")
            lines += nl
            normal = {"mean": mean, "sd": sd, "pts": _cols(["__nx", "__ny"], 0, 100)}
        cmds = {"put": fr.put, "lines": lines}
    return {"recipe": "histogram", "args": o, "var_info": info, "meta": meta, "r": r, "bars": bars,
            "normal": normal, "commands": [cmds]}


def op_density(worker, o: dict) -> dict:
    info, meta = _base(worker, o)
    cond = o.get("if_")
    over = o.get("over")
    vars_ = list(o["y"]) + ([over] if over else [])
    series_out = []
    with Guarded(worker), Frame(worker, vars_, cond) as fr:
        lines: list[str] = []
        if over:
            levs = _levels(worker, over, f"!missing({o['y'][0]})")
            series = [(o["y"][0], f"{over} == {lv}", _level_label(over, lv), lv) for lv in levs]
        else:
            series = [(v, None, info[v]["label"] or v, None) for v in o["y"]]
        bw = f" bwidth({_lit(o['bwidth'])})" if o.get("bwidth") else ""
        for i, (v, c, lab, lv) in enumerate(series):
            ifc = f" if {c}" if c else ""
            kd = [f"kdensity {v}{ifc}, nograph generate(__at{i} __d{i}) n({o['n']}) kernel({o['kernel']}){bw}"]
            _run(worker, kd, f"compute the kernel density of {v}")
            par = {"bwidth": _rnum("bwidth"), "n": _rnum("n"), "kernel": _mx("`r(kernel)'"), "scale": _rnum("scale")}
            sm = [f"summarize {v}{ifc}"]
            _run(worker, sm, "summarize")
            par.update(N=_rnum("N"), mean=_rnum("mean"), sd=_rnum("sd"))
            cols = [f"__at{i}", f"__d{i}"]
            if o.get("normal"):
                nd = [f"generate double __nd{i} = normalden(__at{i}, r(mean), r(sd))"]
                _run(worker, nd, "compute the normal density")
                sm += nd
                cols.append(f"__nd{i}")
            lines += kd + sm
            rows_ = _cols(cols, 0, int(par["n"] or o["n"]))
            series_out.append({"var": v, "level": lv, "label": lab, "params": par,
                               "pts": [r for r in rows_ if r[0] is not None],
                               "obs": [j + 1 for j, r in enumerate(rows_) if r[0] is not None]})
        cmds = {"put": fr.put, "lines": lines}
    return {"recipe": "density", "args": o, "var_info": info, "meta": meta, "series": series_out, "commands": [cmds]}


def _collapse(worker, o: dict, *, stat: str, ci: bool, level: float) -> dict:
    """Group statistics with ``collapse`` (bar charts and means with intervals). The interval of a mean is
    mean +- invttail(n - 1, a) * se(mean), i.e. what ``ci means`` reports."""
    info, meta = _base(worker, o)
    over = o.get("over")
    ys = o["y"]
    a = (100.0 - level) / 200.0
    with Guarded(worker), Frame(worker, ys + ([over] if over else []), o.get("if_")) as fr:
        lines = [f"drop if missing({over})"] if over else []
        parts = [f"({stat}) " + " ".join(f"__v{i}={v}" for i, v in enumerate(ys)),
                 "(count) " + " ".join(f"__n{i}={v}" for i, v in enumerate(ys))]
        if ci:
            parts.append("(semean) " + " ".join(f"__s{i}={v}" for i, v in enumerate(ys)))
        lines.append(f"collapse {' '.join(parts)}{', by(' + over + ')' if over else ''}")
        _run(worker, lines, "compute the group statistics")
        if _obs() > cg.MAX_CATEGORIES:
            raise KitInputError(f"{over} has {_obs()} categories (limit {cg.MAX_CATEGORIES})")
        if _obs() == 0:
            raise KitInputError("no observations in the sample")
        cols = []
        for i in range(len(ys)):
            cols += [f"__v{i}", f"__n{i}"]
        if ci:
            civ = []
            for i in range(len(ys)):
                civ += [f"generate double __lo{i} = __v{i} - invttail(__n{i} - 1, {_lit(a)})*__s{i}",
                        f"generate double __hi{i} = __v{i} + invttail(__n{i} - 1, {_lit(a)})*__s{i}"]
                cols += [f"__lo{i}", f"__hi{i}"]
            _run(worker, civ, "compute the intervals")
            lines += civ
        rows = _cols(cols)
        cats = None
        if over:
            keys = [r[0] for r in _cols([over])]
            labs = [r[0] for r in _cols([over], labels=True)]
            cats = [{"key": k, "label": _cat_text(lb)} for k, lb in zip(keys, labs)]
        cmds = {"put": fr.put, "lines": lines}
    series = []
    for i, v in enumerate(ys):
        vals = [{"y": r[i * 2], "n": r[i * 2 + 1],
                 "lo": r[2 * len(ys) + i * 2] if ci else None, "hi": r[2 * len(ys) + i * 2 + 1] if ci else None}
                for r in rows]
        series.append({"var": v, "label": info[v]["label"] or v, "vals": vals})
    return {"args": o, "var_info": info, "meta": meta, "categories": cats, "series": series, "stat": stat,
            "ci": ci, "level": level, "commands": [cmds]}


def op_bar(worker, o: dict) -> dict:
    return {"recipe": "bar", **_collapse(worker, o, stat=o["stat"], ci=o["ci"], level=o["level"])}


def op_line(worker, o: dict) -> dict:
    info, meta = _base(worker, o)
    x, over, stat, cond = o["x"], o.get("over"), o["stat"], o.get("if_")
    with Guarded(worker), Frame(worker, list(o["y"]) + [x] + ([over] if over else []), cond) as fr:
        if over:
            levs = _levels(worker, over, f"!missing({o['y'][0]}, {x})")
            series = [(o["y"][0], lv, _level_label(over, lv)) for lv in levs]
        else:
            series = [(v, None, info[v]["label"] or v) for v in o["y"]]
        lines: list[str] = []
        ns = []
        for v, lv, _ in series:
            c = [f"count if !missing({v}, {x})" + (f" & {over} == {lv}" if over else "")]
            _run(worker, c, "count")
            lines += c
            ns.append(_rnum("N"))
        if stat == "none":
            for n_, (v, _, _) in zip(ns, series):
                if (n_ or 0) > cg.MAX_LINE_POINTS:
                    raise KitInputError(f"{v} has {int(n_):,} points (limit {cg.MAX_LINE_POINTS:,} per line); use "
                                        "stat='mean' (one point per x) or a scatter plot")
            srt = [f"sort {over + ' ' if over else ''}{x}, stable"]
            _run(worker, srt, "sort")
            lines += srt
        else:
            col = [f"collapse ({stat}) {' '.join(o['y'])}, by({x}{' ' + over if over else ''})"]
            _run(worker, col, "compute the line values")
            lines += col
        data = _cols(list(o["y"]) + [x] + ([over] if over else []))
        cmds = {"put": fr.put, "lines": lines}
    k = len(o["y"])
    out_series = []
    for si, (v, lv, lab) in enumerate(series):
        yi = o["y"].index(v)
        sel = [(j + 1, r) for j, r in enumerate(data) if r[k] is not None and r[yi] is not None
               and (lv is None or r[k + 1] == lv)]
        if len(sel) > cg.MAX_LINE_POINTS:
            raise KitInputError(f"{len(sel):,} points in one line (limit {cg.MAX_LINE_POINTS:,})")
        out_series.append({"var": v, "level": lv, "label": lab, "n": ns[si], "pts": [[r[k], r[yi]] for _, r in sel],
                           "obs": [j for j, _ in sel]})
    res = {"recipe": "line", "args": o, "var_info": info, "meta": meta, "series": out_series, "commands": [cmds],
           "fit": None}
    if o.get("fit"):
        res["fit"] = fit_curve(worker, o["y"][0], x, cond, o["fit"])
        res["commands"].append(res["fit"]["commands"])
    return res


def op_scatter(worker, o: dict) -> dict:
    info, meta = _base(worker, o)
    y, x, over, cond = o["y"][0], o["x"], o.get("over"), o.get("if_")
    maxp = int(o["max_points"])
    fcond = f"!missing({y}, {x})" + (f" & ({cond})" if cond else "")
    sampled = None
    with Guarded(worker), Frame(worker, [y, x] + ([over] if over else []), fcond) as fr:
        total = _obs()
        if total == 0:
            raise KitInputError("no observations with both variables non-missing")
        lines = [f"correlate {y} {x}"]
        _run(worker, lines, "correlate")
        stats = {"N": _rnum("N"), "rho": _rnum("rho")}
        groups = None
        if over:
            levs = _levels(worker, over, None)
            groups = []
            for lv in levs:
                c = [f"count if {over} == {lv}"]
                _run(worker, c, "count")
                lines += c
                groups.append({"level": lv, "label": _level_label(over, lv), "n": _rnum("N")})
        if total > maxp:
            rng = _mx("`c(rngstate)'")
            smp = [f"set seed {cg.SAMPLE_SEED}", f"sample {maxp}, count"]
            try:
                _run(worker, smp, "draw the display sample")
            finally:
                worker.q(f"set rngstate {rng}")
            lines += smp
            sampled = {"shown": _obs(), "total": total, "method": "random", "seed": cg.SAMPLE_SEED}
            sm = [f"summarize {y}", f"summarize {x}"]  # checksums of the drawn sample (the do-file asserts them)
            _run(worker, sm[:1], "summarize")
            sy = _rnum("sum")
            _run(worker, sm[1:], "summarize")
            sampled["sum_y"], sampled["sum_x"] = sy, _rnum("sum")
        data = _cols([x, y] + ([over] if over else []))
        cmds = {"put": fr.put, "lines": lines}
    res = {"recipe": "scatter", "args": o, "var_info": info, "meta": meta, "points": data, "total": total,
           "stats": stats, "groups": groups, "sampled": sampled, "commands": [cmds], "fit": None}
    if o.get("fit"):
        res["fit"] = fit_curve(worker, y, x, cond, o["fit"])
        res["commands"].append(res["fit"]["commands"])
    return res


def op_point_interval(worker, o: dict) -> dict:
    if o["source"] == "data":
        return {"recipe": "point_interval", "source": "data",
                **_collapse(worker, o, stat="mean", ci=True, level=o["level"])}
    from .ops import op_regression  # read-only: restores stored estimates, never fits a model

    raw = op_regression(worker, {"estimates": o["estimates"], "level": o["level"]})
    return {"recipe": "point_interval", "source": "estimates", "args": o, "reg": raw, "meta": raw["meta"],
            "commands": []}


OPS = {"histogram": op_histogram, "density": op_density, "bar": op_bar, "line": op_line, "scatter": op_scatter,
       "point_interval": op_point_interval}


from . import chart_ops_b  # noqa: E402,F401  (registers the B batch recipes in OPS)


def run(worker, args: dict) -> dict:
    kind = args.get("kind")
    o = cg.validate_chart(kind, {k: v for k, v in args.items() if k not in ("recipe", "kind")})
    return OPS[kind](worker, o)

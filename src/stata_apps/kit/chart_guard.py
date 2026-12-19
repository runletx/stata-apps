"""Argument checks for the Chart Kit recipes (main process, no Stata).

Same rules as :mod:`.guard` (Table Kit): the model / panel only says *what* to draw; every value that ends up in
a Stata command is a checked variable name, a checked restricted ``if``, an enum keyword or a range-checked
number. Unknown kinds, unknown keys and unknown option values are refused before anything runs.
"""

from __future__ import annotations

import math
import re

from .guard import KitInputError, check_if, check_name, check_names

CHART_KINDS = ("line", "scatter", "bar", "histogram", "density", "point_interval",
               # B batch
               "box", "band", "area", "heatmap", "pie", "spike", "step", "facet", "mediation", "path", "network")
FACET_OF = ("scatter", "line", "histogram", "density", "matrix")
MAX_SERIES = 4           # four grayscale styles (DESIGN_SYSTEM: Publication Export)
MAX_CATEGORIES = 40
MAX_LINE_POINTS = 5000   # per series
MAX_SCATTER_POINTS = 20000
SAMPLE_SEED = 20261212   # fixed seed of the scatter sample (the user's RNG state is restored afterwards)
MAX_LOWESS_N = 10000
MAX_MODELS = 4           # coefficient plot: up to four models
KERNELS = ("epanechnikov", "epan2", "biweight", "cosine", "gaussian", "parzen", "rectangle", "triangle")
FITS = ("none", "linear", "quadratic", "spline", "lpoly", "lowess")
STATS_LINE = ("none", "mean", "sum", "median")
STATS_BAR = ("mean", "sum", "count", "median")
HIST_SCALES = ("density", "fraction", "frequency", "percent")
STATS_SPIKE = ("none", "mean", "sum", "count", "median")
STATS_AREA = ("sum", "mean")
HEAT_STATS = ("count", "row_pct", "col_pct", "cell_pct", "mean")
MAX_BOX_GROUPS = 20
MAX_OUTSIDE = 5000       # outside points per box chart
MAX_HEAT = 30            # rows / columns of a heatmap
MAX_HEAT_VARS = 12       # correlation heatmap
MAX_PIE = 12
MAX_FACETS = 9           # 3 x 3
MAX_MATRIX_VARS = 5      # scatter matrix: 5 x 5
MAX_MEDIATORS = 3
MAX_CONTROLS = 6
MAX_NET_NODES = 150
MAX_NET_EDGES = 600
MAX_PATH_NODES = 40
MAX_PATH_EDGES = 80
NO_RERUN: tuple[str, ...] = ()   # the panel may re-fit a mediation diagram (fixed template)
# what the panel may change when it re-fits a mediation diagram: variable roles (checked names, counts), the level and
# the restricted if; the sem command itself is the fixed template in chart_ops_b.op_mediation (no options from outside)
MEDIATION_PATCH = ("y", "x", "mediators", "controls", "level", "if_")
TERM_RE = re.compile(r"^[A-Za-z0-9_.#:/]{1,80}$")

# top-level keys each kind accepts (``kit_data`` patches are checked against the same lists)
CHART_KEYS = {
    "line": ("y", "x", "over", "stat", "fit", "if_"),
    "scatter": ("y", "x", "over", "fit", "max_points", "if_"),
    "bar": ("y", "over", "stat", "ci", "level", "if_"),
    "histogram": ("y", "bins", "width", "start", "scale", "discrete", "normal", "if_"),
    "density": ("y", "over", "kernel", "bwidth", "n", "normal", "if_"),
    "point_interval": ("source", "y", "over", "estimates", "keep", "drop", "cons", "level", "if_"),
    "box": ("y", "over", "if_"),
    "band": ("x", "lo", "hi", "y", "over", "if_"),
    "area": ("y", "x", "over", "stat", "percent", "if_"),
    "spike": ("y", "x", "stat", "if_"),
    "step": ("source", "y", "x", "stat", "over", "level", "if_"),
    "heatmap": ("source", "y", "rows", "cols", "stat", "if_"),
    "pie": ("over", "y", "if_"),
    "mediation": ("y", "x", "mediators", "controls", "level", "if_"),
    "path": ("estimates", "standardized", "level"),
    "network": ("from", "to", "weight", "directed", "if_"),
}
CHART_KEYS["facet"] = ("of", "by", "cols") + tuple(dict.fromkeys(
    k for o in ("scatter", "line", "histogram", "density") for k in CHART_KEYS[o]))
FIT_KEYS = ("method", "knots", "degree", "kernel", "bwidth", "n", "level")


def _num(v, what: str, lo: float, hi: float, *, integer: bool = False, none: bool = True):
    if v is None:
        if none:
            return None
        raise KitInputError(f"{what} is required")
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        raise KitInputError(f"{what} must be a number")
    if integer and float(v) != int(v):
        raise KitInputError(f"{what} must be a whole number")
    if not lo <= float(v) <= hi:
        raise KitInputError(f"{what} must be between {lo:g} and {hi:g}")
    return int(v) if integer else float(v)


def _enum(v, what: str, allowed: tuple, default):
    if v is None:
        return default
    if v not in allowed:
        raise KitInputError(f"{what} must be one of {', '.join(map(str, allowed))} (got {v!r})")
    return v


def _bool(v, what: str, default: bool) -> bool:
    if v is None:
        return default
    if not isinstance(v, bool):
        raise KitInputError(f"{what} must be true or false")
    return v


def check_fit(fit) -> dict | None:
    if fit is None or fit == "none":
        return None
    if isinstance(fit, str):
        fit = {"method": fit}
    if not isinstance(fit, dict):
        raise KitInputError("fit must be a method name or an object {method, ...}")
    bad = sorted(set(fit) - set(FIT_KEYS))
    if bad:
        raise KitInputError(f"unknown fit option(s): {', '.join(bad)}; allowed: {', '.join(FIT_KEYS)}")
    m = _enum(fit.get("method"), "fit.method", FITS, "none")
    if m == "none":
        return None
    out = {"method": m, "level": _num(fit.get("level"), "fit.level", 50, 99.9) or 95.0,
           "n": _num(fit.get("n"), "fit.n (grid points)", 20, 400, integer=True) or 100}
    if m == "spline":
        out["knots"] = _num(fit.get("knots"), "fit.knots", 3, 7, integer=True) or 4
    if m == "lpoly":
        out["degree"] = _num(fit.get("degree"), "fit.degree", 0, 3, integer=True)
        out["degree"] = 1 if out["degree"] is None else out["degree"]
        out["kernel"] = _enum(fit.get("kernel"), "fit.kernel", KERNELS, "epanechnikov")
        out["bwidth"] = _num(fit.get("bwidth"), "fit.bwidth", 1e-12, 1e300)
    if m == "lowess":
        out["bwidth"] = _num(fit.get("bwidth"), "fit.bwidth", 0.01, 1) or 0.8
        out.pop("level", None)  # lowess has no confidence band
    return out


def _ys(v, *, hi: int = MAX_SERIES) -> list[str]:
    if isinstance(v, str):
        v = [v]
    return check_names(v, lo=1, hi=hi)


def validate_chart(kind: str, a: dict) -> dict:
    """Format checks before Stata runs (the worker checks existence and types again). Returns the normalised
    recipe arguments (only known keys, defaults filled in)."""
    if kind not in CHART_KINDS:
        raise KitInputError(f"unknown chart kind {kind!r}; allowed: {', '.join(CHART_KINDS)}")
    if kind == "facet" and isinstance(a.get("sub"), dict):   # already normalised (the worker checks again)
        a = {**{k: v for k, v in a.items() if k != "sub"}, **a["sub"]}
    bad = sorted(k for k in a if k not in CHART_KEYS[kind] and a[k] is not None)
    if bad:
        raise KitInputError(f"{kind}: unknown option(s) {', '.join(bad)}; allowed: {', '.join(CHART_KEYS[kind])}")
    o: dict = {"kind": kind}
    o["if_"] = check_if(a.get("if_"))[0]
    if kind == "line":
        o["y"] = _ys(a.get("y"))
        o["x"] = check_name(a.get("x"))
        o["over"] = check_name(a["over"]) if a.get("over") else None
        o["stat"] = _enum(a.get("stat"), "stat", STATS_LINE, "none")
        o["fit"] = check_fit(a.get("fit"))
        if o["over"] and len(o["y"]) > 1:
            raise KitInputError("line: use either several y variables or one y with `over`, not both")
        if o["fit"] and (len(o["y"]) > 1 or o["over"]):
            raise KitInputError("line: a fitted curve needs exactly one y variable and no `over`")
    elif kind == "scatter":
        o["y"] = _ys(a.get("y"), hi=1)
        o["x"] = check_name(a.get("x"))
        o["over"] = check_name(a["over"]) if a.get("over") else None
        o["fit"] = check_fit(a.get("fit"))
        o["max_points"] = _num(a.get("max_points"), "max_points", 100, MAX_SCATTER_POINTS, integer=True) or \
            MAX_SCATTER_POINTS
        if o["fit"] and o["over"]:
            raise KitInputError("scatter: a fitted curve is drawn for the whole sample; drop `over` to add one")
    elif kind == "bar":
        o["y"] = _ys(a.get("y"))
        o["over"] = check_name(a["over"]) if a.get("over") else None
        o["stat"] = _enum(a.get("stat"), "stat", STATS_BAR, "mean")
        o["ci"] = _bool(a.get("ci"), "ci", False)
        o["level"] = _num(a.get("level"), "level", 50, 99.9) or 95.0
        if o["ci"] and o["stat"] != "mean":
            raise KitInputError("bar: confidence intervals are only available for stat='mean'")
    elif kind == "histogram":
        o["y"] = _ys(a.get("y"), hi=1)
        o["bins"] = _num(a.get("bins"), "bins", 1, 200, integer=True)
        o["width"] = _num(a.get("width"), "width", 1e-300, 1e300)
        o["start"] = _num(a.get("start"), "start", -1e300, 1e300)
        o["scale"] = _enum(a.get("scale"), "scale", HIST_SCALES, "density")
        o["discrete"] = _bool(a.get("discrete"), "discrete", False)
        o["normal"] = _bool(a.get("normal"), "normal", False)
        if o["bins"] is not None and o["width"] is not None:
            raise KitInputError("histogram: give bins or width, not both")
        if o["discrete"] and o["bins"] is not None:
            raise KitInputError("histogram: discrete does not take bins (use width)")
    elif kind == "density":
        o["y"] = _ys(a.get("y"))
        o["over"] = check_name(a["over"]) if a.get("over") else None
        o["kernel"] = _enum(a.get("kernel"), "kernel", KERNELS, "epanechnikov")
        o["bwidth"] = _num(a.get("bwidth"), "bwidth", 1e-300, 1e300)
        o["n"] = _num(a.get("n"), "n (evaluation points)", 10, 512, integer=True) or 100
        o["normal"] = _bool(a.get("normal"), "normal", False)
        if o["over"] and len(o["y"]) > 1:
            raise KitInputError("density: use either several variables or one variable with `over`, not both")
    elif kind in B_KINDS:
        B_KINDS[kind](o, a)
        _distinct_roles(o)
        return o
    else:  # point_interval
        o["source"] = _enum(a.get("source"), "source", ("data", "estimates"), "estimates" if a.get("estimates")
                            or not a.get("y") else "data")
        o["level"] = _num(a.get("level"), "level", 50, 99.9) or 95.0
        if o["source"] == "data":
            o["y"] = _ys(a.get("y"))
            o["over"] = check_name(a["over"]) if a.get("over") else None
            for k in ("estimates", "keep", "drop"):
                if a.get(k):
                    raise KitInputError(f"point_interval source='data' does not take {k}")
        else:
            if a.get("y") or a.get("over"):
                raise KitInputError("point_interval source='estimates' reads stored estimates; it does not take y / "
                                    "over (and never fits a model)")
            if o["if_"]:
                raise KitInputError("point_interval source='estimates' does not take if_ (the sample is the "
                                    "estimation sample of each model)")
            est = a.get("estimates") or ["."]
            if isinstance(est, str):
                est = [est]
            if not isinstance(est, list) or not 1 <= len(est) <= MAX_MODELS:
                raise KitInputError(f"estimates: 1 to {MAX_MODELS} stored estimates names")
            for n in est:
                if n != ".":
                    check_name(n, "estimates")
            if len(set(est)) != len(est):
                raise KitInputError("duplicate estimates names")
            o["estimates"] = est
            for k in ("keep", "drop"):
                v = a.get(k)
                if v is None:
                    o[k] = None
                    continue
                if not isinstance(v, list) or len(v) > 200 or any(not isinstance(t, str) or not TERM_RE.fullmatch(t)
                                                                   for t in v):
                    raise KitInputError(f"{k}: a list of coefficient names (e.g. size, 1.soe, c.size#c.size)")
                o[k] = v
            o["cons"] = _bool(a.get("cons"), "cons", False)
    _distinct_roles(o)
    return o


# one variable in two roles (value and group, x and y, ...) is refused here with a plain message, before
# Stata runs (it used to reach Stata: collapse ... by(soe) of soe -> r(198) "failed to setup collapse problem").
ROLE_NAMES = {"y": ("the variable", "变量"), "x": ("the x variable", "横轴变量"), "over": ("the group", "分组"),
              "by": ("the panel variable", "分面变量"), "lo": ("the lower edge", "下沿"), "hi": ("the upper edge", "上沿"),
              "rows": ("the rows", "行变量"), "cols": ("the columns", "列变量"), "from": ("from", "起点变量"),
              "to": ("to", "终点变量"), "weight": ("the weight", "权重变量")}


def _distinct_roles(o: dict) -> None:
    if o.get("kind") in ("mediation", "path"):   # mediation checks its own roles; path reads stored estimates
        return
    src = {**(o.get("sub") or {}), **{k: v for k, v in o.items() if k != "sub"}}
    seen: dict[str, str] = {}
    ys = src.get("y") or []
    if len(set(ys)) != len(ys):
        dup = next(v for v in ys if ys.count(v) > 1)
        raise KitInputError(f"{dup} is listed twice; give each variable once", f"变量 {dup} 写了两次，每个变量只写一次")
    for role in ("y", "x", "lo", "hi", "rows", "cols", "from", "to", "weight", "over", "by"):
        vals = src.get(role)
        for var in (vals if isinstance(vals, list) else [vals] if vals else []):
            if var in seen and seen[var] != role:
                a_en, a_zh = ROLE_NAMES[seen[var]]
                b_en, b_zh = ROLE_NAMES[role]
                none_en = " (or no group)" if role == "over" else ""
                none_zh = "（或选「不分组」）" if role == "over" else ""
                raise KitInputError(f"{a_en[0].upper()}{a_en[1:]} and {b_en} cannot be the same variable ({var}); choose a different "
                                    f"{b_en.removeprefix('the ')}{none_en}",
                                    f"{a_zh}和{b_zh}不能是同一个变量（{var}），请换一个{b_zh}{none_zh}")
            seen.setdefault(var, role)


def _one(v, what: str) -> str:
    if isinstance(v, list) and len(v) == 1:
        v = v[0]
    return check_name(v, what)


def _b_box(o: dict, a: dict) -> None:
    o["y"] = _ys(a.get("y"))
    o["over"] = check_name(a["over"]) if a.get("over") else None
    if o["over"] and len(o["y"]) > 1:
        raise KitInputError("box: use either several variables or one variable with `over`, not both")


def _b_band(o: dict, a: dict) -> None:
    o["x"] = _one(a.get("x"), "x")
    if not a.get("lo") or not a.get("hi"):
        raise KitInputError("band: give options lo and hi (the variables with the lower and upper edge)")
    o["lo"] = _one(a.get("lo"), "lo")
    o["hi"] = _one(a.get("hi"), "hi")
    o["y"] = [_one(a["y"], "y")] if a.get("y") else []
    o["over"] = check_name(a["over"]) if a.get("over") else None


def _b_area(o: dict, a: dict) -> None:
    o["y"] = _ys(a.get("y"), hi=1)
    o["x"] = _one(a.get("x"), "x")
    if not a.get("over"):
        raise KitInputError("area: give over (the group variable whose values are stacked)")
    o["over"] = check_name(a.get("over"), "over")
    o["stat"] = _enum(a.get("stat"), "stat", STATS_AREA, "sum")
    o["percent"] = _bool(a.get("percent"), "percent", False)


def _b_spike(o: dict, a: dict) -> None:
    o["y"] = _ys(a.get("y"), hi=1)
    o["x"] = _one(a.get("x"), "x")
    o["stat"] = _enum(a.get("stat"), "stat", STATS_SPIKE, "none")


def _b_step(o: dict, a: dict) -> None:
    o["source"] = _enum(a.get("source"), "source", ("data", "km"), "data" if a.get("y") else "km")
    o["over"] = check_name(a["over"]) if a.get("over") else None
    if o["source"] == "km":
        for k in ("y", "x", "stat"):
            if a.get(k):
                raise KitInputError(f"step source='km' (Kaplan-Meier survival from stset data) does not take {k}")
        o["level"] = _num(a.get("level"), "level", 50, 99.9) or 95.0
    else:
        if a.get("level") is not None:
            raise KitInputError("step source='data' has no confidence level")
        o["y"] = _ys(a.get("y"), hi=1)
        o["x"] = _one(a.get("x"), "x")
        o["stat"] = _enum(a.get("stat"), "stat", STATS_LINE, "none")


def _b_heatmap(o: dict, a: dict) -> None:
    o["source"] = _enum(a.get("source"), "source", ("correlation", "table"),
                        "table" if a.get("rows") or a.get("cols") else "correlation")
    if o["source"] == "correlation":
        for k in ("rows", "cols", "stat"):
            if a.get(k):
                raise KitInputError(f"heatmap source='correlation' does not take {k}")
        o["y"] = check_names(a.get("y") if isinstance(a.get("y"), list) else [a.get("y")], lo=2, hi=MAX_HEAT_VARS)
    else:
        o["rows"] = _one(a.get("rows"), "rows")
        o["cols"] = _one(a.get("cols"), "cols")
        if o["rows"] == o["cols"]:
            raise KitInputError("heatmap: rows and cols must be different variables")
        o["stat"] = _enum(a.get("stat"), "stat", HEAT_STATS, "mean" if a.get("y") else "count")
        if o["stat"] == "mean":
            o["y"] = _ys(a.get("y"), hi=1)
        elif a.get("y"):
            raise KitInputError("heatmap: y is only used with stat='mean'")
        else:
            o["y"] = []


def _b_pie(o: dict, a: dict) -> None:
    if not a.get("over"):
        raise KitInputError("pie: give over (the category variable of the slices)")
    o["over"] = check_name(a.get("over"), "over")
    o["y"] = [_one(a["y"], "y")] if a.get("y") else []


def _b_mediation(o: dict, a: dict) -> None:
    o["y"] = _ys(a.get("y"), hi=1)
    o["x"] = _one(a.get("x"), "x")
    med = a.get("mediators")
    o["mediators"] = check_names(med if isinstance(med, list) else [med], lo=1, hi=MAX_MEDIATORS)
    ctl = a.get("controls") or []
    o["controls"] = check_names(ctl if isinstance(ctl, list) else [ctl], lo=1, hi=MAX_CONTROLS) if ctl else []
    o["level"] = _num(a.get("level"), "level", 50, 99.9) or 95.0
    allv = o["y"] + [o["x"]] + o["mediators"] + o["controls"]
    if len(set(allv)) != len(allv):
        raise KitInputError("mediation: y, x, mediators and controls must all be different variables")


def _b_path(o: dict, a: dict) -> None:
    if o.get("if_"):
        raise KitInputError("path reads a stored sem / gsem result; it does not take if_ (the sample is the "
                            "estimation sample)")
    est = a.get("estimates") or "."
    if isinstance(est, list):
        if len(est) != 1:
            raise KitInputError("path: one stored estimates name (a sem or gsem result)")
        est = est[0]
    if est != ".":
        check_name(est, "estimates")
    o["estimates"] = est
    o["standardized"] = _bool(a.get("standardized"), "standardized", False)
    o["level"] = _num(a.get("level"), "level", 50, 99.9) or 95.0


def _b_network(o: dict, a: dict) -> None:
    o["from"] = _one(a.get("from"), "from")
    o["to"] = _one(a.get("to"), "to")
    if o["from"] == o["to"]:
        raise KitInputError("network: from and to must be different variables")
    o["weight"] = _one(a["weight"], "weight") if a.get("weight") else None
    o["directed"] = _bool(a.get("directed"), "directed", True)


def _b_facet(o: dict, a: dict) -> None:
    of = _enum(a.get("of"), "of", FACET_OF, None)
    if of is None:
        raise KitInputError(f"facet: say which chart to repeat, of = {' | '.join(FACET_OF)}")
    o["of"] = of
    o["cols"] = _num(a.get("cols"), "cols", 1, 5, integer=True)
    rest = {k: v for k, v in a.items() if k not in ("of", "by", "cols", "if_")}
    if of == "matrix":
        if a.get("by"):
            raise KitInputError("facet of='matrix' (scatter matrix) does not take by")
        bad = sorted(k for k in rest if k not in ("y", "max_points") and rest[k] is not None)
        if bad:
            raise KitInputError(f"facet of='matrix': unknown option(s) {', '.join(bad)}; allowed: y, max_points")
        o["y"] = check_names(a.get("y") if isinstance(a.get("y"), list) else [a.get("y")], lo=2, hi=MAX_MATRIX_VARS)
        o["max_points"] = _num(a.get("max_points"), "max_points", 100, MAX_SCATTER_POINTS, integer=True) or 2000
        o["by"] = None
        return
    o["by"] = check_name(a.get("by"), "by")
    bad = sorted(k for k in rest if k not in CHART_KEYS[of] and rest[k] is not None)
    if bad:
        raise KitInputError(f"facet of='{of}': unknown option(s) {', '.join(bad)}; allowed: {', '.join(CHART_KEYS[of])}")
    sub = validate_chart(of, {**rest, "if_": a.get("if_")})
    if sub.get("over"):
        raise KitInputError("facet: panels come from `by`; drop `over`")
    if sub.get("fit") and sub["fit"]["method"] == "lowess":
        raise KitInputError("facet: lowess is not offered in panels (slow); use lpoly")
    sub.pop("kind")
    sub.pop("if_")
    o["sub"] = sub


B_KINDS = {"box": _b_box, "band": _b_band, "area": _b_area, "spike": _b_spike, "step": _b_step,
           "heatmap": _b_heatmap, "pie": _b_pie, "mediation": _b_mediation, "path": _b_path,
           "network": _b_network, "facet": _b_facet}


def needed_vars(o: dict) -> list[str]:
    """Variables a recipe reads (for frame put and the do-file snapshot)."""
    if o.get("kind") == "path":
        return []
    sub = o.get("sub") or {}
    vs: list[str] = list(o.get("y") or sub.get("y") or [])
    for k in ("x", "over", "lo", "hi", "rows", "cols", "from", "to", "weight", "by"):
        if o.get(k):
            vs.append(o[k])
    if sub.get("x"):
        vs.append(sub["x"])
    vs += list(o.get("mediators") or []) + list(o.get("controls") or [])
    if o.get("kind") == "step" and o.get("source") == "km":
        vs += ["_t", "_t0", "_d", "_st"]
    vs += check_if(o.get("if_"))[1]
    return list(dict.fromkeys(vs))

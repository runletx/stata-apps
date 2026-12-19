"""Chart Kit numeric reference: independent ways to get every number a chart draws, and the comparison.

Shared by tests/test_chartkit.py (real Stata: the reference is computed live in the same session), by
scripts/record_chart.py (stores the reference next to the Mock recordings) and by tests/test_chartkit_mock.py
(the Mock engine's charts are compared with the stored reference; no Stata needed).

"Independent" means a different route from the panel's recipe (kit/chart_ops.py), not the same command again:

* histogram: Stata's default bin rule min(sqrt(N), 10·log10(N)) and the bin counts recounted from the raw values
  (Python), heights per scale; the normal curve from mean / SD (Python normal density);
* kernel density: the bandwidth from Silverman's rule (0.9·min(SD, IQR/1.349)·n^-1/5, from ``summarize, detail``)
  and the density at every evaluation point summed directly over the raw values (Python, the kernel formula);
* bar / means with intervals: ``ci means`` per group (Stata), sums / medians from the raw values or
  ``summarize, detail``;
* line means: group means from the raw values (Python);
* linear / quadratic / spline fits: e(b), e(V), e(df_r) of the model fitted directly (Stata ``regress``), then
  the fitted value x·b and its standard error sqrt(x V x') on the chart's grid (Python); the spline basis is
  rebuilt from the knot formula (Harrell's restricted cubic spline, as documented for ``mkspline``); the turning
  point -b1/(2·b2) and its delta-method SE from e(b), e(V) (Python) and Stata ``nlcom``;
* lpoly: Stata ``lpoly`` run again for its grid / bandwidth, and the local-linear fit at every grid point
  recomputed by weighted least squares (Python, Epanechnikov kernel);
* lowess: Stata ``lowess`` run again (one value per distinct x);
* scatter: ``correlate`` (N, r); every shown point exists in the data; the sample size;
* coefficient plot: e(b), sqrt(diag e(V)) and b ± t(df_r)·se of each stored model (``estimates restore``).

The reference code writes CSV files into a folder (``{OUT}``); :func:`load` reads them back.
"""

from __future__ import annotations

import csv
import math
from pathlib import Path

TOL = 1e-9          # relative, numbers recomputed by another route (sums in another order)
TOL_EXACT = 1e-12   # same Stata command run again

PRELUDE = r"""
capture mata: mata drop __ckd() __ckm()
mata:
void __ckd(string scalar p, string scalar v, string scalar touse) {
    real matrix X
    real scalar i, fh
    X = st_data(., v, touse)
    if (fileexists(p)) unlink(p)
    fh = fopen(p, "w")
    for (i = 1; i <= rows(X); i++) fput(fh, invtokens(strofreal(X[i, .], "%24.17g"), ","))
    fclose(fh)
}
void __ckm(string scalar p, string scalar m) {
    real matrix X
    real scalar i, fh
    X = st_matrix(m)
    if (fileexists(p)) unlink(p)
    fh = fopen(p, "w")
    for (i = 1; i <= rows(X); i++) fput(fh, invtokens(strofreal(X[i, .], "%24.17g"), ","))
    fclose(fh)
}
end
"""


def _dump(name: str, vars_: str, cond: str = "") -> str:
    """Write ``vars_`` of the observations meeting ``cond`` to {OUT}/name.csv (missing -> '.')."""
    if cond:
        return (f"capture drop __t\nquietly generate byte __t = {cond}\n"
                f'mata: __ckd("{{OUT}}/{name}.csv", "{vars_}", "__t")\ndrop __t\n')
    return f'mata: __ckd("{{OUT}}/{name}.csv", "{vars_}", "")\n'


def _mat(name: str, m: str) -> str:
    return f'mata: __ckm("{{OUT}}/{name}.csv", "{m}")\n'


def _scalars(name: str, exprs: list[str]) -> str:
    """One row of scalar expressions -> {OUT}/name.csv."""
    body = " _char(44) ".join(f"%24.17g ({e})" for e in exprs)
    return (f'capture file close __ckf\nfile open __ckf using "{{OUT}}/{name}.csv", write replace text\n'
            f"file write __ckf {body} _n\nfile close __ckf\n")


def _model(name: str, cmd: str) -> str:
    return (f"quietly {cmd}\n" + _mat(f"{name}_b", "e(b)") + _mat(f"{name}_V", "e(V)")
            + _scalars(f"{name}_s", ["e(N)", "e(df_r)", "invttail(e(df_r), 0.025)", "invnormal(0.975)"]))


# ----------------------------------------------------------------------------- cases ----
# name -> (stata_chart arguments, reference Stata code). The data: tests/data/tk_firms.csv + tk_firms_setup.do +
# ck_setup.do (the e2e CK_SETUP).
CASES: dict[str, tuple[dict, str]] = {
    "hist_default": ({"kind": "histogram", "y": "size", "options": {"normal": True}},
                     _dump("hist_default", "size", "!missing(size)")),
    "hist_freq_if": ({"kind": "histogram", "y": "roa", "options": {"bins": 12, "scale": "frequency"}, "if_": "soe == 1"},
                     _dump("hist_freq_if", "roa", "!missing(roa) & soe == 1")),
    "hist_percent_discrete": ({"kind": "histogram", "y": "year", "options": {"discrete": True, "scale": "percent"}},
                              _dump("hist_percent_discrete", "year", "!missing(year)")),
    "density_over": ({"kind": "density", "y": "size", "over": "soe"},
                     _dump("density_over", "size soe", "!missing(size, soe)")),
    "density_vars_gauss": ({"kind": "density", "y": ["size", "lev"], "options": {"kernel": "gaussian", "normal": True}},
                           _dump("density_vars_gauss_size", "size", "!missing(size)")
                           + _dump("density_vars_gauss_lev", "lev", "!missing(lev)")),
    "bar_ci": ({"kind": "bar", "y": "resilience", "over": "industry", "options": {"ci": True}},
               "capture file close __ckf\n"
               'file open __ckf using "{OUT}/bar_ci.csv", write replace text\n'
               "quietly levelsof industry, local(__L)\n"
               "foreach __l of local __L {\n"
               "    quietly ci means resilience if industry == `__l'\n"
               "    file write __ckf %24.17g (`__l') _char(44) %24.17g (r(N)) _char(44) %24.17g (r(mean)) _char(44) "
               "%24.17g (r(lb)) _char(44) %24.17g (r(ub)) _n\n"
               "}\nfile close __ckf\n"),
    "bar_median_vars": ({"kind": "bar", "y": ["resilience", "slack", "roa"], "stat": "median"},
                        "quietly summarize resilience, detail\nlocal __a = r(p50)\nlocal __na = r(N)\n"
                        "quietly summarize slack, detail\nlocal __b = r(p50)\nlocal __nb = r(N)\n"
                        "quietly summarize roa, detail\nlocal __c = r(p50)\nlocal __nc = r(N)\n"
                        + _scalars("bar_median_vars", ["`__a'", "`__na'", "`__b'", "`__nb'", "`__c'", "`__nc'"])),
    "bar_sum_over": ({"kind": "bar", "y": "slack", "over": "soe", "stat": "sum"},
                     _dump("bar_sum_over", "soe slack", "!missing(soe)")),
    "line_means": ({"kind": "line", "y": "resilience", "x": "year", "stat": "mean", "over": "soe"},
                   _dump("line_means", "year soe resilience", "!missing(year, soe, resilience)")),
    "fit_linear": ({"kind": "line", "y": "margin", "x": "size", "fit": "linear"},
                   _model("fit_linear", "regress margin size")
                   + _scalars("fit_linear_x", ["r(min)", "r(max)"]).replace(
                       "capture file close", "quietly summarize size if !missing(margin)\ncapture file close", 1)),
    "fit_quadratic": ({"kind": "line", "y": "margin", "x": "size", "fit": "quadratic"},
                      _model("fit_quadratic", "regress margin c.size##c.size")
                      + "quietly nlcom (tp: -_b[size]/(2*_b[c.size#c.size]))\n"
                      + _mat("fit_quadratic_nlb", "r(b)") + _mat("fit_quadratic_nlV", "r(V)")
                      + _scalars("fit_quadratic_x", ["r(min)", "r(max)"]).replace(
                          "capture file close", "quietly summarize size if !missing(margin)\ncapture file close", 1)),
    "fit_spline": ({"kind": "line", "y": "margin", "x": "size", "fit": {"method": "spline", "knots": 4}},
                   "capture drop __rk*\nlocal __ty `c(type)'\nset type double\n"
                   "quietly mkspline __rk = size if !missing(margin), cubic nknots(4)\nset type `__ty'\n"
                   "matrix __K = r(knots)\n" + _mat("fit_spline_knots", "__K")
                   + _model("fit_spline", "regress margin __rk*") + "drop __rk*\nmatrix drop __K\n"
                   + _scalars("fit_spline_x", ["r(min)", "r(max)"]).replace(
                       "capture file close", "quietly summarize size if !missing(margin)\ncapture file close", 1)),
    "fit_lpoly": ({"kind": "line", "y": "margin", "x": "size", "fit": "lpoly"},
                  "preserve\nquietly keep if !missing(margin, size)\n"
                  "set type double\nquietly lpoly margin size, nograph generate(__at __s) se(__se) n(100) degree(1)\nset type float\n"
                  + _scalars("fit_lpoly_s", ["r(bwidth)", "r(N)"]) + _dump("fit_lpoly_grid", "__at __s __se", "!missing(__at)")
                  + _dump("fit_lpoly_data", "size margin") + "restore\n"),
    "fit_lowess": ({"kind": "scatter", "y": "margin", "x": "size", "fit": "lowess"},
                   "preserve\nquietly keep if !missing(margin, size)\n"
                   "set type double\nquietly lowess margin size, generate(__lw) nograph bwidth(0.8)\nset type float\n"
                   + _dump("fit_lowess", "size __lw") + "restore\n"),
    "scatter_plain": ({"kind": "scatter", "y": "margin", "x": "size"},
                      "quietly correlate margin size\n" + _scalars("scatter_plain_s", ["r(N)", "r(rho)"])
                      + _dump("scatter_plain", "size margin", "!missing(size, margin)")),
    "scatter_sampled": ({"kind": "scatter", "y": "margin", "x": "size", "fit": "linear", "options": {"max_points": 500}},
                        "quietly correlate margin size\n" + _scalars("scatter_sampled_s", ["r(N)", "r(rho)"])
                        + _dump("scatter_sampled", "size margin", "!missing(size, margin)")),
    "coef_models": ({"kind": "point_interval", "estimates": ["m1", "m2", "m3"]},
                    "".join(f"quietly estimates restore {m}\n" + _mat(f"coef_{m}_b", "e(b)") + _mat(f"coef_{m}_V", "e(V)")
                            + _scalars(f"coef_{m}_s", ["e(N)", "e(df_r)", "invttail(e(df_r), 0.025)"])
                            + "local __n : colfullnames e(b)\ncapture file close __ckf\n"
                            + f'file open __ckf using "{{OUT}}/coef_{m}_names.csv", write replace text\n'
                            + "foreach __c of local __n {\n    file write __ckf \"`__c'\" _n\n}\nfile close __ckf\n"
                            for m in ("m1", "m2", "m3"))),
    "means_data": ({"kind": "point_interval", "y": ["resilience", "slack"], "over": "soe", "options": {"source": "data"}},
                   "capture file close __ckf\n"
                   'file open __ckf using "{OUT}/means_data.csv", write replace text\n'
                   "foreach __v in resilience slack {\n"
                   "    forvalues __l = 0/1 {\n"
                   "        quietly ci means `__v' if soe == `__l'\n"
                   "        file write __ckf %24.17g (`__l') _char(44) %24.17g (r(N)) _char(44) %24.17g (r(mean)) "
                   "_char(44) %24.17g (r(lb)) _char(44) %24.17g (r(ub)) _n\n"
                   "    }\n}\nfile close __ckf\n"),
}


def reference_code(out: Path, names: list[str] | None = None) -> str:
    code = PRELUDE + "".join(CASES[n][1] for n in (names or CASES))
    return code.replace("{OUT}", out.as_posix())


def _f(s: str):
    s = s.strip()
    if s in (".", ""):
        return None
    try:
        return float(s)
    except ValueError:
        return s


def load(out: Path) -> dict[str, list[list]]:
    """Every CSV of the reference folder as rows of floats (None = missing)."""
    return {p.stem: [[_f(x) for x in row] for row in csv.reader(p.open(encoding="utf-8")) if row]
            for p in sorted(out.glob("*.csv"))}


# ------------------------------------------------------------------------- comparison ----
class Check:
    def __init__(self, case: str) -> None:
        self.case, self.n = case, 0

    def eq(self, got, want, what: str, tol: float = TOL) -> None:
        if got is None or want is None:
            assert got is None and want is None, (self.case, what, got, want)
        else:
            assert abs(got - want) <= tol * max(1.0, abs(got), abs(want)), (self.case, what, got, want)
        self.n += 1


def _layer(spec: dict, lid: str) -> dict:
    return next(L for L in spec["layers"] if L["id"] == lid)


def _npdf(x, m, s):
    return math.exp(-0.5 * ((x - m) / s) ** 2) / (s * math.sqrt(2 * math.pi))


def _mean_sd(v: list[float]) -> tuple[float, float]:
    m = math.fsum(v) / len(v)
    return m, math.sqrt(math.fsum((x - m) ** 2 for x in v) / (len(v) - 1))


def _pctile(v: list[float], p: float) -> float:
    """``summarize, detail`` percentile (Stata's definition, unweighted)."""
    s = sorted(v)
    n = len(s)
    k = n * p / 100
    i = int(math.floor(k))
    if k == i:
        return s[0] if i == 0 else (s[i - 1] + s[i]) / 2 if i < n else s[-1]
    return s[min(i, n - 1)]


def _hist(c: Check, spec: dict, vals: list[float], *, bins: int | None, scale: str, discrete: bool = False) -> None:
    N = len(vals)
    f = spec["facts"]
    c.eq(f["N"], N, "N", 0)
    lo, hi = min(vals), max(vals)
    bars = _layer(spec, "hist")["bars"]
    if discrete:
        levels = sorted(set(vals))
        assert len(bars) == len(levels), (c.case, len(bars), len(levels))
        counts = [sum(1 for v in vals if v == lv) for lv in levels]
        mids = levels
        w = f["width"]
        c.eq(w, min(b - a for a, b in zip(levels, levels[1:])), "width")
    else:
        k = bins or int(math.floor(min(math.sqrt(N), 10 * math.log10(N))))
        w = (hi - lo) / k
        c.eq(f["bins"], k, "bins", 0)
        c.eq(f["start"], lo, "start")
        c.eq(f["width"], w, "width")
        counts = [0] * k
        for v in vals:
            counts[min(int(math.floor((v - lo) / w)), k - 1)] += 1
        mids = [lo + (j + 0.5) * w for j in range(k)]
        assert len(bars) == k, (c.case, len(bars), k)
    for j, b in enumerate(bars):
        h = {"density": counts[j] / (N * w), "frequency": counts[j], "fraction": counts[j] / N,
             "percent": 100 * counts[j] / N}[scale]
        c.eq(b["y"], h, f"height {j}")
        c.eq(b["mid"], mids[j], f"mid {j}")
        c.eq(b["x1"] - b["x0"], w, f"width {j}")
    if any(L["id"] == "normal" for L in spec["layers"]):
        m, s = _mean_sd(vals)
        for x, y in _layer(spec, "normal")["pts"]:
            c.eq(y, _npdf(x, m, s), f"normal at {x}")


def _kern(name: str, u: float) -> float:
    if name == "epanechnikov":
        return 0.75 * (1 - 0.2 * u * u) / math.sqrt(5) if abs(u) < math.sqrt(5) else 0.0
    if name == "gaussian":
        return math.exp(-0.5 * u * u) / math.sqrt(2 * math.pi)
    raise ValueError(name)


def _density(c: Check, L: dict, vals: list[float], kernel: str, bw_spec: float) -> None:
    n = len(vals)
    m, s = _mean_sd(vals)
    iqr = _pctile(vals, 75) - _pctile(vals, 25)
    h = 0.9 * min(s, iqr / 1.349) * n ** -0.2
    c.eq(bw_spec, h, "bandwidth (Silverman)")
    for x, d in L["pts"]:
        c.eq(d, math.fsum(_kern(kernel, (x - v) / h) for v in vals) / (n * h), f"density at {x}")


def _fit_grid(c: Check, spec: dict, basis, b: list[float], V: list[list[float]], tcrit: float, xr: list[float],
              n: int = 100) -> None:
    fit, band = _layer(spec, "fit")["pts"], _layer(spec, "fit_ci")["pts"]
    assert len(fit) == n, (c.case, len(fit))
    lo, hi = xr
    for i, ((x, y), (xb, l, u)) in enumerate(zip(fit, band)):
        c.eq(x, lo + i * (hi - lo) / (n - 1), f"grid x {i}")
        g = basis(x)
        f = math.fsum(gi * bi for gi, bi in zip(g, b))
        se = math.sqrt(math.fsum(g[a] * V[a][d] * g[d] for a in range(len(g)) for d in range(len(g))))
        c.eq(y, f, f"fit {i}", 1e-8)
        c.eq(l, f - tcrit * se, f"lo {i}", 1e-8)
        c.eq(u, f + tcrit * se, f"hi {i}", 1e-8)


def _rcs(knots: list[float]):
    t = knots
    k = len(t)

    def p3(z):
        return z ** 3 if z > 0 else 0.0

    def basis(x):
        out = [x]
        for i in range(k - 2):
            v = p3(x - t[i]) - (p3(x - t[k - 2]) * (t[k - 1] - t[i]) - p3(x - t[k - 1]) * (t[k - 2] - t[i])) / (t[k - 1] - t[k - 2])
            out.append(v / (t[k - 1] - t[0]) ** 2)
        return out + [1.0]
    return basis


def compare(name: str, spec: dict, ref: dict[str, list[list]]) -> int:
    """Assert every number of ``spec`` against the reference; returns how many numbers were checked."""
    c = Check(name)
    if name == "hist_default":
        _hist(c, spec, [r[0] for r in ref[name]], bins=None, scale="density")
    elif name == "hist_freq_if":
        _hist(c, spec, [r[0] for r in ref[name]], bins=12, scale="frequency")
    elif name == "hist_percent_discrete":
        _hist(c, spec, [r[0] for r in ref[name]], bins=None, scale="percent", discrete=True)
    elif name == "density_over":
        for i, g in enumerate((0.0, 1.0)):
            vals = [r[0] for r in ref[name] if r[1] == g]
            _density(c, _layer(spec, f"d{i}"), vals, "epanechnikov", spec["facts"]["bwidth"][i])
            c.eq(spec["facts"]["N"][i], len(vals), f"N {g}", 0)
    elif name == "density_vars_gauss":
        for i, v in enumerate(("size", "lev")):
            vals = [r[0] for r in ref[f"{name}_{v}"]]
            _density(c, _layer(spec, f"d{i}"), vals, "gaussian", spec["facts"]["bwidth"][i])
            m, s = _mean_sd(vals)
            for x, y in _layer(spec, f"n{i}")["pts"]:
                c.eq(y, _npdf(x, m, s), f"normal {v} at {x}")
    elif name == "bar_ci":
        bars = _layer(spec, "b0")["bars"]
        assert len(bars) == len(ref[name])
        for b, (lv, n, m, lb, ub) in zip(bars, ref[name]):
            assert float(b["cat"]) == lv, (b["cat"], lv)
            c.eq(b["n"], n, f"n {lv}", 0)
            c.eq(b["y"], m, f"mean {lv}")
            c.eq(b["lo"], lb, f"lb {lv}")
            c.eq(b["hi"], ub, f"ub {lv}")
    elif name == "bar_median_vars":
        r = ref[name][0]
        bars = _layer(spec, "b0")["bars"]
        for j, b in enumerate(bars):
            c.eq(b["y"], r[2 * j], f"median {b['cat']}", TOL_EXACT)
            c.eq(b["n"], r[2 * j + 1], f"n {b['cat']}", 0)
    elif name == "bar_sum_over":
        bars = _layer(spec, "b0")["bars"]
        for b in bars:
            vals = [r[1] for r in ref[name] if r[0] == float(b["cat"]) and r[1] is not None]
            c.eq(b["y"], math.fsum(vals), f"sum {b['cat']}")
            c.eq(b["n"], len(vals), f"n {b['cat']}", 0)
    elif name == "line_means":
        for i, g in enumerate((0.0, 1.0)):
            L = _layer(spec, f"l{i}")
            years = sorted({r[0] for r in ref[name] if r[1] == g})
            assert [p[0] for p in L["pts"]] == years, (c.case, g)
            for x, y in L["pts"]:
                vals = [r[2] for r in ref[name] if r[1] == g and r[0] == x]
                c.eq(y, math.fsum(vals) / len(vals), f"mean {g} {x}")
    elif name in ("fit_linear", "fit_quadratic", "fit_spline"):
        b, V = ref[f"{name}_b"][0], ref[f"{name}_V"]
        N, df, tcrit, zcrit = ref[f"{name}_s"][0]
        xr = ref[f"{name}_x"][0]
        c.eq(spec["fit"]["n"], N, "fit N", 0)
        if name == "fit_linear":
            basis = (lambda x: [x, 1.0])
        elif name == "fit_quadratic":
            basis = (lambda x: [x, x * x, 1.0])
        else:
            knots = ref["fit_spline_knots"][0]
            for a, k in zip(spec["fit"]["params"]["knots"], knots):
                c.eq(a, k, "knot", TOL_EXACT)
            basis = _rcs(knots)
        _fit_grid(c, spec, basis, b, V, tcrit, xr)
        if name == "fit_quadratic":
            tp = spec["fit"]["turning_point"]
            b1, b2 = b[0], b[1]
            x0 = -b1 / (2 * b2)
            g = [-1 / (2 * b2), b1 / (2 * b2 * b2)]
            se = math.sqrt(g[0] * g[0] * V[0][0] + 2 * g[0] * g[1] * V[0][1] + g[1] * g[1] * V[1][1])
            c.eq(tp["b"], x0, "turning point (formula)")
            c.eq(tp["se"], se, "turning point SE (delta, formula)", 1e-8)
            c.eq(tp["b"], ref["fit_quadratic_nlb"][0][0], "turning point (nlcom)", TOL_EXACT)
            c.eq(tp["se"], math.sqrt(ref["fit_quadratic_nlV"][0][0]), "turning point SE (nlcom)", TOL_EXACT)
            c.eq(tp["ll"], x0 - zcrit * se, "turning point ll", 1e-8)
            c.eq(tp["ul"], x0 + zcrit * se, "turning point ul", 1e-8)
    elif name == "fit_lpoly":
        bw, N = ref["fit_lpoly_s"][0]
        c.eq(spec["fit"]["params"]["bwidth"], bw, "bandwidth", TOL_EXACT)
        c.eq(spec["fit"]["n"], N, "N", 0)
        fit, band = _layer(spec, "fit")["pts"], _layer(spec, "fit_ci")["pts"]
        grid = ref["fit_lpoly_grid"]
        data = ref["fit_lpoly_data"]
        assert len(fit) == len(grid)
        for (x, y), (_, l, u), (at, s, se) in zip(fit, band, grid):
            c.eq(x, at, "grid", TOL_EXACT)
            c.eq(y, s, "lpoly (rerun)", TOL_EXACT)
            c.eq(l, s - 1.959963984540054 * se, "lo", 1e-8)
            c.eq(u, s + 1.959963984540054 * se, "hi", 1e-8)
            # local linear regression with Epanechnikov weights, by hand
            w = [_kern("epanechnikov", (xi - x) / bw) for xi, _ in data]
            sw = math.fsum(w)
            mx = math.fsum(wi * xi for wi, (xi, _) in zip(w, data)) / sw
            my = math.fsum(wi * yi for wi, (_, yi) in zip(w, data)) / sw
            sxx = math.fsum(wi * (xi - mx) ** 2 for wi, (xi, _) in zip(w, data))
            sxy = math.fsum(wi * (xi - mx) * (yi - my) for wi, (xi, yi) in zip(w, data))
            c.eq(y, my + sxy / sxx * (x - mx), f"local linear at {x}", 1e-7)
    elif name == "fit_lowess":
        want = {}
        for x, lw in ref[name]:
            want.setdefault(x, lw)
        pts = _layer(spec, "fit")["pts"]
        assert [p[0] for p in pts] == sorted(want), c.case
        for x, y in pts:
            c.eq(y, want[x], f"lowess {x}", TOL_EXACT)
        c.eq(spec["fit"]["n"], len(ref[name]), "N", 0)
    elif name in ("scatter_plain", "scatter_sampled"):
        N, rho = ref[f"{name}_s"][0]
        c.eq(spec["facts"]["N"], N, "N", 0)
        c.eq(spec["facts"]["rho"], rho, "rho", TOL_EXACT)
        data = {(r[0], r[1]) for r in ref[name]}
        pts = _layer(spec, "s0")["pts"]
        for p in pts:
            assert (p[0], p[1]) in data, (c.case, p)
        c.n += len(pts)
        if name == "scatter_plain":
            assert len(pts) == N and spec["sampling"] is None
        else:
            sm = spec["sampling"]
            assert sm and sm["shown"] == len(pts) == 500 and sm["total"] == N, sm
            assert len(set(map(tuple, pts))) == 500
            c.eq(spec["fit"]["n"], N, "fit uses all observations", 0)
            assert any(w["code"] == "sampled" for w in spec["warnings"])
    elif name == "coef_models":
        for si, m in enumerate(("m1", "m2", "m3")):
            b, V = ref[f"coef_{m}_b"][0], ref[f"coef_{m}_V"]
            N, df, tcrit = ref[f"coef_{m}_s"][0]
            ser = spec["series"][si]
            assert ser["label"]["en"] == m
            colnames = [r[0] for r in ref[f"coef_{m}_names"]]
            for p in ser["pts"]:
                if p["b"] is None:
                    continue
                j = colnames.index(p["cat"])
                se = math.sqrt(V[j][j])
                c.eq(p["b"], b[j], f"{m} b {p['cat']}", TOL_EXACT)
                c.eq(p["se"], se, f"{m} se {p['cat']}", 1e-10)
                c.eq(p["lo"], b[j] - tcrit * se, f"{m} lo {p['cat']}", 1e-8)
                c.eq(p["hi"], b[j] + tcrit * se, f"{m} hi {p['cat']}", 1e-8)
    elif name == "means_data":
        rows = ref[name]
        for si, ser in enumerate(spec["series"]):
            for j, p in enumerate(ser["pts"]):
                lv, n, m, lb, ub = rows[si * 2 + j]
                assert float(p["cat"]) == lv
                c.eq(p["n"], n, "n", 0)
                c.eq(p["b"], m, "mean")
                c.eq(p["lo"], lb, "lb")
                c.eq(p["hi"], ub, "ub")
    else:
        raise KeyError(name)
    assert c.n > 0, name
    return c.n


def recipe_args(tool_args: dict) -> tuple[str, dict]:
    """stata_chart arguments -> (kind, the arguments make_chart validates), as the tool flattens `options`."""
    a = {k: v for k, v in tool_args.items() if k not in ("kind", "options", "mode", "view")}
    a.update(tool_args.get("options") or {})
    return tool_args["kind"], a

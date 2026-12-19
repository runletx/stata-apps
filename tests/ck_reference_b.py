"""Chart Kit B batch numeric reference: independent routes to every number of the B-batch charts.

Same use as tests/ck_reference.py (real Stata live, record_chart.py for the Mock, Mock tests against the stored
reference). "Independent" = a different route from the recipe in kit/chart_ops_b.py:

* box: the five numbers ``graph box`` itself puts in its serset (median, quartiles, adjacent values, outside values)
  and the quartiles / adjacent values recomputed from the raw values (Python, ``summarize, detail`` definition);
* band: the raw columns (Python sort, gaps where lo / hi are missing);
* stacked area: sums / shares per x and group recomputed from the raw values (Python);
* spike / step from data: means / medians from the raw values (Python);
* Kaplan-Meier: the product-limit estimate and its log-log confidence band (Greenwood variance) from _t / _d
  (Python);
* heatmap: Pearson correlations (Python, listwise), cell counts / percentages / means recounted (Python);
* pie: counts / sums and shares (Python);
* facets: each panel as in the A batch (bins recounted with the common start / width, fits from e(b) / e(V) of the
  panel's own regress, N and r recomputed);
* mediation: the path coefficients against equation-by-equation OLS (a recursive path model with observed
  variables: the ML coefficients equal OLS), the indirect effects a·b and their delta-method SEs from sem's e(b) /
  e(V) (Python), the intervals b ± z·SE;
* SEM paths: e(b), sqrt(diag e(V)) of the stored model (``estimates restore``), intervals b ± z·SE, indirect
  effects products of paths with delta-method SEs (Python);
* network: ties, degrees and strengths recounted from the edge list (``export delimited`` + Python).
"""

from __future__ import annotations

import csv
import math
from pathlib import Path

from ck_reference import PRELUDE, TOL, TOL_EXACT, Check, _dump, _mat, _mean_sd, _model, _pctile, _scalars, _fit_grid

Z975 = 1.959963984540054


def _serset(name: str, cmd: str) -> str:
    """Draw ``cmd`` (a graph box) without showing it and write its serset to {OUT}/name.csv."""
    return (f"quietly {cmd} nodraw name(__ckref, replace)\nframe create __cks\nframe change __cks\nquietly serset use, clear\n"
            f'export delimited using "{{OUT}}/{name}.csv", replace novarnames nolabel\n'
            "frame change default\nframe drop __cks\ngraph drop __ckref\n")


def _export(name: str, vars_: str, cond: str = "") -> str:
    return f'quietly export delimited {vars_} using "{{OUT}}/{name}.csv"{" if " + cond if cond else ""}, replace novarnames nolabel\n'


def _names(name: str) -> str:
    return ("local __n : colfullnames e(b)\ncapture file close __ckf\n"
            f'file open __ckf using "{{OUT}}/{name}.csv", write replace text\n'
            "foreach __c of local __n {\n    file write __ckf \"`__c'\" _n\n}\nfile close __ckf\n")


CASES_B: dict[str, tuple[dict, str]] = {
    "box_over": ({"kind": "box", "y": "size", "over": "industry"},
                 _dump("box_over", "size industry", "!missing(size, industry)")
                 + _serset("box_over_serset", "graph box size, over(industry)")),
    "box_vars": ({"kind": "box", "y": ["roa", "lev"]},
                 _dump("box_vars_roa", "roa", "!missing(roa)") + _dump("box_vars_lev", "lev", "!missing(lev)")
                 + _serset("box_vars_serset", "graph box roa lev,")),
    "band_over": ({"kind": "band", "x": "bt", "y": "bm", "over": "bg", "options": {"lo": "blo", "hi": "bhi"}},
                  _dump("band_over", "bt blo bhi bm bg", "!missing(bt, bg)")),
    "area_pct": ({"kind": "area", "y": "slack", "x": "year", "over": "region", "options": {"percent": True}},
                 _dump("area_pct", "year region slack", "!missing(year, region)")),
    "area_sum": ({"kind": "area", "y": "perf", "x": "year", "over": "soe"},
                 _dump("area_sum", "year soe perf", "!missing(year, soe)")),
    "spike_mean": ({"kind": "spike", "y": "perf", "x": "year", "stat": "mean"},
                   _dump("spike_mean", "year perf", "!missing(year)")),
    "step_median": ({"kind": "step", "y": "resilience", "x": "year", "stat": "median"},
                    _dump("step_median", "year resilience", "!missing(year)")),
    "km_soe": ({"kind": "step", "over": "soe", "options": {"source": "km"}},
               _dump("km_soe", "_t _d _t0 soe", "_st == 1 & !missing(soe)")),
    "heat_corr": ({"kind": "heatmap", "y": ["size", "lev", "roa", "slack", "perf"]},
                  _dump("heat_corr", "size lev roa slack perf", "!missing(size, lev, roa, slack, perf)")),
    "heat_mean": ({"kind": "heatmap", "y": "perf", "options": {"rows": "industry", "cols": "region", "stat": "mean"}},
                  _dump("heat_mean", "industry region perf", "!missing(industry, region)")),
    "heat_rowpct": ({"kind": "heatmap", "options": {"rows": "industry", "cols": "region", "stat": "row_pct"}},
                    _dump("heat_rowpct", "industry region", "!missing(industry, region)")),
    "pie_count": ({"kind": "pie", "over": "industry"}, _dump("pie_count", "industry", "!missing(industry)")),
    "pie_sum": ({"kind": "pie", "over": "region", "y": "slack"}, _dump("pie_sum", "region slack", "!missing(region)")),
    "facet_hist": ({"kind": "facet", "y": "size", "options": {"of": "histogram", "by": "region"}},
                   _dump("facet_hist", "size region", "!missing(size, region)")),
    "facet_scatter": ({"kind": "facet", "y": "margin", "x": "size", "fit": "linear",
                       "options": {"of": "scatter", "by": "soe"}},
                      _dump("facet_scatter", "size margin soe", "!missing(size, margin, soe)")
                      + "".join(_model(f"facet_scatter_{g}", f"regress margin size if soe == {g}")
                                + _scalars(f"facet_scatter_{g}_x", ["r(min)", "r(max)"]).replace(
                                    "capture file close", f"quietly summarize size if !missing(margin) & soe == {g}\n"
                                    "capture file close", 1) for g in (0, 1))),
    "matrix3": ({"kind": "facet", "y": ["size", "lev", "roa"], "options": {"of": "matrix", "max_points": 400}},
                _dump("matrix3", "size lev roa", "!missing(size, lev, roa)")),
    "mediation2": ({"kind": "mediation", "y": "perf", "x": "size",
                    "options": {"mediators": ["dig", "inno"], "controls": ["lev"]}},
                   "preserve\nquietly keep if !missing(perf, size, dig, inno, lev)\n"
                   + _model("med_ols_dig", "regress dig size lev") + _model("med_ols_inno", "regress inno size lev")
                   + _model("med_ols_perf", "regress perf dig inno size lev")
                   + "quietly sem (dig <- size lev) (inno <- size lev) (perf <- dig inno size lev), nocapslatent\n"
                   + _mat("med_sem_b", "e(b)") + _mat("med_sem_V", "e(V)") + _names("med_sem_names")
                   + _scalars("med_sem_s", ["e(N)"]) + "restore\n"),
    "path_sem1": ({"kind": "path", "estimates": "sem1"},
                  "quietly estimates restore sem1\n" + _mat("path_sem1_b", "e(b)") + _mat("path_sem1_V", "e(V)")
                  + _names("path_sem1_names") + "quietly estimates restore m3\n"),
    "path_gsem": ({"kind": "path", "estimates": "gsem1"},
                  "quietly estimates restore gsem1\n" + _mat("path_gsem_b", "e(b)") + _mat("path_gsem_V", "e(V)")
                  + _names("path_gsem_names") + "quietly estimates restore m3\n"),
    "network_dir": ({"kind": "network", "options": {"from": "ego", "to": "alter", "weight": "tie"}},
                    _export("network_dir", "ego alter tie", 'ego != "" & alter != "" & !missing(tie)')),
    "network_undir": ({"kind": "network", "options": {"from": "ego", "to": "alter", "directed": False}},
                      _export("network_undir", "ego alter", 'ego != "" & alter != ""')),
}


def reference_code(out: Path, names: list[str] | None = None) -> str:
    code = PRELUDE + "".join(CASES_B[n][1] for n in (names or CASES_B))
    return code.replace("{OUT}", out.as_posix())


def _cell(s: str):
    s = s.strip()
    if s in (".", ""):
        return None
    try:
        return float(s)
    except ValueError:
        return s


def load(out: Path) -> dict[str, list[list]]:
    return {p.stem: [[_cell(x) for x in row] for row in csv.reader(p.open(encoding="utf-8")) if row]
            for p in sorted(out.glob("*.csv"))}


# ----------------------------------------------------------------------------- helpers ----
def _box_ref(vals: list[float]) -> dict:
    q1, md, q3 = _pctile(vals, 25), _pctile(vals, 50), _pctile(vals, 75)
    iqr = q3 - q1
    lav = min(v for v in vals if v >= q1 - 1.5 * iqr)
    uav = max(v for v in vals if v <= q3 + 1.5 * iqr)
    return {"q1": q1, "median": md, "q3": q3, "lav": lav, "uav": uav, "mean": math.fsum(vals) / len(vals),
            "n": len(vals), "outside": sorted(v for v in vals if v < lav or v > uav)}


def _box_check(c: Check, g: dict, vals: list[float], ser: list[list]) -> None:
    r = _box_ref(vals)
    for k in ("q1", "median", "q3", "lav", "uav", "mean"):
        c.eq(g[k], r[k], f"{g['label']} {k}")
    c.eq(g["n"], r["n"], "n", 0)
    assert g["outside"] == r["outside"], (c.case, g["label"])
    c.n += len(r["outside"])
    # graph box's serset: _box_stat 1 median, 2 p25, 3 p75, 4 lav, 5 uav, 9999 outside
    st = {int(row[-1]): row[0] for row in ser if int(row[-1]) != 9999}
    for code, k in ((1, "median"), (2, "q1"), (3, "q3"), (4, "lav"), (5, "uav")):
        c.eq(g[k], st[code], f"graph box {k}", TOL_EXACT)
    outs = sorted(row[0] for row in ser if int(row[-1]) == 9999 and row[0] is not None)
    assert outs == g["outside"], (c.case, "graph box outside", outs[:5], g["outside"][:5])


def _km(rows: list[list], level: float = 95.0) -> list[tuple[float, float, float | None, float | None]]:
    """Product-limit S(t) at each distinct time with the pointwise log-log CI (Greenwood variance), as sts."""
    z = Z975
    s, gw, out = 1.0, 0.0, []
    for t in sorted({r[0] for r in rows}):
        n = sum(1 for r in rows if r[0] >= t and r[2] < t)
        d = sum(1 for r in rows if r[0] == t and r[1] == 1)
        if d:
            s *= 1 - d / n
            gw = gw + d / (n * (n - d)) if n > d else math.inf
        if 0 < s < 1 and gw < math.inf:
            sig = math.sqrt(gw) / abs(math.log(s))
            out.append((t, s, s ** math.exp(z * sig), s ** math.exp(-z * sig)))
        else:
            out.append((t, s, None, None))
    return out


def _pearson(a: list[float], b: list[float]) -> float:
    ma, mb = math.fsum(a) / len(a), math.fsum(b) / len(b)
    sab = math.fsum((x - ma) * (y - mb) for x, y in zip(a, b))
    return sab / math.sqrt(math.fsum((x - ma) ** 2 for x in a) * math.fsum((y - mb) ** 2 for y in b))


def _delta_prod(names: list[str], b: list[float], V: list[list[float]], pairs: list[tuple[str, str]]) -> tuple[float, float]:
    """sum of b[p]*b[q] over pairs and its delta-method SE."""
    j = {n: i for i, n in enumerate(names)}
    est = math.fsum(b[j[p]] * b[j[q]] for p, q in pairs)
    g = [0.0] * len(names)
    for p, q in pairs:
        g[j[p]] += b[j[q]]
        g[j[q]] += b[j[p]]
    var = math.fsum(g[i] * V[i][k] * g[k] for i in range(len(g)) for k in range(len(g)) if g[i] and g[k])
    return est, math.sqrt(var)


def _layer(spec: dict, lid: str) -> dict:
    return next(L for L in spec["layers"] if L["id"] == lid)


# -------------------------------------------------------------------------- comparison ----
def compare(name: str, spec: dict, ref: dict[str, list[list]]) -> int:
    c = Check(name)
    if name == "box_over":
        data = ref["box_over"]
        ser = ref["box_over_serset"]
        for g in spec["groups"]:
            lv = float(g["key"])
            vals = [r[0] for r in data if r[1] == lv]
            # serset columns: values, variables, over group index (1..k), box stat
            k = [float(x["key"]) for x in spec["groups"]].index(lv) + 1
            _box_check(c, g, vals, [[r[0], r[-1]] for r in ser if r[2] == k])
    elif name == "box_vars":
        ser = ref["box_vars_serset"]
        for i, (g, v) in enumerate(zip(spec["groups"], ("roa", "lev"))):
            vals = [r[0] for r in ref[f"box_vars_{v}"]]
            _box_check(c, g, vals, [[r[0], r[-1]] for r in ser if r[1] == i + 1])
    elif name == "band_over":
        data = ref["band_over"]
        for i, g in enumerate((0.0, 1.0)):
            rows = sorted((r for r in data if r[4] == g), key=lambda r: r[0])
            band, line = _layer(spec, f"band{i}")["pts"], _layer(spec, f"l{i}")["pts"]
            assert len(band) == len(rows) == len(line)
            for p, q, r in zip(band, line, rows):
                c.eq(p[0], r[0], "x", TOL_EXACT)
                c.eq(p[1], r[1], "lo", TOL_EXACT)
                c.eq(p[2], r[2], "hi", TOL_EXACT)
                c.eq(q[1], r[3], "y", TOL_EXACT)
        assert sum(1 for p in _layer(spec, "band1")["pts"] if p[1] is None) == 1   # the gap is kept, not bridged
    elif name in ("area_pct", "area_sum"):
        data = ref[name]
        pct = name == "area_pct"
        groups = sorted({r[1] for r in data})
        xs = sorted({r[0] for r in data})
        for x in xs:
            sums = [math.fsum(r[2] for r in data if r[0] == x and r[1] == g and r[2] is not None) for g in groups]
            tot = math.fsum(sums)
            cum = 0.0
            for i, s in enumerate(sums):
                p = next(q for q in _layer(spec, f"area{i}")["pts"] if q[0] == x)
                lo, hi = cum, cum + s
                if pct:
                    lo, hi = 100 * lo / tot, 100 * hi / tot
                c.eq(p[1], lo, f"lo {x} {i}")
                c.eq(p[2], hi, f"hi {x} {i}")
                cum += s
    elif name == "spike_mean":
        data = ref[name]
        for x, y in _layer(spec, "spike")["pts"]:
            vals = [r[1] for r in data if r[0] == x and r[1] is not None]
            c.eq(y, math.fsum(vals) / len(vals), f"mean {x}")
    elif name == "step_median":
        data = ref[name]
        for x, y in _layer(spec, "step")["pts"]:
            vals = [r[1] for r in data if r[0] == x and r[1] is not None]
            c.eq(y, _pctile(vals, 50), f"median {x}")
        assert _layer(spec, "step")["step"] == "end"
    elif name == "km_soe":
        data = ref[name]
        for i, g in enumerate((0.0, 1.0)):
            rows = [r for r in data if r[3] == g]
            km = _km(rows)
            pts, band = _layer(spec, f"s{i}")["pts"], _layer(spec, f"ci{i}")["pts"]
            assert pts[0] == [0.0, 1.0] and band[0][1] is None, (pts[0], band[0])
            assert len(pts) == len(km) + 1, (len(pts), len(km))
            for (t, s, lo, hi), p, b in zip(km, pts[1:], band[1:]):
                c.eq(p[0], t, "t", TOL_EXACT)
                c.eq(p[1], s, f"S({t})")
                if lo is None:
                    assert b[1] is None, (c.case, t, b)
                else:
                    c.eq(b[1], lo, f"lb({t})", 1e-8)
                    c.eq(b[2], hi, f"ub({t})", 1e-8)
            c.eq(spec["facts"]["N"][i], len(rows), "N", 0)
            c.eq(spec["facts"]["events"][i], sum(1 for r in rows if r[1] == 1), "events", 0)
    elif name == "heat_corr":
        data = ref[name]
        k = len(spec["rows"])
        for i in range(k):
            for j in range(k):
                c.eq(spec["cells"][i][j], _pearson([r[i] for r in data], [r[j] for r in data]), f"r {i} {j}")
        c.eq(spec["provenance"]["sample"]["n"], len(data), "N", 0)
    elif name in ("heat_mean", "heat_rowpct"):
        data = ref[name]
        for i, rr in enumerate(spec["rows"]):
            for j, cc in enumerate(spec["cols"]):
                cell = [r for r in data if r[0] == float(rr["key"]) and r[1] == float(cc["key"])]
                v = spec["cells"][i][j]
                if name == "heat_mean":
                    vals = [r[2] for r in cell if r[2] is not None]
                    c.eq(spec["ns"][i][j], len(vals), "n", 0)
                    c.eq(v, math.fsum(vals) / len(vals) if vals else None, f"mean {i} {j}")
                else:
                    row_tot = sum(1 for r in data if r[0] == float(rr["key"]))
                    c.eq(spec["ns"][i][j], len(cell), "n", 0)
                    c.eq(v, 100 * len(cell) / row_tot, f"row % {i} {j}")
    elif name in ("pie_count", "pie_sum"):
        data = ref[name]
        vals = {}
        for r in data:
            vals.setdefault(r[0], []).append(r[1] if name == "pie_sum" else 1.0)
        tot = math.fsum(math.fsum(x for x in v if x is not None) for v in vals.values())
        for s in spec["slices"]:
            v = math.fsum(x for x in vals[float(s["key"])] if x is not None)
            c.eq(s["v"], v, f"slice {s['key']}")
            c.eq(s["pct"], 100 * v / tot, f"share {s['key']}")
        c.eq(spec["total"], tot, "total")
    elif name == "facet_hist":
        data = ref[name]
        allv = [r[0] for r in data]
        N = len(allv)
        k = int(math.floor(min(math.sqrt(N), 10 * math.log10(N))))
        lo, hi = min(allv), max(allv)
        w = (hi - lo) / k
        cb = spec["common_bins"]
        c.eq(cb["start"], lo, "common start")
        c.eq(cb["width"], w, "common width")
        for p in spec["panels"]:
            vals = [r[0] for r in data if r[1] == float(p["key"])]
            bars = _layer(p["spec"], "hist")["bars"]
            # each bar's place on the common grid (with start() Stata lists only the non-empty bins)
            idx = [round((b["mid"] - lo) / w - 0.5) for b in bars]
            for b, j in zip(bars, idx):
                c.eq(b["mid"], lo + (j + 0.5) * w, f"mid on the common grid {p['key']} {j}", 1e-8)
                c.eq(b["x1"] - b["x0"], w, "common width")
            last = max(idx)
            counts = {j: 0 for j in idx}
            for v in vals:
                j = min(int(math.floor((v - lo) / w + 1e-12)), last)
                counts[j] = counts.get(j, 0) + 1
            assert set(counts) == set(idx), (c.case, p["key"], sorted(set(counts) - set(idx)))
            for b, j in zip(bars, idx):
                c.eq(b["y"], counts[j] / (len(vals) * w), f"density {p['key']} {j}")
    elif name == "facet_scatter":
        data = ref[name]
        for p in spec["panels"]:
            g = float(p["key"])
            rows = [r for r in data if r[2] == g]
            sp = p["spec"]
            c.eq(sp["facts"]["N"], len(rows), "N", 0)
            c.eq(sp["facts"]["rho"], _pearson([r[0] for r in rows], [r[1] for r in rows]), "rho")
            pts = {(r[0], r[1]) for r in rows}
            for q in _layer(sp, "s0")["pts"]:
                assert (q[0], q[1]) in pts
            b, V = ref[f"facet_scatter_{int(g)}_b"][0], ref[f"facet_scatter_{int(g)}_V"]
            _, _, tcrit, _ = ref[f"facet_scatter_{int(g)}_s"][0]
            _fit_grid(c, sp, lambda x: [x, 1.0], b, V, tcrit, ref[f"facet_scatter_{int(g)}_x"][0])
    elif name == "matrix3":
        data = ref[name]
        vs = ["size", "lev", "roa"]
        for p in spec["panels"]:
            i, j = p["row"], p["col"]
            sp = p["spec"]
            c.eq(sp["facts"]["N"], len(data), "N (listwise)", 0)
            c.eq(sp["facts"]["rho"], _pearson([r[i] for r in data], [r[j] for r in data]), f"rho {vs[i]} {vs[j]}")
            pts = {(r[j], r[i]) for r in data}
            q = _layer(sp, "s0")["pts"]
            assert len(q) == 400 and sp["sampling"]["shown"] == 400
            for x in q:
                assert (x[0], x[1]) in pts
            c.n += len(q)
    elif name == "mediation2":
        names = [r[0] for r in ref["med_sem_names"]]
        b, V = ref["med_sem_b"][0], ref["med_sem_V"]
        j = {n: i for i, n in enumerate(names)}
        ols = {}
        for eq, regs in (("dig", ["size", "lev"]), ("inno", ["size", "lev"]), ("perf", ["dig", "inno", "size", "lev"])):
            ob = ref[f"med_ols_{eq}_b"][0]
            for t, v in zip(regs, ob):
                ols[f"{eq}:{t}"] = v
        for e in spec["edges"]:
            est = e["est"]
            c.eq(est["b"], ols[e["id"]], f"{e['id']} = OLS", 1e-6)
            c.eq(est["b"], b[j[e["id"]]], f"{e['id']} b", TOL_EXACT)
            se = math.sqrt(V[j[e["id"]]][j[e["id"]]])
            c.eq(est["se"], se, f"{e['id']} se", 1e-10)
            c.eq(est["ll"], est["b"] - Z975 * se, "ll", 1e-8)
            c.eq(est["ul"], est["b"] + Z975 * se, "ul", 1e-8)
        eff = {f["key"]: f["est"] for f in spec["effects"]}
        ind, ise = _delta_prod(names, b, V, [("dig:size", "perf:dig"), ("inno:size", "perf:inno")])
        for key, (est, se) in {"indirect": (ind, ise),
                               "direct": (b[j["perf:size"]], math.sqrt(V[j["perf:size"]][j["perf:size"]])),
                               "indirect_dig": _delta_prod(names, b, V, [("dig:size", "perf:dig")]),
                               "indirect_inno": _delta_prod(names, b, V, [("inno:size", "perf:inno")])}.items():
            c.eq(eff[key]["b"], est, f"{key} b", 1e-10)
            c.eq(eff[key]["se"], se, f"{key} se (delta)", 1e-8)
            c.eq(eff[key]["ll"], est - Z975 * se, f"{key} ll", 1e-8)
            c.eq(eff[key]["ul"], est + Z975 * se, f"{key} ul", 1e-8)
        tot = b[j["perf:size"]] + ind
        c.eq(eff["total"]["b"], tot, "total", 1e-10)
        c.eq(spec["provenance"]["sample"]["n"], ref["med_sem_s"][0][0], "N", 0)
    elif name in ("path_sem1", "path_gsem"):
        names = [",".join(str(x) for x in r).replace("/:", "/") for r in ref[f"{name}_names"]]
        b, V = ref[f"{name}_b"][0], ref[f"{name}_V"]
        j = {n: i for i, n in enumerate(names)}
        for e in spec["edges"]:
            est = e["est"]
            c.eq(est["b"], b[j[e["id"]]], f"{e['id']} b", TOL_EXACT)
            if e.get("constrained"):
                assert est["se"] is None and est["b"] == 1.0
                continue
            se = math.sqrt(V[j[e["id"]]][j[e["id"]]])
            c.eq(est["se"], se, f"{e['id']} se", 1e-10)
            if e["kind"] == "path":
                c.eq(est["ll"], est["b"] - Z975 * se, "ll", 1e-8)
                c.eq(est["ul"], est["b"] + Z975 * se, "ul", 1e-8)
        if name == "path_sem1":
            eff = {f["key"]: f["est"] for f in spec["effects"]}
            for item in ("q1", "q2", "q3"):
                assert f"indirect:{item}:Culture" not in eff
            for item in ("p1", "p2", "p3"):
                for src in ("Culture", "dig"):
                    key = f"indirect:{item}:{src}"
                    est, se = _delta_prod(names, b, V, [(f"Perf:{src}", f"{item}:Perf")])
                    c.eq(eff[key]["b"], est, f"{key} b", 1e-10)
                    if item == "p1":    # the scale item: loading fixed at 1, so the SE is that of the path
                        c.eq(eff[key]["se"], math.sqrt(V[j[f"Perf:{src}"]][j[f"Perf:{src}"]]), f"{key} se", 1e-8)
                    else:
                        c.eq(eff[key]["se"], se, f"{key} se (delta)", 1e-8)
            assert len(eff) == 6, sorted(eff)
        else:
            assert spec["effects"] == [] and any(w["code"] == "gsem_paths_only" for w in spec["warnings"])
    elif name in ("network_dir", "network_undir"):
        data = ref[name]
        directed = name == "network_dir"
        ties: dict[tuple, list[float]] = {}
        for r in data:
            a, b2 = str(r[0]), str(r[1])
            if a == b2:
                continue
            if not directed and b2 < a:
                a, b2 = b2, a
            ties.setdefault((a, b2), []).append(r[2] if directed else 1.0)
        got = {(e["from"], e["to"]): e for e in spec["edges"]}
        assert set(got) == set(ties), (c.case, len(got), len(ties))
        for k, ws in ties.items():
            c.eq(got[k]["weight"], math.fsum(ws), f"weight {k}")
            c.eq(got[k]["k"], len(ws), f"count {k}", 0)
        deg: dict[str, list[float]] = {}
        for (a, b2), ws in ties.items():
            deg.setdefault(a, [0, 0, 0.0])
            deg.setdefault(b2, [0, 0, 0.0])
            deg[a][0] += 1
            deg[b2][1] += 1
            deg[a][2] += math.fsum(ws)
            deg[b2][2] += math.fsum(ws)
        assert {n["id"] for n in spec["nodes"]} == set(deg)
        for n in spec["nodes"]:
            o, i_, s = deg[n["id"]]
            c.eq(n["stats"]["degree"], o + i_, f"degree {n['id']}", 0)
            c.eq(n["stats"]["strength"], s, f"strength {n['id']}")
            if directed:
                c.eq(n["stats"]["out"], o, "out", 0)
                c.eq(n["stats"]["in"], i_, "in", 0)
    else:
        raise KeyError(name)
    assert c.n > 0, name
    return c.n

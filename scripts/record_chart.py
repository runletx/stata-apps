"""Record Chart Kit results with real Stata (needs a local Stata 18 + reghdfe).

    .venv\Scripts\python.exe scripts\record_chart.py

Writes
* ``src/stata_apps/mock_data/chart.json.gz``: raw recipe results of the cases in tests/ck_reference.py on
  ``tests/data/tk_firms.csv`` + ck_setup.do, for the Mock engine (anything else is answered "not recorded");
* ``src/stata_apps/mock_data/graph_demo.svg`` / ``.png``: one Stata graph (with a Chinese title) for the Graph
  Viewer in the Mock engine (``python scripts/record_chart.py graph`` re-records only this);
* ``tests/golden/chart_specs.json``: the ChartSpecs built from these recordings, for the frontend unit tests
  (``python scripts/record_chart.py specs`` rebuilds only this, no Stata needed);
* ``tests/golden/chart_reference.json``: the independent reference numbers of the same cases (see
  tests/ck_reference.py), so tests/test_chartkit_mock.py can check the Mock's charts without Stata;
* the B batch the same way: cases in tests/ck_reference_b.py, ``tests/golden/chart_specs_b.json`` and
  ``tests/golden/chart_reference_b.json`` (``python scripts/record_chart.py check-b`` only runs and compares the B
  cases, writing nothing).
Every case is compared with its reference here as well; the script stops on the first difference.
"""

from __future__ import annotations

import gzip
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import ck_reference as ck  # noqa: E402
import ck_reference_b as ckb  # noqa: E402
from stata_apps.kit import chart_guard, chart_ops, charts, ops  # noqa: E402

DATA = (ROOT / "tests" / "data").as_posix()
SETUP = f"""clear all
import delimited using "{DATA}/tk_firms.csv", clear asdouble
do "{DATA}/tk_firms_setup.do"
do "{DATA}/ck_setup.do"
do "{DATA}/ck_b_setup.do"
"""


def key(kind: str, args: dict) -> str:
    o = chart_guard.validate_chart(kind, dict(args))
    return json.dumps({"recipe": "chart", **o}, sort_keys=True, separators=(",", ":"))


GRAPH = """twoway (scatter margin size if mod(_n, 6) == 0, msize(vsmall)) (qfit margin size), name(ck_demo, replace) ///
    title("营业利润率与企业规模 / Margin vs size") legend(order(1 "观测 Observed" 2 "二次拟合 Quadratic fit"))
"""


def record_graph(w) -> None:
    from stata_apps import core_ops

    r = w.run_capture(GRAPH, echo=False, limit=20000)
    assert r["rc"] == 0, r
    d = ROOT / "src" / "stata_apps" / "mock_data"
    for fmt, width in (("svg", None), ("png", 1600)):
        core_ops.graph(w, {"action": "export", "name": "ck_demo", "path": str(d / f"graph_demo.{fmt}"), "format": fmt,
                           "width": width})
        print(f"graph: {d / f'graph_demo.{fmt}'} ({(d / f'graph_demo.{fmt}').stat().st_size} bytes)")


def load_chart_cache_clear() -> None:
    from stata_apps.mock_engine import load_chart

    load_chart.cache_clear()


def golden_specs() -> None:
    """ChartSpecs of the Mock recordings (no Stata): frontend/src/chartkit/chartspec.test.ts draws them."""
    _golden(ck.CASES, "chart_specs.json")
    _golden(ckb.CASES_B, "chart_specs_b.json")
    node_geometry()


def node_geometry() -> None:
    """The Stata twin's node-and-edge geometry (node sizes, positions, edge ends, label points) for the golden
    diagrams: frontend/src/chartkit/chartspecB.test.ts checks that the paper SVG twin computes the same numbers."""
    from stata_apps.kit import chart_export_b as xb

    specs = json.loads((ROOT / "tests" / "golden" / "chart_specs_b.json").read_text(encoding="utf-8"))
    out = {}
    for item in specs:
        sp = item["spec"]
        if sp["kind"] != "chart.node_edge":
            continue
        for size in ("single", "double"):
            g = xb.node_geom(sp, "en", size)
            out[f"{item['name']}|{size}"] = {
                "geom": {k: list(v) for k, v in g.items()}, "pos": xb.node_pos(sp, "en", size),
                "edges": [{k: el[k] for k in ("x1", "y1", "x2", "y2", "cx", "cy", "lx", "ly")} | {"id": el["e"]["id"],
                          "label": xb.edge_label(el["e"], True), "la": el.get("la", 0)}
                         for el in xb.edge_layout(sp, "en", size)]}
    p = ROOT / "tests" / "golden" / "node_geometry.json"
    p.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    print(f"node geometry: {p} ({p.stat().st_size} bytes)")


def _golden(cases: dict, fname: str) -> None:
    from stata_apps.mock_engine import load_chart

    rec = load_chart()["recipes"]
    out = []
    for name, (targs, _) in cases.items():
        kind, a = ck.recipe_args(targs)
        spec, _ = charts.chart_spec(json.loads(json.dumps(rec[key(kind, a)])), session_id="golden", epoch=1)
        spec["id"] = f"golden-{name}"
        spec["results_id"] = None
        spec.pop("rerun_code", None)
        out.append({"name": name, "spec": spec})
    p = ROOT / "tests" / "golden" / fname
    p.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"specs: {p} ({p.stat().st_size} bytes)")


def main() -> None:
    if sys.argv[1:] == ["specs"]:
        golden_specs()
        return
    from stata_apps.worker import StataWorker

    w = StataWorker()
    w.init()
    r = w.run_capture(SETUP, echo=False, limit=20000)
    assert r["rc"] == 0, r
    check_b = sys.argv[1:] == ["check-b"]
    if not check_b:
        record_graph(w)
    if sys.argv[1:] == ["graph"]:
        return
    out = Path(tempfile.mkdtemp(prefix="ck_ref_"))
    outb = Path(tempfile.mkdtemp(prefix="ck_refb_"))
    if not check_b:
        r = w.run_capture(ck.reference_code(out), echo=False, limit=200000)
        assert r["rc"] == 0, r
    r = w.run_capture(ckb.reference_code(outb), echo=False, limit=200000)
    assert r["rc"] == 0, r["output"][-3000:]
    ref = ck.load(out)
    refb = ckb.load(outb)
    rec = {"recipes": {}, "vars": ops.run(w, {"recipe": "vars"}), "estimates": ops.run(w, {"recipe": "estimates"})}
    total = 0
    todo = ([] if check_b else [(n, c, ref, ck.compare) for n, c in ck.CASES.items()]) +         [(n, c, refb, ckb.compare) for n, c in ckb.CASES_B.items()]
    for name, (targs, _), rf, cmp in todo:
        kind, a = ck.recipe_args(targs)
        o = chart_guard.validate_chart(kind, dict(a))
        raw = chart_ops.run(w, {"recipe": "chart", **o})
        if (raw.get("meta") or {}).get("filename"):  # no local paths in the package
            raw["meta"]["filename"] = Path(raw["meta"]["filename"]).name
        if (raw.get("reg") or {}).get("meta", {}).get("filename"):
            raw["reg"]["meta"]["filename"] = Path(raw["reg"]["meta"]["filename"]).name
        rec["recipes"][key(kind, a)] = raw
        spec, _ = charts.chart_spec(json.loads(json.dumps(raw)), session_id="golden", epoch=1)
        n = cmp(name, spec, rf)
        total += n
        print(f"{name:24s} {n:6d} numbers OK")
    if check_b:
        print(f"B batch: {total} numbers checked (nothing written)")
        return
    mock = ROOT / "src" / "stata_apps" / "mock_data" / "chart.json.gz"
    with gzip.open(mock, "wt", encoding="utf-8") as fh:
        json.dump(rec, fh, ensure_ascii=False, separators=(",", ":"))
    gold = ROOT / "tests" / "golden" / "chart_reference.json"
    gold.write_text(json.dumps(ref, separators=(",", ":")), encoding="utf-8")
    (ROOT / "tests" / "golden" / "chart_reference_b.json").write_text(json.dumps(refb, separators=(",", ":")),
                                                                      encoding="utf-8")
    load_chart_cache_clear()
    golden_specs()
    print(f"mock: {mock} ({mock.stat().st_size} bytes); reference: {gold} ({gold.stat().st_size} bytes); "
          f"{total} numbers checked")


if __name__ == "__main__":
    main()

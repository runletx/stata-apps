"""Chart Kit B batch and node-and-edge diagrams with the Mock engine (no Stata; runs in CI).

* the 21 recorded B-batch charts (real Stata recordings) are checked number by number against the stored
  independent reference (tests/golden/chart_reference_b.json, tests/ck_reference_b.py);
* security: unknown options / values, bad names, injection-shaped ``if`` and out-of-range numbers of the new kinds
  are refused before anything runs; a mediation diagram is re-fitted by the panel only with the fixed template
  (variable roles, level, restricted if);
* exports: chart-data CSV of every new kind read back; the paper-figure do-file text replays the recipe and asserts;
* the deterministic layouts: the same data give the same positions (network force layout, path layers);
* the text reply carries the effects and paths (the model can quote them).
"""

from __future__ import annotations

import asyncio
import csv
import io
import json

import pytest

import ck_reference_b as ckb
from helpers import MOCK_ENV, ROOT, call, mcp_client, text_of

pytestmark = pytest.mark.mock
GOLD = json.loads((ROOT / "tests" / "golden" / "chart_reference_b.json").read_text(encoding="utf-8"))


def _session(fn):
    async def go():
        stray: list = []
        async with mcp_client("ckb-mock", stray, MOCK_ENV) as c:
            out = await fn(c)
        assert not stray, stray
        return out
    return asyncio.run(go())


async def chart(c, args, ok=True):
    r, sc = await call(c, "stata_chart", {**args, "mode": "panel"})
    if ok:
        assert not r.is_error, text_of(r)[-2000:]
    return r, sc


def test_b_recorded_charts_match_the_reference():
    async def go(c):
        n = 0
        for name, (a, _) in ckb.CASES_B.items():
            _, sc = await chart(c, a)
            assert sc["spec"]["warnings"][0]["code"] == "mock"
            n += ckb.compare(name, sc["spec"], GOLD)
        return n

    assert _session(go) > 3500


BAD_B = [
    ({"kind": "box", "y": ["size", "lev"], "over": "soe"}, "not both"),
    ({"kind": "band", "x": "bt", "options": {"lo": "blo"}}, "hi"),
    ({"kind": "band", "x": "bt", "options": {"lo": "blo", "hi": "bhi; erase x"}}, "name"),
    ({"kind": "area", "y": "slack", "x": "year"}, "over"),
    ({"kind": "area", "y": "slack", "x": "year", "over": "region", "stat": "median"}, "stat"),
    ({"kind": "spike", "y": "perf", "x": "year", "stat": "p99"}, "stat"),
    ({"kind": "step", "options": {"source": "km"}, "y": "perf"}, "does not take"),
    ({"kind": "step", "options": {"source": "km", "level": 120}}, "level"),
    ({"kind": "heatmap", "y": ["size"]}, "between 2 and 12"),
    ({"kind": "heatmap", "options": {"rows": "industry", "cols": "industry"}}, "different"),
    ({"kind": "heatmap", "options": {"rows": "industry", "cols": "region", "stat": "max"}}, "stat"),
    ({"kind": "pie", "y": "slack"}, "over"),
    ({"kind": "facet", "y": "size", "options": {"of": "pie", "by": "region"}}, "of"),
    ({"kind": "facet", "y": "size", "options": {"of": "histogram", "by": "region", "kernel": "gaussian"}}, "unknown"),
    ({"kind": "facet", "y": "margin", "x": "size", "fit": "lowess", "options": {"of": "scatter", "by": "soe"}}, "lowess"),
    ({"kind": "facet", "y": ["a", "b", "c", "d", "e", "f"], "options": {"of": "matrix"}}, "between 2 and 5"),
    ({"kind": "mediation", "y": "perf", "x": "size", "options": {"mediators": ["dig", "inno", "q1", "q2"]}}, "between 1 and 3"),
    ({"kind": "mediation", "y": "perf", "x": "size", "options": {"mediators": ["perf"]}}, "different"),
    ({"kind": "mediation", "y": "perf", "x": "size", "options": {"mediators": ["dig"], "controls": ["`x'"]}}, "name"),
    ({"kind": "path", "estimates": ["sem1", "gsem1"]}, "one stored"),
    ({"kind": "path", "estimates": "sem1", "if_": "soe == 1"}, "if_"),
    ({"kind": "path", "estimates": "sem; regress y x"}, "name"),
    ({"kind": "network", "options": {"from": "ego", "to": "ego"}}, "different"),
    ({"kind": "network", "options": {"from": "ego", "to": "alter", "directed": "yes"}}, "true or false"),
    ({"kind": "network", "options": {"from": "ego", "to": "alter"}, "if_": "tie > 0, replace"}, "if"),
    ({"kind": "box", "y": "size", "options": {"cmd": "graph box"}}, "unknown option"),
]


def test_b_security_refusals_and_no_refit():
    async def go(c):
        for args, frag in BAD_B:
            r, sc = await chart(c, args, ok=False)
            assert r.is_error, args
            assert frag.lower() in text_of(r).lower(), (args, text_of(r))
        _, sc = await chart(c, ckb.CASES_B["mediation2"][0])
        sp, sid = sc["spec"], sc["session_id"]
        # the panel may re-fit a mediation diagram with the fixed sem template; only the
        # variable roles, the level and the restricted if can change, every name is checked, nothing else passes
        r, sc2 = await call(c, "kit_data", {"spec_id": sp["id"], "session_id": sid, "patch": {}})
        assert not r.is_error and sc2["spec"]["recipe"] == "mediation", text_of(r)
        for patch, frag in (({"options": {"vce": "bootstrap"}}, "cannot change options"),
                            ({"vce": "robust"}, "cannot change vce"), ({"cmd": "sem (a <- b), method(adf)"}, "cannot change cmd"),
                            ({"mediators": ["dig;shell"]}, "not allowed"), ({"mediators": ["dig", "inno", "q1", "q2"]}, "between 1 and 3"),
                            ({"controls": ["lev", "roa", "q1", "q2", "q3", "p1", "p2"]}, "between 1 and 6"),
                            ({"x": "perf"}, "different variables"), ({"mediators": []}, "at least 1"),
                            ({"if_": "size > 1) , method(adf"}, ""), ({"level": 120}, "level")):
            r, sc2 = await call(c, "kit_data", {"spec_id": sp["id"], "session_id": sid, "patch": patch})
            assert r.is_error and sc2["status"] == "invalid_arguments", patch
            assert frag.lower() in text_of(r).lower(), (patch, text_of(r))
        _, sc = await chart(c, ckb.CASES_B["box_over"][0])
        r, sc2 = await call(c, "kit_data", {"spec_id": sc["spec"]["id"], "session_id": sid, "patch": {"mediators": ["x"]}})
        assert r.is_error and sc2["status"] == "invalid_arguments"   # not a key of a box plot
        return True

    _session(go)


def test_b_exports_text_reply_and_deterministic_layout():
    async def go(c):
        out = {}
        for name in ("box_over", "km_soe", "heat_mean", "pie_count", "facet_hist", "mediation2", "path_sem1", "network_dir"):
            r, sc = await chart(c, ckb.CASES_B[name][0])
            sp, sid = sc["spec"], sc["session_id"]
            r2, ex = await call(c, "kit_export", {"spec_id": sp["id"], "format": "csv", "session_id": sid})
            assert not r2.is_error, text_of(r2)
            rows = list(csv.DictReader(io.StringIO(ex["text"].lstrip("﻿"))))
            assert rows, name
            r3, do = await call(c, "kit_export", {"spec_id": sp["id"], "format": "do", "session_id": sid, "lang": "zh"})
            assert not r3.is_error and "assert" in do["text"] and "图上的数字" in do["text"], name
            out[name] = (sp, rows, do["text"], text_of(r))
        sp, rows, do, txt = out["mediation2"]
        assert "Indirect effect:" in txt and "estat teffects" in txt and "Path size -> dig" in txt
        assert "sem (dig <- size lev) (inno <- size lev) (perf <- dig inno size lev), nocapslatent" in do
        assert sum(1 for x in rows if x["layer"] == "effect") == 5
        sp, rows, do, txt = out["path_sem1"]
        assert "quietly sem (Culture -> q1 q2 q3)" in do and 'colnumb(r(table), "Perf:Culture")' in do
        sp, rows, do, _ = out["box_over"]
        assert "summarize size if !missing(size) & industry == 1, detail" in do
        assert sum(1 for x in rows if x["type"] == "box") == len(sp["groups"])
        sp, rows, do, _ = out["km_soe"]
        assert "sts generate __s = s __lb = lb(s) __ub = ub(s), by(soe) level(95.0)" in do
        sp, rows, do, _ = out["network_dir"]
        assert sum(1 for x in rows if x["layer"] == "edge") == len(sp["edges"])
        assert 'assert ego[1] == "F01"' in do
        # the same data always give the same layout
        r, sc = await chart(c, ckb.CASES_B["network_dir"][0])
        assert [n["pos"] for n in sc["spec"]["nodes"]] == [n["pos"] for n in sp["nodes"]]
        return True

    _session(go)


def test_layouts_are_deterministic_and_inside_the_page():
    from stata_apps.kit import graph_layout as gl

    nodes = [f"n{i}" for i in range(40)]
    edges = [(nodes[i], nodes[(i * 7 + 3) % 40], 1.0) for i in range(40)] + [(nodes[i], nodes[(i + 1) % 40], 2.0) for i in range(40)]
    a, b = gl.force(nodes, edges), gl.force(nodes, edges)
    assert a == b
    assert all(0 <= x <= 1 and 0 <= y <= 1 for x, y in a.values())
    assert len({(round(x, 3), round(y, 3)) for x, y in a.values()}) == 40   # no two nodes on top of each other
    p = gl.layered(["L", "a", "b", "c", "x", "Y"], [("L", "a"), ("L", "b"), ("L", "c"), ("x", "Y"), ("L", "Y")], {"L", "Y"})
    assert p["L"][0] < p["Y"][0] and p["a"][0] < p["L"][0]          # items left of their exogenous latent
    assert p == gl.layered(["L", "a", "b", "c", "x", "Y"], [("L", "a"), ("L", "b"), ("L", "c"), ("x", "Y"), ("L", "Y")], {"L", "Y"})
    m = gl.mediation("x", "y", ["m1", "m2"])
    assert m["m1"][1] < m["x"][1] < m["m2"][1]

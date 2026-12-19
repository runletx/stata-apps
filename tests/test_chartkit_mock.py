"""Chart Kit with the Mock engine (no Stata; runs in CI).

* the 18 recorded charts (real Stata recordings, scripts/record_chart.py) are checked number by number against
  the stored independent reference (tests/golden/chart_reference.json, tests/ck_reference.py);
* a panel recipe change (kit_data) re-runs without the model; the session gate;
* security: unknown kinds / options / option values, bad variable names, injection-shaped ``if``, numbers outside
  their range and a point_interval that would need a model fit are refused before anything runs;
* exports: chart-data CSV read back, SVG / PNG written only when they really are SVG / PNG, PDF refused in Mock
  (no Stata to draw it), the paper-figure do-file text;
* the text reply names the method, N and the sampling.
"""

from __future__ import annotations

import asyncio
import base64
import csv
import io
import json

import pytest

import ck_reference as ck
from helpers import ARTIFACTS, MOCK_ENV, ROOT, call, mcp_client, text_of

pytestmark = pytest.mark.mock
GOLD = json.loads((ROOT / "tests" / "golden" / "chart_reference.json").read_text(encoding="utf-8"))


def _session(fn):
    async def go():
        stray: list = []
        async with mcp_client("ck-mock", stray, MOCK_ENV) as c:
            out = await fn(c)
        assert not stray, stray
        return out
    return asyncio.run(go())


async def chart(c, args, ok=True):
    r, sc = await call(c, "stata_chart", {**args, "mode": "panel"})
    if ok:
        assert not r.is_error, text_of(r)[-2000:]
    return r, sc


def test_recorded_charts_match_the_reference():
    async def go(c):
        n = 0
        for name, (a, _) in ck.CASES.items():
            _, sc = await chart(c, a)
            sp = sc["spec"]
            assert sp["warnings"][0]["code"] == "mock"
            n += ck.compare(name, sp, GOLD)
        return n

    n = _session(go)
    assert n > 6000


def test_panel_rerun_gate_and_not_recorded():
    async def go(c):
        _, sc = await chart(c, ck.CASES["fit_linear"][0])
        sp, sid = sc["spec"], sc["session_id"]
        assert sp["fit"]["method"] == "linear" and sp["results_id"]
        r, sc2 = await call(c, "kit_data", {"spec_id": sp["id"], "session_id": sid, "patch": {"fit": "quadratic"}})
        assert not r.is_error and sc2["spec"]["fit"]["turning_point"]["b"] is not None
        ck.compare("fit_quadratic", sc2["spec"], GOLD)
        r, sc3 = await call(c, "kit_data", {"spec_id": sp["id"], "session_id": "other-session", "patch": {}})
        assert r.is_error and sc3["status"] == "session_reset"
        r, sc4 = await call(c, "kit_data", {"spec_id": sp["id"], "session_id": sid, "patch": {"bins": 5}})
        assert r.is_error and sc4["status"] == "invalid_arguments"   # not an option of a line chart
        r, _ = await chart(c, {"kind": "histogram", "y": "lev"}, ok=False)
        assert r.is_error and "not recorded" in text_of(r)
        r, sc5 = await call(c, "kit_vars", {"session_id": sid})
        assert "margin" in {v["name"] for v in sc5["vars"]}
        r, sc6 = await call(c, "kit_estimates", {"session_id": sid})
        assert {"m1", "m2", "m3"} <= set(sc6["names"])
        return True

    _session(go)


BAD = [
    ({"kind": "contour", "y": "size"}, "kind"),   # (pie became a B-batch kind; contour is not offered)
    ({"kind": "histogram", "y": "size", "options": {"colour": "red"}}, "unknown option"),
    ({"kind": "histogram", "y": "size", "options": {"scale": "log"}}, "scale"),
    ({"kind": "histogram", "y": "size", "options": {"bins": 100000}}, "bins"),
    ({"kind": "histogram", "y": "size", "options": {"bins": 10, "width": 1}}, "bins or width"),
    ({"kind": "density", "y": "size", "options": {"kernel": "epan; erase x"}}, "kernel"),
    ({"kind": "density", "y": "size", "options": {"bwidth": -1}}, "bwidth"),
    ({"kind": "line", "y": "margin", "x": "size", "fit": "cubic"}, "fit.method"),
    ({"kind": "line", "y": "margin", "x": "size", "fit": {"method": "spline", "knots": 12}}, "knots"),
    ({"kind": "line", "y": "margin", "x": "size", "fit": {"method": "lpoly", "cmd": "x"}}, "unknown fit option"),
    ({"kind": "line", "y": ["margin", "lev"], "x": "size", "fit": "linear"}, "exactly one y"),
    ({"kind": "scatter", "y": "a b", "x": "size"}, "name"),
    ({"kind": "scatter", "y": "size*", "x": "lev"}, "name"),
    ({"kind": "scatter", "y": "`x'", "x": "lev"}, "name"),
    ({"kind": "scatter", "y": "margin", "x": "size", "options": {"max_points": 10**7}}, "max_points"),
    ({"kind": "scatter", "y": "margin", "x": "size", "if_": "1 == 1; erase \"x\""}, "if"),
    ({"kind": "scatter", "y": "margin", "x": "size", "if_": "size > `=1'"}, "if"),
    ({"kind": "scatter", "y": "margin", "x": "size", "if_": "size > 0, replace"}, "if"),
    ({"kind": "scatter", "y": "margin", "x": "size", "if_": "${x} > 1"}, "if"),
    ({"kind": "bar", "y": "size", "stat": "median", "options": {"ci": True}}, "only available"),
    ({"kind": "bar", "y": "size", "options": {"level": 120}}, "level"),
    ({"kind": "point_interval", "estimates": ["m1"], "y": "size"}, "never fits a model"),
    ({"kind": "point_interval", "estimates": ["m1"], "if_": "soe == 1"}, "estimation sample"),
    ({"kind": "point_interval", "estimates": ["m1", "m2", "m3", "m4", "m5"]}, "1 to 4"),
    ({"kind": "point_interval", "estimates": ["m1"], "options": {"keep": ["size; drop _all"]}}, "keep"),
    ({"kind": "point_interval", "estimates": ["regress size"]}, "name"),
]


def test_security_refusals():
    async def go(c):
        for args, frag in BAD:
            r, sc = await chart(c, args, ok=False)
            assert r.is_error, args
            assert sc.get("status") in ("invalid_arguments", None), (args, sc)
            t = text_of(r)
            assert frag.lower() in t.lower(), (args, t)
        return True

    _session(go)


def test_exports_and_text_reply():
    async def go(c):
        r, sc = await chart(c, ck.CASES["scatter_sampled"][0])
        sp, sid = sc["spec"], sc["session_id"]
        t = text_of(r)
        assert "Showing 500 of 1,920 points" in t and "Linear fit" in t and "N = 1,920" in t
        r, ex = await call(c, "kit_export", {"spec_id": sp["id"], "format": "csv", "session_id": sid})
        assert not r.is_error
        rows = list(csv.DictReader(io.StringIO(ex["text"].lstrip("﻿"))))
        assert sum(1 for x in rows if x["layer"] == "s0") == 500
        assert sum(1 for x in rows if x["layer"] == "fit") == 100
        assert sum(1 for x in rows if x["layer"] == "fit_ci") == 100
        out = ARTIFACTS / "ck-mock-export"
        out.mkdir(parents=True, exist_ok=True)
        for f in out.iterdir():
            f.unlink()
        svg = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10"/></svg>'
        r, ex = await call(c, "kit_export", {"spec_id": sp["id"], "format": "svg", "session_id": sid, "write": True,
                                             "path": str(out / "f.svg"), "figure": svg})
        assert not r.is_error and (out / "f.svg").read_text(encoding="utf-8") == svg
        r, ex = await call(c, "kit_export", {"spec_id": sp["id"], "format": "svg", "session_id": sid, "write": True,
                                             "path": str(out / "f.svg"), "figure": svg})
        assert r.is_error  # never overwrites unless asked
        r, ex = await call(c, "kit_export", {"spec_id": sp["id"], "format": "svg", "session_id": sid, "write": True,
                                             "path": str(out / "g.svg"), "figure": "<script>alert(1)</script>"})
        assert r.is_error and not (out / "g.svg").exists()
        png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64).decode()
        r, ex = await call(c, "kit_export", {"spec_id": sp["id"], "format": "png", "session_id": sid, "write": True,
                                             "path": str(out / "f.png"), "figure": png})
        assert not r.is_error and (out / "f.png").read_bytes().startswith(b"\x89PNG")
        r, ex = await call(c, "kit_export", {"spec_id": sp["id"], "format": "png", "session_id": sid, "write": True,
                                             "path": str(out / "h.png"), "figure": base64.b64encode(b"GIF89a").decode()})
        assert r.is_error and not (out / "h.png").exists()
        r, ex = await call(c, "kit_export", {"spec_id": sp["id"], "format": "pdf", "session_id": sid, "write": True,
                                             "path": str(out / "f.pdf")})
        assert r.is_error and "Mock" in text_of(r)
        r, ex = await call(c, "kit_export", {"spec_id": sp["id"], "format": "docx", "session_id": sid})
        assert r.is_error  # table formats are not chart formats
        r, ex = await call(c, "kit_export", {"spec_id": sp["id"], "format": "do", "session_id": sid, "lang": "zh"})
        assert not r.is_error
        do = ex["text"]
        assert "set seed 20261212" in do and "sample 500, count" in do and "twoway" in do and "assert" in do
        assert "set type double" in do
        return True

    _session(go)


def test_graph_viewer_mock():
    demo = (ROOT / "src" / "stata_apps" / "mock_data" / "graph_demo.svg").read_bytes()

    async def go(c):
        r, sc = await call(c, "stata_graph_view", {"mode": "panel"})
        assert not r.is_error, text_of(r)
        sp, sid = sc["spec"], sc["session_id"]
        assert sp["kind"] == "graph.native" and sp["name"] == "ck_demo" and sp["graphs"] == ["ck_demo"]
        assert sp["warnings"][0]["code"] == "mock"
        r, g = await call(c, "gv_render", {"name": "ck_demo", "format": "svg", "session_id": sid})
        assert not r.is_error and base64.b64decode(g["data_b64"]) == demo
        assert "营业利润率" in base64.b64decode(g["data_b64"]).decode("utf-8")
        r, g = await call(c, "gv_render", {"name": "ck_demo", "format": "png", "session_id": sid})
        assert not r.is_error and base64.b64decode(g["data_b64"]).startswith(b"\x89PNG")
        r, g = await call(c, "gv_list", {"session_id": sid})
        assert g["graphs"] == ["ck_demo"] and g["current"] == "ck_demo"
        for bad in ("nosuch", "a b", "g1; erase x", "`x'"):
            r, g = await call(c, "gv_render", {"name": bad, "session_id": sid})
            assert r.is_error, bad
            r, g = await call(c, "stata_graph_view", {"name": bad, "mode": "panel"})
            assert r.is_error and g["status"] == "invalid_arguments", bad
        out = ARTIFACTS / "gv-mock-export"
        out.mkdir(parents=True, exist_ok=True)
        for f in out.iterdir():
            f.unlink()
        r, ex = await call(c, "kit_export", {"spec_id": sp["id"], "format": "png", "session_id": sid})
        assert not r.is_error and ex["suggested_name"].startswith("ck_demo_")
        r, ex = await call(c, "kit_export", {"spec_id": sp["id"], "format": "svg", "session_id": sid, "write": True,
                                             "path": str(out / "g.svg")})
        assert not r.is_error and (out / "g.svg").read_bytes() == demo
        r, ex = await call(c, "kit_export", {"spec_id": sp["id"], "format": "svg", "session_id": sid, "write": True,
                                             "path": str(out / "g.svg")})
        assert r.is_error  # not overwritten
        r, ex = await call(c, "kit_export", {"spec_id": sp["id"], "format": "pdf", "session_id": sid, "write": True,
                                             "path": str(out / "g.pdf")})
        assert r.is_error and not (out / "g.pdf").exists()
        r, ex = await call(c, "kit_export", {"spec_id": sp["id"], "format": "csv", "session_id": sid})
        assert r.is_error  # not a graph format
        r, ex = await call(c, "kit_data", {"spec_id": sp["id"], "session_id": sid, "patch": {"name": "ck_demo"}})
        assert not r.is_error and ex["spec"]["name"] == "ck_demo"
        r, ex = await call(c, "kit_data", {"spec_id": sp["id"], "session_id": sid, "patch": {"y": "x"}})
        assert r.is_error and ex["status"] == "invalid_arguments"
        return True

    _session(go)

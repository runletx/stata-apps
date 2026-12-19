"""Diagram layout, palette and pickers without Stata.

* the Stata PDF twin of the node-and-edge geometry (chart_export_b.edge_layout, the same numbers as the paper SVG,
  tests/golden/node_geometry.json) has no overlaps for gsem1, sem1 and the mediation diagram: node boxes, edge
  labels, labels on nodes, labels off the page, edges through a node that is not one of their ends (#19);
* gsem1 is laid out as a triangle (graph_layout.layered): the direct path does not run through Digitalization;
* the Mock engine reports the same picker roles as real Stata: codes on few rows are ``other``, group codes carry
  their number of groups (#17).
"""

from __future__ import annotations

import asyncio
import json

import pytest

from helpers import MOCK_ENV, ROOT, call, mcp_client
from stata_apps.kit import chart_export_b as xb
from stata_apps.kit import graph_layout

pytestmark = pytest.mark.mock

SPECS = {s["name"]: s["spec"] for s in json.loads((ROOT / "tests" / "golden" / "chart_specs_b.json").read_text(encoding="utf-8"))}


def _overlaps(spec: dict, size: str, show_ci: bool) -> list[str]:
    z = xb.pubfig.SIZES[size]
    W, H = z["w"] * 72, z["h"] * 72
    ph = H - (z["note"] * 2.2 if spec["provenance"]["sample"].get("n") is not None else 4)
    pos, g = xb.node_pos(spec, "en", size), xb.node_geom(spec, "en", size)
    els = xb.edge_layout(spec, "en", size, show_ci)
    box = {i: ((p["x"] - g[i][0] / 2) * W, (p["y"] - g[i][1] / 2) * ph, (p["x"] + g[i][0] / 2) * W,
               (p["y"] + g[i][1] / 2) * ph) for i, p in pos.items()}
    labs = []
    for el in els:
        t = xb.edge_label(el["e"], show_ci)
        tw, th = len(t) * z["note"] * 0.55 + 3, z["note"] * 1.4
        labs.append((el["e"]["id"], (el["lx"] * W - tw / 2, el["ly"] * ph - th / 2, el["lx"] * W + tw / 2, el["ly"] * ph + th / 2)))
    out = []
    ids = list(box)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if xb.box_overlap(box[a], box[b]) > 0.01:
                out.append(f"node {a} / node {b}")
    for i, (ea, la) in enumerate(labs):
        for eb, lb in labs[i + 1:]:
            if xb.box_overlap(la, lb) > 0.01:
                out.append(f"label {ea} / label {eb}")
        for n in ids:
            if xb.box_overlap(la, box[n]) > 0.01:
                out.append(f"label {ea} / node {n}")
        if la[0] < -0.5 or la[1] < -0.5 or la[2] > W + 0.5 or la[3] > ph + 0.5:
            out.append(f"label {ea} off the page")
    for el in els:
        pts = [(x * W, y * ph) for x, y in xb.edge_points(el)]
        for n in ids:
            if n in (el["e"]["from"], el["e"]["to"]):
                continue
            if any(xb.seg_hits_box(*pts[k], *pts[k + 1], box[n]) for k in range(len(pts) - 1)):
                out.append(f"edge {el['e']['id']} through node {n}")
    return out


@pytest.mark.parametrize("name", ["path_gsem", "path_sem1", "mediation2"])
@pytest.mark.parametrize("size", ["single", "double"])
@pytest.mark.parametrize("show_ci", [True, False])
def test_stata_twin_diagram_has_no_overlaps(name, size, show_ci):
    assert _overlaps(SPECS[name], size, show_ci) == []


def test_gsem1_is_a_triangle():
    pos = graph_layout.layered(["dig", "perf", "size"], [("size", "dig"), ("dig", "perf"), ("size", "perf")], set())
    assert pos["size"][1] == pos["perf"][1] and pos["dig"][1] < pos["size"][1] - 0.4
    assert pos["size"][0] < pos["dig"][0] < pos["perf"][0]


def test_mock_roles_match_real_stata():
    async def go():
        stray: list = []
        async with mcp_client("diagram-layout-mock", stray, MOCK_ENV) as c:
            _, v = await call(c, "kit_vars", {})
        assert not stray, stray
        return {x["name"]: x for x in v["vars"]}

    V = asyncio.run(go())
    assert V["industry"]["role"] == "category" and V["industry"]["levels"] == 8
    assert V["soe"]["levels"] == 2
    for n in ("bg", "event", "bt", "tie"):
        if n in V:
            assert V[n]["role"] == "other", n

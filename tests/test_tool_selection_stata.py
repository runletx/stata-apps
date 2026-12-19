""" With real Stata: variable roles for the panel's pickers, and the Graph Viewer hint read from graph describe.

* kit_vars gives each variable a role: the xtset panel / time variables are id / time, group codes (value label or
  whole numbers with few values) are category, measured variables continuous (the bar chart's value picker lists
  only those, so `firm`, `year` and `industry` are not offered as "mean of ...");
* stata_graph_view on a graph the model drew with `graph box` names stata_chart kind box (from r(command)), and
  neither r() nor the current graph is changed by reading it;
* a bar chart of soe by soe is refused before Stata runs (no r(198) collapse error).
"""

from __future__ import annotations

import asyncio

import pytest

from helpers import ROOT, SERVER_ENV, call, mcp_client, text_of

pytestmark = pytest.mark.real_stata
DATA = (ROOT / "tests" / "data").as_posix()
SETUP = f'''clear all
import delimited using "{DATA}/tk_firms.csv", clear asdouble
do "{DATA}/tk_firms_setup.do"
do "{DATA}/ck_setup.do"
graph box size, over(industry) name(box_size, replace)
scatter size lev, name(g9, replace)
quietly summarize size'''


def test_roles_hint_and_same_variable():
    async def go():
        stray: list = []
        async with mcp_client("tool-selection-stata", stray, {**SERVER_ENV, "STATA_APPS_DEV": "1"}) as c:
            r, sc = await call(c, "stata_run", {"code": SETUP})
            assert sc["rc"] == 0, text_of(r)[-2000:]
            _, v = await call(c, "kit_vars", {})
            roles = {x["name"]: x["role"] for x in v["vars"]}
            r, gv = await call(c, "stata_graph_view", {"name": "box_size", "mode": "panel"})
            gv_text = text_of(r)
            _, gl = await call(c, "stata_graph", {"action": "list"})
            r, rr = await call(c, "stata_run", {"code": "display r(N)"})
            rn = text_of(r)
            r, bad = await call(c, "stata_chart", {"kind": "bar", "y": ["soe"], "over": "soe", "mode": "panel"})
        assert not stray, stray
        return roles, gv, gv_text, gl, rn, r, bad

    roles, gv, gv_text, gl, rn, r, bad = asyncio.run(go())
    assert roles["firm"] == "id" and roles["year"] == "time"
    assert roles["industry"] == "category" and roles["soe"] == "category"
    for n in ("resilience", "slack", "size", "lev", "roa", "margin"):
        assert roles[n] == "continuous", n
    assert gv["chart_kit_hint"]["kind"] == "box"
    assert "stata_chart kind box" in gv_text
    assert gl["current"] == "g9"          # reading the graph's command did not change the current graph
    assert "1920" in rn                   # r() of the user's last summarize survived
    assert r.is_error and "r(198)" not in bad["message"] and "不能是同一个变量" in bad["message_zh"]

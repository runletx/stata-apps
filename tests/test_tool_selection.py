"""Tool selection for the acceptance prompts.

In the run the model drew the B-batch charts itself (stata_run + stata_graph_view) because the
stata_chart schema it held was a day old. These checks make sure that what the server serves now leads a model to
stata_chart for every chart prompt of docs/验收清单-TableKit与ChartKit.md:

* the served stata_chart description names every acceptance prompt's chart in the words of the prompt, inside the
  entry of the right kind, and the served ``kind`` enum has that kind;
* stata_graph_view / stata_graph / stata_run descriptions send new charts to stata_chart; the server instructions
  list every kind;
* every stata_chart result ends with the list of kinds (results are never stale, descriptions can be), and an
  empty Graph Viewer points at stata_chart instead of "draw one with stata_run";
* the Graph Viewer hint maps the Stata commands the model used in the acceptance run to the kind that draws them;
* one variable in two roles (bar of soe by soe, x = y, ...) is refused before Stata runs, in English and Chinese.
"""

from __future__ import annotations

import asyncio

import pytest

import ck_reference_b as ckb
from helpers import MOCK_ENV, call, mcp_client, text_of
from stata_apps.kit import chart_guide
from stata_apps.kit.chart_guard import CHART_KINDS, validate_chart
from stata_apps.kit.guard import KitInputError

pytestmark = pytest.mark.mock

# (checklist number, prompt, expected kind, the words of the prompt that name the chart)
PROMPTS = [
    (4, "画 margin 对 size 的散点图，加二次项拟合", "scatter", ["散点图", "二次项拟合"]),
    (5, "画 size 的直方图，加正态曲线", "histogram", ["直方图", "正态曲线"]),
    (6, "按 industry 画 resilience 的均值柱状图，带置信区间", "bar", ["均值柱状图", "置信区间"]),
    (7, "画 m1 m2 m3 的系数图", "point_interval", ["系数图"]),
    (9, "按 industry 画 size 的箱线图", "box", ["箱线图"]),
    (10, "画区间带：横轴 bt，下沿 blo、上沿 bhi，中线 bm，按 bg 分两条", "band", ["区间带", "下沿", "上沿"]),
    (11, "按 region 画 slack 按年份的堆叠面积图，显示占比", "area", ["堆叠面积图", "占比"]),
    (12, "按 soe 画 Kaplan–Meier 生存曲线", "step", ["Kaplan–Meier", "生存曲线"]),
    (13, "画 perf 每年均值的针状图", "spike", ["针状图"]),
    (14, "用 stata_chart 画 size lev roa slack perf 的相关系数热力图", "heatmap", ["相关系数热力图"]),
    (15, "画 industry 和 region 的行百分比热力图", "heatmap", ["行百分比热力图"]),
    (16, "按 industry 画观测数的饼图", "pie", ["饼图"]),
    (17, "按 region 分面画 margin 对 size 的散点图，加二次项拟合", "facet", ["分面"]),
    (18, "画 size lev roa 的散点矩阵", "facet", ["散点矩阵"]),
    (19, "画 gsem1 的路径图", "path", ["路径图"]),
    (20, "做中介效应图：自变量 size，中介变量 dig 和 inno，因变量 perf", "mediation", ["中介效应图"]),
    (21, "画已保存模型 sem1 的路径图", "path", ["路径图"]),
    (22, "用 ego 和 alter 作边、tie 作权重画网络图", "network", ["网络图"]),
]


def _served():
    async def go():
        stray: list = []
        async with mcp_client("tool-selection", stray, MOCK_ENV) as c:
            tools = {t.name: t for t in (await c.list_tools()).tools}
            r, sc = await call(c, "stata_chart", {**next(iter(ckb.CASES_B.values()))[0], "mode": "panel"})
            gv = await c.call_tool("stata_graph_view", {"name": None, "mode": "panel"})
        assert not stray, stray
        return tools, (r, sc), gv
    return asyncio.run(go())


@pytest.fixture(scope="module")
def served():
    return _served()


def _entry(desc: str, kind: str) -> str:
    """The text of one kind's entry in the served description's index ("kind='box': ... ;" up to the next kind)."""
    start = desc.index(f"kind='{kind}': ")
    nxt = [desc.find(f"kind='{k}': ", start + 1) for k in CHART_KINDS]
    end = min([i for i in nxt if i > start] + [desc.index(" Details.", start)])
    return desc[start:end]


@pytest.mark.parametrize("num,prompt,kind,words", PROMPTS, ids=[f"#{p[0]}" for p in PROMPTS])
def test_every_acceptance_prompt_is_named_in_the_right_kind(served, num, prompt, kind, words):
    tools, _, _ = served
    chart = tools["stata_chart"]
    desc = chart.description
    enum = chart.input_schema["properties"]["kind"]["enum"]
    assert kind in enum
    entry = _entry(desc, kind)
    for w in words:
        assert w in prompt, (num, w)
        assert w in entry, f"#{num}: {w!r} is not in the description entry of kind {kind!r}: {entry}"


def test_descriptions_send_new_charts_to_stata_chart(served):
    tools, _, _ = served
    d = tools["stata_chart"].description
    assert "FIRST CHOICE" in d and "Do not draw these yourself" in d
    assert set(tools["stata_chart"].input_schema["properties"]["kind"]["enum"]) == set(CHART_KINDS)
    kind_doc = tools["stata_chart"].input_schema["properties"]["kind"].get("description", "")
    for zh in ("箱线图", "生存曲线", "热力图", "散点矩阵", "路径图", "中介效应图", "网络图"):
        assert zh in kind_doc
    opts = tools["stata_chart"].input_schema["properties"]["options"]["description"]
    for key in ("lo, hi", "source='km'", "rows", "of, by", "mediators", "standardized", "from, to"):
        assert key in opts
    gv = tools["stata_graph_view"].description
    assert "ALREADY EXISTS" in gv and "Not the way to make a new chart" in gv and "stata_chart" in gv
    assert "stata_chart" in tools["stata_graph"].description
    assert "stata_chart" in tools["stata_run"].description
    from stata_apps.server import INSTRUCTIONS, mcp
    assert mcp.instructions == INSTRUCTIONS
    for k in CHART_KINDS:
        assert k in INSTRUCTIONS


def test_results_name_the_kinds_and_the_empty_viewer_points_at_stata_chart(served):
    _, (r, sc), gv = served
    assert not r.is_error
    assert set(sc["chart_kinds"]) == set(CHART_KINDS)
    assert chart_guide.kinds_line() in text_of(r)
    assert "Kaplan-Meier" in chart_guide.kinds_line() and "scatter matrix" in chart_guide.kinds_line()
    t = text_of(gv)
    assert "draw one with stata_run" not in t.lower()


# the commands the model wrote in the acceptance run (Claude Code transcript, 2026-12-13)
ACCEPTANCE_RUN = [
    ("graph box size, over(industry) ytitle(\"Size\") name(box_size, replace)", "box"),
    ("twoway (rarea blo bhi bt if bg==0, sort) (line bm bt if bg==0, sort), name(band, replace)", "band"),
    ("sts graph, by(soe) risktable name(km_soe, replace)", "step"),
    ("twoway dropline perf year, base(0) name(perf_lollipop, replace)", "spike"),
    ("twoway (scatter industry region if bin==1, msymbol(square) msize(17))", "heatmap"),
    ("graph pie, over(industry) plabel(_all percent) name(ind_pie, replace)", "pie"),
    ("twoway (scatter margin size) (qfitci margin size), by(region, rows(1)) name(margin_by_region, replace)",
     "facet"),
    ("graph matrix size lev roa, half name(scatter_matrix, replace)", "facet"),
    ("twoway (pcarrowi 1.15 1.35 2.55 2.55), text(1 1 \"Size\") name(gsem1_path, replace)", "path"),
]


# graph describe's r(command) drops the leading `graph`
ACCEPTANCE_RUN += [("box size, over(industry) name(box_size, replace)", "box"), ("pie, over(industry)", "pie"),
                   ("matrix size lev roa, half", "facet")]


@pytest.mark.parametrize("cmd,kind", ACCEPTANCE_RUN)
def test_graph_viewer_hint_names_the_kind(cmd, kind):
    hint = chart_guide.hint_for_command(cmd)
    assert hint and kind in hint, (cmd, hint)


def test_no_hint_for_a_plain_scatter():
    assert chart_guide.hint_for_command("scatter y x") is None
    assert chart_guide.hint_for_command(None) is None


SAME_VAR = [
    ("bar", {"y": ["soe"], "over": "soe"}, "soe"),
    ("scatter", {"y": "size", "x": "size"}, "size"),
    ("line", {"y": ["size"], "x": "year", "over": "year"}, "year"),
    ("density", {"y": ["size"], "over": "size"}, "size"),
    ("box", {"y": ["lev"], "over": "lev"}, "lev"),
    ("area", {"y": "slack", "x": "year", "over": "slack"}, "slack"),
    ("spike", {"y": "perf", "x": "perf"}, "perf"),
    ("band", {"x": "bt", "lo": "blo", "hi": "blo"}, "blo"),
    ("pie", {"over": "industry", "y": "industry"}, "industry"),
    ("heatmap", {"source": "table", "rows": "industry", "cols": "region", "stat": "mean", "y": "region"}, "region"),
    ("facet", {"of": "scatter", "y": "margin", "x": "size", "by": "size"}, "size"),
    ("network", {"from": "ego", "to": "alter", "weight": "ego"}, "ego"),
    ("point_interval", {"source": "data", "y": ["resilience"], "over": "resilience"}, "resilience"),
]


@pytest.mark.parametrize("kind,args,var", SAME_VAR, ids=[s[0] for s in SAME_VAR])
def test_one_variable_cannot_take_two_roles(kind, args, var):
    with pytest.raises(KitInputError) as e:
        validate_chart(kind, args)
    msg, zh = str(e.value), e.value.zh
    assert var in msg and "cannot be the same variable" in msg and "r(198)" not in msg
    assert zh and var in zh and "不能是同一个变量" in zh


def test_bar_of_soe_by_soe_is_refused_through_the_tool_with_a_plain_message():
    async def go():
        stray: list = []
        async with mcp_client("tool-selection-roles", stray, MOCK_ENV) as c:
            r, sc = await call(c, "stata_chart", {"kind": "bar", "y": ["soe"], "over": "soe", "mode": "panel"})
        assert not stray, stray
        return r, sc
    r, sc = asyncio.run(go())
    assert r.is_error and sc["status"] == "invalid_arguments"
    assert "collapse" not in sc["message"] and "r(198)" not in sc["message"]
    assert "不能是同一个变量" in sc["message_zh"] and "不分组" in sc["message_zh"]


def test_different_variables_still_pass():
    assert validate_chart("bar", {"y": ["resilience"], "over": "industry"})["over"] == "industry"
    assert validate_chart("scatter", {"y": "margin", "x": "size", "fit": "quadratic"})["fit"]["method"] == "quadratic"
    assert validate_chart("facet", {"of": "scatter", "y": "margin", "x": "size", "by": "region"})["by"] == "region"

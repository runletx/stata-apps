"""Which ``stata_chart`` kind draws what: the one list behind the tool description, the server instructions, the
line every chart result ends with, and the Graph Viewer hint.

Why it exists: in a test run the model drew box plots, KM curves, heatmaps, scatter
matrices and path diagrams itself with ``stata_run`` + ``stata_graph_view``, because its copy of the ``stata_chart``
schema was a day old (six kinds). Tool *results* are always fresh, so every chart result and every Graph Viewer
result now names the kinds this server has; the descriptions lead with the same index, in the words people use
(English and Chinese).
"""

from __future__ import annotations

import re

from .chart_guard import CHART_KINDS

# kind, what people ask for (English), what people ask for (Chinese), the key arguments
CHART_GUIDE: list[tuple[str, str, str, str]] = [
    ("line", "line chart, trend over x / time, fitted curve", "折线图、趋势图、拟合曲线",
     "y, x, stat, fit"),
    ("scatter", "scatter plot with a linear / quadratic / spline / lowess fit", "散点图、二次项拟合、拟合线",
     "y, x, fit='quadratic'"),
    ("bar", "bar chart of means / sums / counts by group, with confidence intervals", "柱状图、均值柱状图、带置信区间",
     "y, over, stat, options.ci"),
    ("histogram", "histogram with a normal curve", "直方图、正态曲线", "y, options.normal / bins"),
    ("density", "kernel density plot", "核密度图、密度曲线", "y, over"),
    ("point_interval", "coefficient plot of stored models (coefplot); means with CIs", "系数图、回归系数图、置信区间图",
     "estimates=[m1, m2]"),
    ("box", "box plot (box-and-whisker) by group", "箱线图、箱形图", "y, over"),
    ("band", "interval band / confidence band from lower and upper columns", "区间带、置信带、下沿 / 上沿",
     "x, options.lo / hi (+ y centre, over)"),
    ("area", "stacked area chart, shares over time", "堆叠面积图、面积图、占比", "y, x, over, options.percent"),
    ("spike", "spike / lollipop / needle chart", "针状图、棒棒糖图、火柴杆图", "y, x, stat"),
    ("step", "step chart; Kaplan-Meier survival curve of stset data", "阶梯图、生存曲线、Kaplan–Meier、KM 曲线",
     "options.source='km', over"),
    ("heatmap", "correlation heatmap; heatmap of a two-way table (counts, row / column percentages)",
     "热力图、相关系数热力图、行百分比热力图、交叉表热力图",
     "options.source='correlation' + y, or source='table' + rows, cols, stat='row_pct'"),
    ("pie", "pie chart of observations or sums by group", "饼图", "over"),
    ("facet", "small multiples / panels by a group; scatter matrix", "分面图、按组分面、小多图、散点矩阵",
     "options.of + options.by, or options.of='matrix' + y"),
    ("mediation", "mediation diagram with indirect / direct / total effects (fits sem once)", "中介效应图、中介模型、中介路径",
     "y, x, options.mediators"),
    ("path", "path diagram of a stored sem / gsem result", "路径图、SEM 路径图、结构方程路径图",
     "estimates='sem1'"),
    ("network", "network graph from an edge list", "网络图、关系网络图", "options.from / to / weight"),
]
assert sorted(k for k, *_ in CHART_GUIDE) == sorted(CHART_KINDS)


def index_text() -> str:
    """One line per kind for the tool description."""
    return " ".join(f"kind='{k}': {en} ({zh}); {args}." for k, en, zh, args in CHART_GUIDE)


def kinds_line() -> str:
    """The short line every chart / Graph Viewer result ends with (results are never stale, descriptions can be)."""
    return ("stata_chart on this server draws: " + ", ".join(
        "step (incl. Kaplan-Meier)" if k == "step" else "facet (incl. scatter matrix)" if k == "facet" else k
        for k, *_ in CHART_GUIDE) + ". Prefer it over drawing with stata_run.")


# Stata graph commands that a stata_chart kind draws (Graph Viewer hint). Matched on graph describe's r(command),
# which drops the leading `graph` ("box price, over(foreign)").
_HINTS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"^(graph\s+)?h?box\b|\bgraph\s+h?box\b"), "box"),
    (re.compile(r"^(graph\s+)?pie\b|\bgraph\s+pie\b"), "pie"),
    (re.compile(r"^(graph\s+)?matrix\b|\bgraph\s+matrix\b"), "facet (options.of='matrix')"),
    (re.compile(r"\bsts\s+graph\b"), "step (options.source='km')"),
    (re.compile(r"\b(dropline|spike)\b"), "spike"),
    (re.compile(r"\b(pcarrowi?|pcspike)\b"), "mediation / path / network"),
    (re.compile(r"\bheatplot\b|msymbol\(square\)|\brbar\b.*\bhorizontal\b"), "heatmap"),
    (re.compile(r"\brarea\b.*\bif\b|\brarea\b"), "band (or area for stacked shares)"),
    (re.compile(r"\barea\b"), "area"),
    (re.compile(r",\s*by\(|\sby\("), "facet (options.of + options.by)"),
    (re.compile(r"\b(histogram|hist)\b"), "histogram"),
    (re.compile(r"\bkdensity\b"), "density"),
    (re.compile(r"\bcoefplot\b"), "point_interval"),
    (re.compile(r"\b(qfitci|qfit|lfitci|lfit|lowess|lpoly)\b"), "scatter / line with fit"),
    (re.compile(r"^(graph\s+)?h?bar\b|\bgraph\s+h?bar\b"), "bar"),
]


def hint_for_command(command: str | None) -> str | None:
    if not command:
        return None
    c = command.lower().strip()
    for pat, kind in _HINTS:
        if pat.search(c):
            return kind
    return None

"""the paper figure legend goes to the plot corner with the fewest data points under it (chart_export.
legend_corner). The same corners are asserted for the paper SVG twin in frontend/src/chartkit/chartspec*.test.ts."""

from __future__ import annotations

import json
from pathlib import Path

from stata_apps.kit import chart_export as ce

GOLDEN = Path(__file__).parent / "golden"
EXPECTED = {
    "band_over": "tl", "area_pct": "below", "area_sum": "tl", "spike_mean": "tl", "step_median": "tl", "km_soe": "bl",
    "hist_default": "tl", "hist_freq_if": "tl", "hist_percent_discrete": "tl", "density_over": "tl",
    "density_vars_gauss": "tr", "bar_ci": "tl", "bar_median_vars": "tl", "bar_sum_over": "tl", "line_means": "tl",
    "fit_linear": "br", "fit_quadratic": "br", "fit_spline": "br", "fit_lpoly": "br", "fit_lowess": "br",
    "scatter_plain": "tl", "scatter_sampled": "br",
}
VIEW = {"show_ci": True, "show_data": True}


def _specs() -> dict:
    out = {}
    for f in ("chart_specs.json", "chart_specs_b.json"):
        for it in json.loads((GOLDEN / f).read_text(encoding="utf-8")):
            out[it["name"]] = it["spec"]
    return out


def test_legend_corner_of_golden_charts():
    specs = _specs()
    got = {n: ce.legend_corner(s, VIEW, "en") for n, s in specs.items() if s["kind"] == "chart.xy"}
    assert got == EXPECTED


def test_stata_legend_position_follows_the_corner():
    s = _specs()["km_soe"]
    code = ce.figure_code(s, view=VIEW)
    assert "ring(0) position(7)" in code          # bottom-left: the survival curves start top-left
    code = ce.figure_code(_specs()["line_means"], view=VIEW)
    assert "ring(0) position(11)" in code         # unchanged where top-left is clear
    code = ce.figure_code(_specs()["area_pct"], view=VIEW)
    assert "ring(1) position(6) cols(3)" in code   # stacked areas fill the plot: legend below it


def test_raw_data_under_a_fit_are_points_in_the_stata_figure():
    """the raw observations of a line chart with a fitted curve are drawn as points (no zigzag line)."""
    code = ce.figure_code(_specs()["fit_quadratic"], view=VIEW)
    assert "(scatter y x if layer == 0," in code and "(line y x if layer == 0," not in code
    # its legend key is Stata's scatter key (a marker, no line), the same as the paper SVG's point-only key
    plots = [ln for ln in code.splitlines() if ln.strip().startswith("(")]
    first = next(i for i, ln in enumerate(plots) if "if layer == 0," in ln) + 1
    assert f'order({first} "' in code or f' {first} "' in code.split("legend(order(")[1].split(")")[0]

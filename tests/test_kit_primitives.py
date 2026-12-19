"""Chart primitives added with the Kit base: four overlay styles, horizontal intervals, category
axis in the Stata publication style. The two-series behaviour used by the Event Study figure is unchanged."""

from __future__ import annotations

import pytest

from stata_apps import pubfig

pytestmark = pytest.mark.mock


def test_two_series_offsets_unchanged():
    assert pubfig.offset(0, 1) == 0.0
    assert (pubfig.offset(0, 2), pubfig.offset(1, 2)) == (-0.1, 0.1)


def test_four_styles_and_offsets():
    assert len(pubfig.STYLES) == 4
    assert len({(s["pattern"], s["sym"]) for s in pubfig.STYLES}) == 4
    offs = [pubfig.offset(j, 4) for j in range(4)]
    assert offs == sorted(offs) and abs(sum(offs)) < 1e-12 and max(offs) <= 0.225


def test_horizontal_layers_and_category_axis():
    lay = pubfig.interval_layers_h(3, "s == 4", "single")
    assert "horizontal" in lay[0] and "rcap hi lo y" in lay[0] and "msymbol(S)" in lay[1]
    yl = pubfig.category_ylabel("double", ['Treat × Post', 'Size "log"'])
    assert yl.startswith('ylabel(1 "Treat × Post" 2 "Size \'log\'"') and "yscale(reverse)" in yl


def test_heat_tokens_match_the_primitive():
    """chartkit/heat.ts fallbacks = the --heat-* tokens in tokens.css (light, and dark twice: host + OS)."""
    import re
    from pathlib import Path

    fe = Path(__file__).resolve().parents[1] / "frontend" / "src"
    css = (fe / "design" / "tokens.css").read_text(encoding="utf-8")
    ts = (fe / "chartkit" / "heat.ts").read_text(encoding="utf-8")
    light = re.search(r"light: \[([^\]]+)\]", ts).group(1)
    dark = re.search(r"dark: \[([^\]]+)\]", ts).group(1)
    for c in re.findall(r"#[0-9a-f]{6}", light):
        assert css.count(c) >= 1, c
    for c in re.findall(r"#[0-9a-f]{6}", dark):
        assert css.count(c) >= 2, c

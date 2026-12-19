"""Formatting engine golden cases (no Stata): the Python layout() must reproduce tests/golden/kit_layout.json,
which frontend/src/kit/layout.test.ts checks against the TypeScript copy -> both copies agree to the character.
The number / star cases are hand-written expectations, independent of either implementation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from stata_apps.kit import layout

pytestmark = pytest.mark.mock
G = Path(__file__).resolve().parent / "golden"
GOLD = json.loads((G / "kit_layout.json").read_text(encoding="utf-8"))
SPECS = json.loads((G / "kit_specs.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("v,d,group,want", GOLD["fmt"])
def test_number_format(v, d, group, want):
    assert layout.fmt_num(v, d, group=group) == want


@pytest.mark.parametrize("p,th,want", GOLD["stars"])
def test_stars(p, th, want):
    assert layout.stars_of(p, {"on": True, "thresholds": th, "symbols": ["*", "**", "***"]}) == want


def test_golden_layouts():
    assert len(GOLD["cases"]) >= 100
    bad = [c["name"] for c in GOLD["cases"]
           if layout.layout(SPECS[c["spec"]], c["view"], c["lang"]) != c["layout"]]
    assert not bad, bad[:10]


def test_view_changes_formatting_only():
    sp = next(s for s in SPECS if s["kind"] == "table.models")
    a = layout.layout(sp, {"paren": "se"}, "en")
    b = layout.layout(sp, {"paren": "t", "decimals": 2}, "en")
    assert [r["key"] for r in a["body"]] == [r["key"] for r in b["body"]]
    assert a["body"][1]["kind"] == "paren" and a["body"][1]["cells"][1]["t"] != b["body"][1]["cells"][1]["t"]
    # stars come from the spec's p (Stata's), never recomputed
    e = sp["rows"][0]["est"]["m1"]
    want = layout.stars_of(e["p"], layout.DEFAULT_VIEW["stars"])
    assert a["body"][0]["cells"][1]["t"] == layout.fmt_num(e["b"], 3) + want


def test_markdown_reply_has_every_body_row():
    for sp in SPECS:
        lay = layout.layout(sp, {}, "zh")
        md = layout.to_markdown(lay)
        assert md.count("\n|") >= len(lay["body"]) + 1


def test_audit_note_and_missing_hint():
    from stata_apps.kit import guard, specs
    sp = next(s for s in SPECS if s["kind"] == "table.models")
    plain = layout.layout(sp)
    audit = layout.layout(sp, {"audit_note": True})
    assert plain["notes"] == audit["notes"][:-1]
    assert str(sp["sample_check"]["common"]) in audit["notes"][-1]
    assert "unverified" in audit["notes"][-1]
    with pytest.raises(guard.KitInputError, match=r"lev >= \. .*标记变量"):
        guard.check_if("missing(lev)")
    assert guard.check_if("lev >= .")[1] == ["lev"]
    for command in ["", "by g: reg y x", "reg y x if x[1]", "reg y x, save(foo)", "reg y x\ndrop y"]:
        assert specs.add_if(command, "flag") is None

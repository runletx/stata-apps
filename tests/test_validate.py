"""Pure-Python checks of the event-study parameter validation (no Stata needed)."""

import pytest

from stata_apps.event_study import ESInputError, validate

BASE = {"outcome": "y", "id": "id", "time": "year", "first_treat": "g"}


def test_defaults():
    p = validate(BASE)
    assert p["absorb"] == ["id", "year"] and p["cluster"] == ["id"]
    assert (p["lead_min"], p["lag_max"], p["base"], p["endpoints"]) == (-5, 5, -1, "bin")


@pytest.mark.parametrize("bad", [
    {"outcome": "y if 1"}, {"controls": ["x; shell calc"]}, {"controls": ["a" * 33]}, {"id": 3},
    {"controls": ["__es_m1"]}, {"cluster": ["a", "b", "c"]}, {"base": 0}, {"lead_min": 0},
    {"lag_max": -1}, {"endpoints": "drop"}, {"level": 100}, {"controls": ["y"]}, {"lead_min": "x"},
])
def test_rejects(bad):
    with pytest.raises(ESInputError):
        validate({**BASE, **bad})


def test_defaults_are_central_constants():
    import stata_apps.event_study as es

    p = validate(BASE)
    assert (p["lead_min"], p["lag_max"], p["base"], p["endpoints"], p["level"]) == (
        es.DEFAULT_LEAD_MIN, es.DEFAULT_LAG_MAX, es.DEFAULT_BASE, es.DEFAULT_ENDPOINTS, es.DEFAULT_LEVEL)
    assert validate({**BASE, "treat": "d"})["treat"] == "d"
    with pytest.raises(ESInputError):
        validate({**BASE, "treat": "d;x"})


def test_validate_fixed():
    from stata_apps.event_study import validate_fixed

    common, specs = validate_fixed({**BASE, "specs": [{}, {"controls": ["x"], "label": "with x"}]})
    assert [s["label"] for s in specs] == ["spec1", "with x"] and specs[1]["controls"] == ["x"]
    assert all(s["id"] == "id" and s["first_treat"] == "g" for s in specs)
    for bad in ([{}], [{}] * 9, [{}, {"id": "other"}], [{}, "x"], [{}, {"controls": ["a b"]}]):
        with pytest.raises(ESInputError):
            validate_fixed({**BASE, "specs": bad})


def test_datasets_reproducible(tmp_path, monkeypatch):
    """tests/data/*.csv are exactly what make_datasets.py produces (fixed seeds)."""
    import importlib.util
    from pathlib import Path

    here = Path(__file__).resolve().parent / "data"
    spec = importlib.util.spec_from_file_location("make_datasets", here / "make_datasets.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "HERE", tmp_path)
    for p in mod.main():
        assert p.read_bytes() == (here / p.name).read_bytes(), p.name

"""Stage C3.1: user preferences (interface / paper-figure language) persist in a local file across server
restarts, are validated, and never touch Stata. Mock engine only (no Stata needed)."""

from __future__ import annotations

import asyncio

import pytest

from helpers import ARTIFACTS, MOCK_ENV, call, mcp_client

pytestmark = pytest.mark.mock


def test_prefs_module_validates_and_ignores_junk(tmp_path, monkeypatch):
    from stata_apps import prefs

    f = tmp_path / "p" / "prefs.json"
    monkeypatch.setenv("STATA_APPS_PREFS_FILE", str(f))
    assert prefs.load() == {"ui_lang": "auto", "figure_lang": "en"}
    assert prefs.update({"ui_lang": "zh", "figure_lang": None}) == {"ui_lang": "zh", "figure_lang": "en"}
    with pytest.raises(ValueError):
        prefs.update({"ui_lang": "fr"})
    with pytest.raises(ValueError):
        prefs.update({"theme": "dark"})
    f.write_text('{"ui_lang": "xx", "figure_lang": "zh", "other": 1}', encoding="utf-8")
    assert prefs.load() == {"ui_lang": "auto", "figure_lang": "zh"}
    f.write_text("not json", encoding="utf-8")
    assert prefs.load() == {"ui_lang": "auto", "figure_lang": "en"}


def test_prefs_survive_a_server_restart():
    f = ARTIFACTS / "prefs-restart.json"
    f.unlink(missing_ok=True)
    env = {**MOCK_ENV, "STATA_APPS_PREFS_FILE": str(f)}

    async def run():
        stray: list = []
        async with mcp_client("prefs-1", stray, env) as c:
            r, sc = await call(c, "es_prefs")
            assert sc["prefs"] == {"ui_lang": "auto", "figure_lang": "en"}
            r, sc = await call(c, "es_prefs", {"ui_lang": "zh", "figure_lang": "zh"})
            assert not r.is_error and sc["prefs"] == {"ui_lang": "zh", "figure_lang": "zh"}
            # interface language changes alone, figure language independent
            r, sc = await call(c, "es_prefs", {"ui_lang": "en"})
            assert sc["prefs"] == {"ui_lang": "en", "figure_lang": "zh"}
            r, _ = await call(c, "es_prefs", {"ui_lang": "fr"})
            assert r.is_error
        async with mcp_client("prefs-2", stray, env) as c:
            r, sc = await call(c, "es_prefs")
            assert sc["prefs"] == {"ui_lang": "en", "figure_lang": "zh"}
            # app-only: hidden from the model's tool list
            tools = {t.name: t for t in (await c.list_tools()).tools}
            meta = (tools["es_prefs"].meta or {}).get("ui", {})
            assert meta.get("visibility") == ["app"]
        assert not stray

    asyncio.run(run())

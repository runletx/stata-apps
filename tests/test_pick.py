"""Export dialog backend: remembered folder, native folder dialog fallbacks, reveal guard.
No Stata, no real dialog (STATA_APPS_PICKER drives the test modes)."""

from __future__ import annotations

import asyncio
import subprocess

import pytest

pytestmark = pytest.mark.mock


@pytest.fixture()
def pk(tmp_path, monkeypatch):
    monkeypatch.setenv("STATA_APPS_PREFS_FILE", str(tmp_path / "prefs.json"))
    monkeypatch.setenv("STATA_APPS_ENGINE", "mock")
    from stata_apps import pick_tools

    return pick_tools


def test_last_export_dir_validation(tmp_path, monkeypatch):
    from stata_apps import prefs

    monkeypatch.setenv("STATA_APPS_PREFS_FILE", str(tmp_path / "prefs.json"))
    assert prefs.last_export_dir() is None
    for bad in ("relative/dir", str(tmp_path / "missing"), str(tmp_path) + "$x", "C:/a`b", "x" * 300, 5, None):
        assert prefs.valid_dir(bad) is None, bad
    good = tmp_path / "out"
    good.mkdir()
    prefs.remember_export_dir(good)
    assert prefs.last_export_dir() == str(good)
    # language preferences keep the folder; a folder that disappeared is ignored when read
    prefs.update({"ui_lang": "zh"})
    assert prefs.last_export_dir() == str(good) and prefs.load()["ui_lang"] == "zh"
    good.rmdir()
    assert prefs.last_export_dir() is None
    prefs.remember_export_dir(tmp_path / "never-existed")
    assert prefs.last_export_dir() is None


def test_picker_unavailable_fake_cancel(pk, tmp_path, monkeypatch):
    monkeypatch.setenv("STATA_APPS_PICKER", "off")
    r = asyncio.run(pk.pick_folder(None, "t"))
    assert r["available"] is False and r["reason"]
    monkeypatch.setenv("STATA_APPS_PICKER", f"fake:{tmp_path}")
    r = asyncio.run(pk.pick_folder(None, "t"))
    assert r == {"status": "ok", "available": True, "cancelled": False, "path": str(tmp_path)}
    monkeypatch.setenv("STATA_APPS_PICKER", "cancel")
    r = asyncio.run(pk.pick_folder(None, "t"))
    assert r["available"] and r["cancelled"] and r["path"] is None


def test_picker_timeout_and_failure_fall_back(pk, monkeypatch):
    monkeypatch.delenv("STATA_APPS_PICKER", raising=False)
    monkeypatch.setattr(pk, "desktop_available", lambda: (True, ""))

    def slow(*_a):
        raise subprocess.TimeoutExpired("pickdir", pk.PICK_TIMEOUT_S)

    monkeypatch.setattr(pk, "_run_dialog", slow)
    r = asyncio.run(pk.pick_folder(None, "t"))
    assert r["available"] is False and r["timed_out"]
    monkeypatch.setattr(pk, "_run_dialog", lambda *_a: {"error": "TclError: no display"})
    r = asyncio.run(pk.pick_folder(None, "t"))
    assert r["available"] is False and "TclError" in r["reason"]


def test_picker_one_at_a_time(pk, tmp_path, monkeypatch):
    monkeypatch.delenv("STATA_APPS_PICKER", raising=False)
    monkeypatch.setattr(pk, "desktop_available", lambda: (True, ""))

    def dialog(*_a):
        import time

        time.sleep(0.5)
        return {"path": str(tmp_path)}

    monkeypatch.setattr(pk, "_run_dialog", dialog)

    async def both():
        return await asyncio.gather(pk.pick_folder(None, "a"), pk.pick_folder(None, "b"))

    a, b = asyncio.run(both())
    assert a["path"] == str(tmp_path)
    assert b.get("busy") and b["path"] is None


def test_reveal_only_files_this_export_wrote(pk, tmp_path):
    f = tmp_path / "x.do"
    f.write_text("*", encoding="utf-8")
    assert pk.reveal(str(f))["status"] == "error"
    pk.note_saved(f)
    from stata_apps import prefs

    assert prefs.last_export_dir() == str(tmp_path)
    assert pk.default_dir(None) == str(tmp_path)

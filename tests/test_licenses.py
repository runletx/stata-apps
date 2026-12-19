"""License material shipped with the package: the Inter OFL text and the third-party notices for the libraries
inlined into the two panels, at the versions locked in frontend/package-lock.json. Mock (no Stata), runs in CI.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

pytestmark = pytest.mark.mock

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "src" / "stata_apps"
LIBS = ["echarts", "zrender", "@modelcontextprotocol/client", "@modelcontextprotocol/core",
        "@modelcontextprotocol/ext-apps", "preact", "zod", "tslib"]


def test_license_files_exist_and_are_declared():
    for f in ("OFL-1.1-Inter.txt", "THIRD_PARTY_NOTICES.txt"):
        assert (PKG / "licenses" / f).stat().st_size > 1000, f
    proj = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lf = proj["project"]["license-files"]
    for f in ("LICENSE", "NOTICE", "src/stata_apps/licenses/OFL-1.1-Inter.txt",
              "src/stata_apps/licenses/THIRD_PARTY_NOTICES.txt"):
        assert f in lf, f
    # the wheel ships the whole package directory, the sdist the whole src/stata_apps tree
    assert proj["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"] == ["src/stata_apps"]
    assert "/src/stata_apps" in proj["tool"]["hatch"]["build"]["targets"]["sdist"]["include"]
    assert "THIRD_PARTY_NOTICES.txt" in (ROOT / "NOTICE").read_text(encoding="utf-8")


def test_notices_cover_every_inlined_library_at_the_locked_version():
    lock = json.loads((ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))["packages"]
    text = (PKG / "licenses" / "THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8")
    names = {"echarts": "Apache ECharts", "zrender": "ZRender", "preact": "Preact", "zod": "Zod", "tslib": "tslib"}
    for lib in LIBS:
        ver = lock[f"node_modules/{lib}"]["version"]
        assert f"{names.get(lib, lib)} {ver}" in text, (lib, ver)
    assert text.count("TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION") == 1   # Apache text once
    for must in ("Copyright 2017-2026 The Apache Software Foundation", "LICENSE-d3", "Copyright (c) 2017, Baidu Inc.",
                 "Jason Miller", "Colin McDonnell", "Copyright (c) Microsoft Corporation.",
                 "Model Context Protocol a Series of LF Projects, LLC."):
        assert must in text, must


def test_panels_point_to_the_license_files():
    for f in ("chart.html", "event_study.html"):
        head = (PKG / "ui" / f).read_text(encoding="utf-8")[:2000]
        assert "THIRD_PARTY_NOTICES.txt" in head and "OFL-1.1-Inter.txt" in head, f
        assert 'href="data:image/svg+xml,%3Csvg%20' in head and 'xmlns="' not in head, f   # favicon fully encoded

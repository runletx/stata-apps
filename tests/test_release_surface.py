"""Release surface: a normal install (no STATA_APPS_DEV) exposes exactly the expected tools and resources.

If someone registers a debugging tool by mistake, or a developer-only tool leaks into the package, this fails.
Mock engine, no Stata needed.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys

import pytest

from helpers import ARTIFACTS, mcp_client

pytestmark = pytest.mark.mock

# model-visible tools
MODEL_TOOLS = {"stata_run", "stata_output", "stata_graph", "stata_inspect", "stata_session",
               "stata_event_study", "stata_event_study_status", "stata_event_study_export", "stata_table",
               "stata_chart", "stata_graph_view", "stata_open_panel"}
# panel-only tools (visibility ["app"]): Event Study Lab jobs / export, and the shared export dialog (sa_*)
APP_TOOLS = {"es_panel_context", "es_submit", "es_submit_fixed", "es_job", "es_pin_baseline", "es_history",
             "es_critical_value", "es_prefs", "es_export_do", "es_figure", "sa_pick_folder", "sa_reveal",
             # Kit panel (chart.html): Table Kit and Chart Kit
             "kit_data", "kit_spec", "kit_vars", "kit_estimates", "kit_export",
             # Graph Viewer (same panel)
             "gv_render", "gv_list"}
DEV_TOOLS = {"es_estimate", "es_fixed_sample"}
RESOURCES = {"ui://stata-apps/event-study.html", "ui://stata-apps/chart.html"}


def _release_env() -> dict:
    env = {k: v for k, v in os.environ.items() if k != "STATA_APPS_DEV"}
    env.update(PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8", STATA_APPS_ENGINE="mock",
               STATA_APPS_PREFS_FILE=str(ARTIFACTS / "prefs-release.json"))
    return env


async def _surface(env: dict, name: str):
    stray: list = []
    async with mcp_client(name, stray, env) as c:
        tools = (await c.list_tools()).tools
        resources = (await c.list_resources()).resources
    return tools, resources


def _app_only(t) -> bool:
    meta = (getattr(t, "meta", None) or {})
    ui = meta.get("ui") or {}
    return ui.get("visibility") == ["app"]


def test_release_tools_and_resources_are_exactly_the_whitelist():
    tools, resources = asyncio.run(_surface(_release_env(), "release-surface"))
    names = {t.name for t in tools}
    assert names == MODEL_TOOLS | APP_TOOLS, (sorted(names - MODEL_TOOLS - APP_TOOLS), sorted((MODEL_TOOLS | APP_TOOLS) - names))
    assert not any("gate" in n.lower() for n in names)
    assert {str(r.uri) for r in resources} == RESOURCES
    # panel-only tools stay hidden from the model
    assert {t.name for t in tools if _app_only(t)} == APP_TOOLS


def test_dev_mode_adds_only_the_dev_tools():
    env = {**_release_env(), "STATA_APPS_DEV": "1"}
    tools, _ = asyncio.run(_surface(env, "release-surface-dev"))
    assert {t.name for t in tools} == MODEL_TOOLS | APP_TOOLS | DEV_TOOLS


def test_serve_http_needs_dev_mode():
    env = _release_env()
    r = subprocess.run([sys.executable, "-m", "stata_apps", "serve", "--http", "0"], env=env, capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 2
    assert "STATA_APPS_DEV=1" in r.stderr
    h = subprocess.run([sys.executable, "-m", "stata_apps", "serve", "--help"], env=env, capture_output=True,
                       text=True, timeout=60)
    assert "--http" not in h.stdout

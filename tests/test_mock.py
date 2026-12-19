"""Mock engine unit tests (no Stata; CI)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import subprocess
import sys
import time

import pytest

from helpers import ROOT, Browserish

from stata_apps import event_study as es
from stata_apps import mock_engine as me
from stata_apps.session import StaleRequest, WorkerError

pytestmark = pytest.mark.mock


@pytest.mark.parametrize("name", me.DATASETS)
def test_snapshots_belong_to_the_committed_datasets(name):
    """Every snapshot names its source CSV and its SHA-256 matches the file in tests/data (provenance)."""
    s = me.load_snapshot(name)
    csv = ROOT / s["csv"]
    assert hashlib.sha256(csv.read_bytes()).hexdigest() == s["csv_sha256"]
    assert s["recorded_with"]["stata_version"].startswith("Stata 18")
    n_rows = sum(1 for _ in csv.open(encoding="utf-8")) - 1
    assert s["open"]["N"] == n_rows
    for e in s["estimates"]:
        if e.get("error"):
            continue
        r = e["result"]
        # the stored key is the key of the spec the backend actually estimated
        assert e["key"] == me.spec_key(r["spec"]), e["key"]
        assert len(me.bits_to_set(e["sample_bits"])) == r["N"] == r["sample"]["n"]
        assert r["inference"]["level"] == 95 and r["command"].startswith("reghdfe ")
        if r["identification"]["status"] == "underidentified":
            assert r["withheld"] and e["result_allow"]["exploratory"]
    for e in s["fixed"]:
        assert len(me.bits_to_set(e["sample_bits"])) == e["result"]["final_common_N"]


def test_recorded_grid_sent_to_the_panel_is_exactly_what_the_mock_answers():
    """mock_info()["recorded"] lets the panel offer only recorded specs: each one must be answerable."""
    async def go():
        for name in me.DATASETS:
            s = me.MockSession(dataset=name, delay_ms=0)
            snap = me.load_snapshot(name)
            roles = {r: snap["open"]["roles"][r] for r in ("outcome", "id", "time", "first_treat", "treat")}
            g = s.mock_info()["recorded"]
            assert len(g["specs"]) == len(snap["estimates"]) and len(g["fixed"]) == len(snap["fixed"])
            assert all(set(sp) == {"controls", "absorb", "cluster", "lead_min", "lag_max", "base", "endpoints"}
                       for sp in g["specs"])
            for sp in g["specs"]:
                r, _, _ = await s.call("es_estimate", {**roles, **sp})
                assert r["spec"]["lead_min"] == sp["lead_min"]
            for b, c in g["fixed"]:
                r, _, _ = await s.call("es_fixed_sample", {**roles, "specs": [{**b, "label": "baseline"},
                                                                               {**c, "label": "current"}]})
                assert r["final_common_N"] > 0
    asyncio.run(go())


def test_t_quantile_matches_stata_invttail():
    # values from Stata 18: display %20.15f invttail(df, p)
    for df, p, want in ((299, 0.025, 1.967929669065669), (240, 0.05, 1.651227392607491), (10, 0.005, 3.169272672616949),
                        (1, 0.025, 12.706204736174698)):
        assert abs(me.invttail(df, p) - want) < 1e-9, (df, p)


def test_session_interface_and_errors():
    async def go():
        s = me.MockSession(dataset="main", delay_ms=0)
        roles = {"outcome": "y", "id": "id", "time": "year", "first_treat": "g", "treat": None}
        cfg, sid, ep = await s.call("es_open", {**roles, "controls": ["x"]})
        assert cfg["control_candidates"] == ["x"] and ep == 0
        r, _, _ = await s.call("es_estimate", {**roles, "controls": ["z", "x"], "sample_token": "t1"})
        assert r["N"] == 3034 and r["spec"]["controls"] == ["x", "z"]  # order-insensitive lookup
        r2, _, _ = await s.call("es_estimate", {**roles, "sample_token": "t2", "compare_to": ["t1", "nope"]})
        assert r2["sample"]["compare"]["t1"] == {"available": True, "same": False, "n_ref": 3034, "only_here": 354,
                                                 "only_ref": 0}
        assert r2["sample"]["compare"]["nope"] == {"available": False}
        # not recorded -> explicit error, never a number
        with pytest.raises(WorkerError) as ei:
            await s.call("es_estimate", {**roles, "lead_min": -4})
        assert ei.value.kind == "MockNotRecorded" and "没有录制" in str(ei.value)
        with pytest.raises(WorkerError) as ei:
            await s.call("es_estimate", {**roles, "controls": ["nope"]})
        assert ei.value.kind == "ESInputError" and "not found" in str(ei.value)
        with pytest.raises(WorkerError) as ei:
            await s.call("es_estimate", {**roles, "outcome": "x"})
        assert ei.value.kind == "ESInputError"
        # stata_run: only `mock use`; any run bumps the epoch like the real engine
        res, _, ep1 = await s.call("run", {"code": "regress y x"}, bump_epoch=True)
        assert res["rc"] == 199 and ep1 == 1
        with pytest.raises(StaleRequest):
            await s.call("es_estimate", {**roles}, expect=(sid, 0))
        res, _, _ = await s.call("run", {"code": "mock use dgp"}, bump_epoch=True)
        assert res["rc"] == 0 and s.dataset == "dgp"
        st = await s.status()
        assert st["engine"] == "mock" and st["worker_alive"]
        old = s.session_id
        rr = await s.restart("test")
        assert rr["old_session_id"] == old and s.session_id != old and s.epoch == 0

    asyncio.run(go())


def test_demo_cli_serves_the_mock_workbench():
    """`stata-apps demo`: prints the notice and a single-use link; the page carries the mock engine meta."""
    p = subprocess.Popen([sys.executable, "-m", "stata_apps", "demo"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
    try:
        out = b""
        deadline = time.time() + 60
        while b"/lab?t=" not in out and time.time() < deadline:
            out += p.stdout.read1(4096) if hasattr(p.stdout, "read1") else p.stdout.read(1)
        text = out.decode("utf-8", "replace")
        assert "模拟数据 / Mock，不是真实 Stata 结果" in text
        url = re.search(r"http://127\.0\.0\.1:\d+/lab\?t=[\w-]+", text).group(0)
        b = Browserish(url)
        assert b.exchange()[0] == 303
        st, html = b.page()
        assert st == 200 and '<meta name="stata-apps-engine" content="mock">' in html
        h = b.sc("history")
        assert h["engine"] == "mock" and h["open_config"]["mock"]["notice_zh"] == me.NOTICE_ZH
        cfg = b.sc("mock_open", {"dataset": "no_never"})
        assert cfg["N"] == 1800 and cfg["mock"]["dataset"] == "no_never"
        st, body = b.api("mock_open", {"dataset": "../etc"})
        assert st == 400
    finally:
        p.kill()
        p.wait(10)


def test_real_engine_has_no_mock_endpoint():
    """The dataset switch exists only with the Mock engine (this test process uses the real-engine config)."""
    from stata_apps import browser, panel_tools

    assert panel_tools.engine_name() == "stata"
    assert "mock_open" not in browser.api_routes()
    assert set(browser.api_routes()) == {"submit", "submit_fixed", "job", "baseline", "history", "critical_value",
                                         "context", "export", "figure", "prefs", "pick_folder", "reveal"}


def test_spec_key_matches_backend_validation():
    p = es.validate({"outcome": "y", "id": "id", "time": "year", "first_treat": "g", "controls": ["z", "x"]})
    assert me.spec_key(p) == me.spec_key({**p, "controls": ["x", "z"], "absorb": ["year", "id"]})

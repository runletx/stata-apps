"""exported do-files re-run in a NEW Stata session reproduce the panel exactly (needs Stata).

Each case goes through the panel's own path (es_submit / es_submit_fixed -> es_job), saves the do-file with
es_export_do (write=true, like the panel's "保存 .do" after the user confirmed), then runs it in a fresh batch
Stata (``StataMP-64 /e do``) and compares coefficients, standard errors, e(N), e(sample) row by row
(unit + time) and the pre-trend F / p with the panel result (tolerance 1e-8).
"""

from __future__ import annotations

import asyncio
import csv
import json
import os
import shutil

import pytest

from dofile_check import compare, run_batch
from es_reference import run
from helpers import ARTIFACTS, ROOT, SERVER_ENV, call, mcp_client, text_of

pytestmark = pytest.mark.real_stata

DATA = (ROOT / "tests" / "data").as_posix()
ROLES = {"outcome": "y", "id": "id", "time": "year", "first_treat": "g"}
ENV = {**SERVER_ENV, "STATA_APPS_TEST_SAMPLE_KEYS": "1"}
OUT = ARTIFACTS / "export"


async def wait_job(client, job_id: str) -> dict:
    for _ in range(300):
        _, st = await call(client, "es_job", {"job_id": job_id, "wait_ms": 2000})
        if st["state"] not in ("queued", "running"):
            return st
    raise AssertionError("job did not finish")


class Panel:
    def __init__(self, client, cfg):
        self.c = client
        Panel.n = getattr(Panel, "n", 0) + 1
        self.bk = {"panel_id": f"export-test-{Panel.n}", "session_id": cfg["session_id"], "epoch": cfg["epoch"]}
        self.v = 0
        self.roles = ROLES

    async def submit(self, tool: str, spec: dict) -> dict:
        self.v += 1
        _, ack = await call(self.c, tool, {**self.roles, **self.bk, "req_version": self.v, **spec})
        st = await wait_job(self.c, ack["job_id"])
        assert st["state"] == "done", st
        return st


def fit_of(st: dict) -> tuple[dict, list]:
    r = st["result"]
    if st["kind"] == "fixed":
        assert r["achieved"]
        return r["specs"][-1], r["sample"]["keys"]
    return r, r["sample"]["keys"]


async def export_and_check(client, name: str, st: dict, report: dict, expect_source: str, roles: dict = ROLES) -> None:
    d = OUT / name
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    path = d / f"{name}.do"
    r, x = await call(client, "es_export_do", {"job_id": st["job_id"], "path": str(path), "write": True})
    assert not r.is_error, text_of(r)
    assert x["written"] and path.exists() and x["data_source"]["kind"] == expect_source, x
    code = path.read_text(encoding="utf-8")
    for must in ("reghdfe", "_es_rel", "estimates store es_current", "ssc install", "reghdfe version"):
        assert must in code, must
    fit, keys = fit_of(st)
    batch = run_batch(path, d / "run", roles["id"], roles["time"], twice=st["kind"] == "fixed")
    rep = compare(fit, keys, batch)
    rep["data_source"] = expect_source
    if st["kind"] == "fixed":  # the baseline on the common sample is in the file too
        assert "estimates store es_baseline" in code
    rep["figure"] = check_figure(d / "run", fit, n_series=2 if st["kind"] == "fixed" else 1)
    report[name] = rep


async def figure_tool_checks(client, st: dict) -> dict:
    """Stage C: the panel's "用 Stata 生成 PDF" (es_figure format=pdf) in the live worker, plus SVG / PNG saving.
    Nothing is written without write=true; no overwrite; the user's estimates, frames and data are untouched."""
    d = OUT / "figure_tool"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    await run(client, "quietly regress y x\nestimates store user_model")
    before = await run(client, "display e(cmd) \" \" e(N) \" \" c(N) \" \" c(frame)\nframe dir")
    # stata_run above advanced the epoch. The old result must never snapshot a later version.
    r, _ = await call(client, "es_export_do", {"job_id": st["job_id"], "path": str(d / "old.do"), "write": True})
    assert r.is_error and "Recreate" in text_of(r) and not list(d.iterdir())
    gaps = {**ROLES, "time": "time"}
    r, cfg = await call(client, "stata_event_study", gaps)
    assert not r.is_error, text_of(r)
    panel = Panel(client, cfg)
    panel.roles = gaps
    st = await panel.submit("es_submit", {})
    pdf = d / "fig.pdf"
    r, x = await call(client, "es_figure", {"job_id": st["job_id"], "format": "pdf"})
    assert not r.is_error and not x["written"] and x["suggested_path"].endswith(".pdf"), x
    assert not pdf.exists()
    r, x = await call(client, "es_figure", {"job_id": st["job_id"], "format": "pdf", "path": str(pdf), "write": True,
                                            "level": 90, "size": "double"})
    assert not r.is_error, text_of(r)
    assert x["written"] and pdf.read_bytes()[:5] == b"%PDF-", x
    r, _ = await call(client, "es_figure", {"job_id": st["job_id"], "format": "pdf", "path": str(pdf), "write": True})
    assert r.is_error and "already exists" in text_of(r)
    # SVG / PNG drawn by the panel: only written as given, checked to be what they claim
    svg = d / "fig.svg"
    r, x = await call(client, "es_figure", {"job_id": st["job_id"], "format": "svg", "path": str(svg), "write": True,
                                            "content": '<svg xmlns="http://www.w3.org/2000/svg"/>'})
    assert x["written"] and svg.exists(), text_of(r)
    r, _ = await call(client, "es_figure", {"job_id": st["job_id"], "format": "png", "path": str(d / "x.png"),
                                            "write": True, "content": "bm90IGEgcG5n"})
    assert r.is_error and "PNG" in text_of(r) and not (d / "x.png").exists()
    r, _ = await call(client, "es_figure", {"job_id": st["job_id"], "format": "pdf", "path": str(d / "x.svg"),
                                            "write": True})
    assert r.is_error and ".pdf" in text_of(r)
    after = await run(client, "display e(cmd) \" \" e(N) \" \" c(N) \" \" c(frame)\nframe dir")
    assert after["output"] == before["output"], (before["output"], after["output"])
    assert "__sa_fig" not in after["output"]
    return {"pdf_bytes": pdf.stat().st_size, "user_state_unchanged": True}


def check_figure(run_dir, fit: dict, n_series: int) -> dict:
    """Stage C: the do-file's figure code ran in the fresh batch Stata and `graph export` wrote a PDF; the
    plotted data has the base period at 0 (hollow), omitted periods missing (never 0), b == panel coef."""
    pdf = run_dir / "figure.pdf"
    assert pdf.exists() and pdf.read_bytes()[:5] == b"%PDF-" and pdf.stat().st_size > 2000, "figure.pdf"
    rows = list(csv.DictReader((run_dir / "figure_data.csv").open(encoding="utf-8")))
    assert {r["s"] for r in rows} == {str(j + 1) for j in range(n_series)}
    cur = {int(r["k"]): r for r in rows if r["s"] == "1"}
    s = fit["spec"]
    assert sorted(cur) == list(range(s["lead_min"], s["lag_max"] + 1))
    n_om = 0
    for c in fit["coefficients"]:
        r = cur[int(c["rel_time"])]
        if c["omitted"]:
            n_om += 1
            assert r["om"] == "1" and r["b"] == "", ("omitted period drawn", r)
        else:
            assert r["om"] == "0" and abs(float(r["b"]) - c["coef"]) < 1e-8 * max(1, abs(c["coef"])), r
    base = cur[s["base"]]
    assert base["base"] == "1" and float(base["b"]) == 0.0
    # nothing but the base period sits at exactly 0
    assert all(r["b"] == "" or float(r["b"]) != 0.0 for r in rows if r["base"] == "0")
    return {"pdf_bytes": pdf.stat().st_size, "omitted_not_drawn": n_om, "series": n_series}


def test_exported_dofiles_rerun_in_new_session():
    stray: list = []
    report: dict = {}

    async def scenario():
        async with mcp_client("export", stray, env=ENV) as client:
            await run(client, f'clear all\nimport delimited using "{DATA}/es_main.csv", clear asdouble')
            r, cfg = await call(client, "stata_event_study", {**ROLES, "controls": ["x", "z"],
                                                                "cluster_candidates": ["state"]})
            assert not r.is_error, text_of(r)
            p = Panel(client, cfg)

            # dynamic sample, bin (defaults)
            st = await p.submit("es_submit", {})
            await export_and_check(client, "dyn_bin", st, report, "snapshot")
            # export dialog: name / folder / snapshot facts; the folder of the last save is
            # remembered (here the do-file just written); data imported from CSV and unchanged -> snapshot needed
            r, x = await call(client, "es_export_do", {"job_id": st["job_id"]})
            assert not r.is_error and not x["written"]
            assert x["suggested_name"] == "event_study_y" and x["snapshot_needed"] and x["snapshot_N"]
            assert x["snapshot_vars"] >= 4
            assert os.path.normcase(x["default_dir"]) == os.path.normcase(str(OUT / "dyn_bin")), x["default_dir"]
            # snapshot unticked: no _data.dta, and the do-file says it needs the unchanged original data
            ns = OUT / "no_snapshot"
            shutil.rmtree(ns, ignore_errors=True)
            ns.mkdir(parents=True)
            r, x = await call(client, "es_export_do", {"job_id": st["job_id"], "path": str(ns / "ns.do"),
                                                       "write": True, "snapshot": False})
            assert not r.is_error and x["written"] and x["snapshot_path"] is None, text_of(r)
            assert not (ns / "ns_data.dta").exists()
            assert "只有在原始数据不变时才能复现" in (ns / "ns.do").read_text(encoding="utf-8")
            # pin it as the baseline for the fixed-sample cases
            await call(client, "es_pin_baseline", {"job_id": st["job_id"]})
            # dynamic, trim, controls
            st = await p.submit("es_submit", {"endpoints": "trim", "controls": ["x", "z"]})
            await export_and_check(client, "dyn_trim_controls", st, report, "snapshot")
            # dynamic, cluster by state, other window and base
            st = await p.submit("es_submit", {"cluster": ["state"], "controls": ["x"], "lead_min": -4,
                                              "lag_max": 3, "base": -2})
            await export_and_check(client, "dyn_cluster_state", st, report, "snapshot")
            # fixed sample: baseline (bin, no controls) vs current (trim + controls)
            st = await p.submit("es_submit_fixed", {"endpoints": "trim", "controls": ["x", "z"]})
            await export_and_check(client, "fixed_trim_controls", st, report, "snapshot")
            # fixed sample with clustering by state and binned endpoints
            st = await p.submit("es_submit_fixed", {"cluster": ["state"], "controls": ["z"]})
            await export_and_check(client, "fixed_cluster_state", st, report, "snapshot")

            # data read from an unchanged .dta: the do-file uses that file, no snapshot
            dta = (OUT / "es_main.dta").as_posix()
            await run(client, f'save "{dta}", replace\nuse "{dta}", clear')
            r, cfg = await call(client, "stata_event_study", {**ROLES})
            p = Panel(client, cfg)
            st = await p.submit("es_submit", {"controls": ["x"]})
            await export_and_check(client, "dyn_from_dta", st, report, "file")

            # a result with an omitted period (all rel=+2 observations dropped): no 0 point there
            await run(client, f'clear all\nimport delimited using "{DATA}/es_gaps.csv", clear asdouble')
            gaps = {**ROLES, "time": "time"}
            r, cfg = await call(client, "stata_event_study", gaps)
            assert not r.is_error, text_of(r)
            p = Panel(client, cfg)
            p.roles = gaps
            st = await p.submit("es_submit", {})
            assert any(c["omitted"] for c in st["result"]["coefficients"]), "es_gaps: expected an omitted period"
            await export_and_check(client, "dyn_gaps_omitted", st, report, "snapshot", gaps)


            # copy only (no path): code returned, nothing written; placeholder when the file is unknown
            r, x = await call(client, "es_export_do", {"job_id": st["job_id"]})
            assert not r.is_error and not x["written"] and x["code"].startswith("* ====") and x["suggested_path"]
            # model tool: preview first, nothing written without confirm
            target = OUT / "model_tool" / "es.do"
            shutil.rmtree(target.parent, ignore_errors=True)
            target.parent.mkdir(parents=True)
            r, x = await call(client, "stata_event_study_export", {"path": str(target)})
            assert x["status"] == "needs_confirmation" and not target.exists() and "confirm=true" in text_of(r)
            r, x = await call(client, "stata_event_study_export", {"path": str(target), "confirm": True})
            assert x["written"] and target.exists(), text_of(r)
            r, x = await call(client, "stata_event_study_export", {"path": str(target), "confirm": True})
            assert r.is_error and "already exists" in text_of(r)
            r, x = await call(client, "stata_event_study_export", {"path": "relative.do", "confirm": True})
            assert r.is_error and "absolute" in text_of(r)
            report["figure_tool"] = await figure_tool_checks(client, st)

    asyncio.run(scenario())
    (ARTIFACTS / "export-report.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    assert not stray, stray
    assert len(report) == 8
    assert report["dyn_gaps_omitted"]["figure"]["omitted_not_drawn"] >= 1

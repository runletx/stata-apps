"""one complete research workflow through the MCP tools, as an AI would drive it (needs Stata).

import csv -> clean (rename, gen, replace, drop if, merge a small table) -> describe / summarize ->
regress + reghdfe with estimates store -> esttab table -> graph exported with stata_graph -> Event Study Lab
with two interactive estimates -> do-file export (preview, then confirm) -> re-run in a NEW Stata session
(batch) and compare with the panel. Every tool result must carry non-empty text content for the AI.
"""

from __future__ import annotations

import asyncio
import json
import shutil

import pytest

from dofile_check import compare, run_batch
from helpers import ARTIFACTS, ROOT, SERVER_ENV, call, mcp_client, text_of

pytestmark = pytest.mark.real_stata

OUT = ARTIFACTS / "workflow"
ENV = {**SERVER_ENV, "STATA_APPS_TEST_SAMPLE_KEYS": "1"}


def readable(r, *, error: bool = False) -> str:
    t = text_of(r)
    assert t.strip() and t.strip() != "(no output)", "empty text content"
    assert bool(r.is_error) == error, t[-2000:]
    return t


def test_research_workflow():
    stray: list = []
    log: dict = {}

    async def scenario():
        shutil.rmtree(OUT, ignore_errors=True)
        OUT.mkdir(parents=True)
        shutil.copy(ROOT / "tests" / "data" / "es_main.csv", OUT / "panel.csv")
        (OUT / "states.csv").write_text("state,region\n" + "".join(f"{s},{1 + (s - 1) // 4}\n" for s in range(1, 13)),
                                        encoding="utf-8")
        o = OUT.as_posix()
        async with mcp_client("workflow", stray, env=ENV) as client:
            async def run(code: str, **kw) -> tuple[str, dict]:
                r, sc = await call(client, "stata_run", {"code": code, **kw})
                return readable(r), sc

            # 1. import + clean
            await run(f'import delimited using "{o}/states.csv", clear\nsave "{o}/states.dta", replace')
            t, _ = await run(f'import delimited using "{o}/panel.csv", clear asdouble')
            assert "3,390 obs" in t
            t, _ = await run("rename y wage\n"
                             "generate double x2 = x^2\n"
                             "replace z = . if z > 2.5\n"
                             "drop if missing(x) & id <= 5\n"
                             f'merge m:1 state using "{o}/states.dta"\n'
                             "assert _merge == 3\n"
                             "drop _merge\n"
                             "label variable wage \"outcome (renamed from y)\"")
            assert "matched" in t
            # 2. describe / summarize / inspect
            t, _ = await run("describe")
            assert "wage" in t and "region" in t
            t, _ = await run("summarize wage x x2 z region")
            assert "Obs" in t
            r, sc = await call(client, "stata_inspect", {"what": "data"})
            t = readable(r)
            assert "region" in t and sc["N"] > 3000
            log["N"] = sc["N"]
            # 3. regress + reghdfe, stored
            await run("regress wage x z\nestimates store ols")
            t, _ = await run("reghdfe wage x z, absorb(id year) vce(cluster id)\nestimates store fe")
            assert "Absorbed degrees of freedom" in t or "HDFE" in t
            r, sc = await call(client, "stata_inspect", {"what": "e"})
            assert "reghdfe" in readable(r)
            # 4. table with esttab (installed package)
            t, _ = await run(f'esttab ols fe using "{o}/table.csv", se star(* 0.1 ** 0.05 *** 0.01) replace')
            table = (OUT / "table.csv").read_text(encoding="utf-8", errors="replace")
            assert "x" in table and "N" in table
            # 5. graph -> stata_graph export (PNG preview for the chat)
            await run("twoway (scatter wage x, msize(tiny)) (lfit wage x), name(fit, replace)")
            r, sc = await call(client, "stata_graph", {"action": "list"})
            assert "fit" in readable(r)
            r, sc = await call(client, "stata_graph", {"action": "export", "name": "fit", "path": f"{o}/fit.png"})
            readable(r)
            assert (OUT / "fit.png").exists() and any(getattr(c, "type", "") == "image" for c in r.content)

            # 6. Event Study Lab: open, two interactive estimates (as the panel does)
            roles = {"outcome": "wage", "id": "id", "time": "year", "first_treat": "g"}
            r, cfg = await call(client, "stata_event_study", {**roles, "controls": ["x", "x2", "z"],
                                                                "cluster_candidates": ["state", "region"]})
            readable(r)
            bk = {"panel_id": "workflow-panel", "session_id": cfg["session_id"], "epoch": cfg["epoch"]}
            last = None
            for v, spec in enumerate([{"controls": ["x"]},
                                      {"controls": ["x", "z"], "endpoints": "trim", "cluster": ["state"]}], start=1):
                r, ack = await call(client, "es_submit", {**roles, **bk, "req_version": v, **spec})
                readable(r)
                for _ in range(300):
                    r, st = await call(client, "es_job", {"job_id": ack["job_id"], "wait_ms": 2000})
                    readable(r)
                    if st["state"] not in ("queued", "running"):
                        break
                assert st["state"] == "done", st
                last = st
            r, _ = await call(client, "stata_event_study_status")
            assert "Specification history (2)" in readable(r)

            # 7. export the do-file: preview first (nothing written), then confirm
            dof = OUT / "event_study.do"
            r, sc = await call(client, "stata_event_study_export", {"path": str(dof)})
            assert "NOT written yet" in readable(r) and not dof.exists()
            r, sc = await call(client, "stata_event_study_export", {"path": str(dof), "confirm": True})
            readable(r)
            assert sc["written"] and sc["job_id"] == last["job_id"] and sc["snapshot_path"]
            # 8. re-run in a NEW Stata session and compare with the panel
            batch = run_batch(dof, OUT / "rerun", "id", "year")
            rep = compare(last["result"], last["result"]["sample"]["keys"], batch)
            log["rerun"] = rep
            # the user's session was not disturbed by the panel / export
            r, sc = await call(client, "stata_inspect", {"what": "e"})
            assert sc["macros"].get("cmd") == "reghdfe" and sc["macros"].get("depvar") == "wage"
            r, sc = await call(client, "stata_inspect", {"what": "data"})
            assert sc["N"] == log["N"] and not any(v["name"].startswith(("_es_", "__es_", "__sa_")) for v in sc["variables"])

    asyncio.run(scenario())
    (ARTIFACTS / "workflow-report.json").write_text(json.dumps(log, indent=1, default=str), encoding="utf-8")
    assert not stray, stray

"""Release checks: environments a new user can be in. No real config file is touched.

* no Stata / a wrong Stata folder: doctor says so with a fix, the server still starts and answers readably;
* paths with Chinese characters and spaces: data files, the working folder and an exported do-file;
* a missing community command (reghdfe hidden from the ado-path): the panel estimate fails readably, the session
  stays usable and the ado-path is restored.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import ARTIFACTS, SERVER_ENV, call, mcp_client, text_of

from stata_apps import config

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "data"
EXE = Path(sys.executable).with_name("stata-apps.exe" if os.name == "nt" else "stata-apps")
BAD_DIR = str(ARTIFACTS / "no-stata-here")


def _cli(*args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    cmd = [str(EXE), *args] if EXE.exists() else [sys.executable, "-m", "stata_apps", *args]
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                          env={**os.environ, "PYTHONIOENCODING": "utf-8", **(env or {})})


def test_doctor_with_a_wrong_stata_folder():
    r = _cli("doctor", "--no-stata", env={"STATA_APPS_STATA_DIR": BAD_DIR})
    out = r.stdout + r.stderr
    assert r.returncode != 0, out
    assert "未找到 / not found" in out and "no utilities/pystata" in out and "STATA_APPS_STATA_DIR" in out, out


def test_find_stata_with_nothing_installed(monkeypatch):
    for v in ("STATA_APPS_STATA_DIR", "STATA_PATH"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setattr(config, "_registry_dirs", lambda: [])
    monkeypatch.setattr(config, "_CANDIDATE_VERSIONS", [])
    loc = config.find_stata()
    assert loc.path is None and any("no Stata 17+ installation found" in p for p in loc.problems)


def test_server_without_stata_answers_readably():
    """With no usable Stata the server still starts, lists its tools and answers stata_run with an error that says
    what to do (instead of hanging or crashing the client)."""
    stray: list = []

    async def scenario():
        env = {**SERVER_ENV, "STATA_APPS_STATA_DIR": BAD_DIR}
        async with mcp_client("edges-nostata", stray, env) as client:
            tools = {t.name for t in (await client.list_tools()).tools}
            assert {"stata_run", "stata_chart", "stata_table"} <= tools
            r, _ = await call(client, "stata_run", {"code": "display 1"})
            t = text_of(r)
            assert r.is_error, t
            assert "STATA_APPS_STATA_DIR" in t or "Stata" in t, t
            return t

    t = asyncio.run(scenario())
    assert not stray, stray
    (ARTIFACTS / "edges-nostata.txt").write_text(t, encoding="utf-8")


@pytest.mark.real_stata
def test_chinese_and_space_paths(tmp_path):
    """Data in a folder whose name has Chinese characters and spaces: import, save, cd, a panel estimate, an exported
    standalone do-file written there, and that do-file re-run by a fresh batch Stata in the same folder."""
    from dofile_check import run_batch

    folder = tmp_path / "数据 文件夹 (测试)"
    folder.mkdir()
    (folder / "面板 数据.csv").write_bytes((DATA / "es_main.csv").read_bytes())
    p = folder.as_posix()
    roles = {"outcome": "y", "id": "id", "time": "year", "first_treat": "g"}
    stray: list = []

    async def scenario():
        async with mcp_client("edges-paths", stray) as client:
            code = "\n".join([ "clear all", f'cd "{p}"', 'import delimited using "面板 数据.csv", clear asdouble',
                               'save "面板 数据.dta", replace', 'use "面板 数据.dta", clear', 'display "N=" c(N)'])
            r, sc = await call(client, "stata_run", {"code": code})
            assert not r.is_error and "N=3390" in text_of(r), text_of(r)
            r, cfg = await call(client, "stata_event_study", {**roles, "controls": ["x"]})
            assert not r.is_error, text_of(r)
            bk = {"panel_id": "edges-paths", "session_id": cfg["session_id"], "epoch": cfg["epoch"]}
            _, ack = await call(client, "es_submit", {**roles, **bk, "req_version": 1, "controls": ["x"]})
            for _ in range(300):
                _, st = await call(client, "es_job", {"job_id": ack["job_id"], "wait_ms": 2000})
                if st["state"] not in ("queued", "running"):
                    break
            assert st["state"] == "done", st
            out = folder / "事件 研究.do"
            r, sc = await call(client, "stata_event_study_export", {"path": str(out), "confirm": True})
            assert not r.is_error and sc.get("written"), text_of(r)
            return out, st["result"]["N"]

    out, n = asyncio.run(scenario())
    assert not stray, stray
    code = out.read_text(encoding="utf-8")
    assert "reghdfe" in code and "面板 数据.dta" in code, code[:400]
    batch = run_batch(out, folder / "重新 运行", "id", "year")
    assert batch["N"] == n, (batch["N"], n)


@pytest.mark.real_stata
def test_missing_community_command_is_reported():
    """reghdfe hidden from the ado-path: the estimate fails with Stata's own message (r(199), the command name)
    and a readable hint; the session keeps working once the ado-path is restored."""
    stray: list = []

    async def scenario():
        async with mcp_client("edges-noreghdfe", stray) as client:
            r, _ = await call(client, "stata_run", {"code": f'clear all\nimport delimited using "{DATA.as_posix()}/es_main.csv", '
                                                             'clear asdouble\nquietly findfile reghdfe.ado\n'
                                                             'local where "`r(fn)\'"\nadopath - PLUS\ncapture which reghdfe\n'
                                                             'display "hidden=" _rc'})
            t = text_of(r)
            assert not r.is_error and "hidden=111" in t, t
            r, d = await call(client, "es_estimate", {"outcome": "y", "id": "id", "time": "year", "first_treat": "g"})
            msg = text_of(r)
            ok_after = None
            await call(client, "stata_run", {"code": "adopath + PLUS"})
            r2, d2 = await call(client, "es_estimate", {"outcome": "y", "id": "id", "time": "year", "first_treat": "g"})
            ok_after = (not r2.is_error) and bool(d2.get("N"))
            return r.is_error, msg, ok_after

    is_err, msg, ok_after = asyncio.run(scenario())
    assert not stray, stray
    (ARTIFACTS / "edges-noreghdfe.txt").write_text(msg, encoding="utf-8")
    assert is_err, msg
    assert "reghdfe" in msg and "ssc install reghdfe" in msg, msg
    assert ok_after

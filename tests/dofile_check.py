"""Run an exported do-file in a NEW Stata process (batch mode) and compare it with the panel's result.

``StataMP-64.exe /e do wrapper.do`` starts a fresh Stata (nothing shared with the MCP worker). The wrapper
runs the exported do-file unchanged, then writes e(b), the standard errors, e(N), the pre-trend F/p and
e(sample) (as unit + time rows) to text files that are compared here with the panel result.
"""

from __future__ import annotations

import csv
import re
import subprocess
from pathlib import Path

from stata_apps.config import find_stata

TOL = 1e-8

WRAPPER = r"""
{repeat}do "{dofile}"
estimates restore es_current
file open __fh using "{out}/res.txt", write replace text
file write __fh "N" _tab %24.17g (e(N)) _n
file write __fh "F" _tab %24.17g (es_pretrend_F) _n
file write __fh "p" _tab %24.17g (es_pretrend_p) _n
local __names : colnames e(b)
foreach __n of local __names {{
    file write __fh "b" _tab "`__n'" _tab %24.17g (_b[`__n']) _tab %24.17g (_se[`__n']) _n
}}
file close __fh
capture graph describe es_figure
if !_rc {{
    graph export "{out}/figure.pdf", as(pdf) name(es_figure) replace
    frame _es_fig: export delimited s k x b se base om using "{out}/figure_data.csv", replace
}}
keep if _es_sample
keep {i} {t}
export delimited using "{out}/sample.csv", replace
"""


def stata_exe() -> Path:
    loc = find_stata()
    assert loc.path is not None, loc.problems
    for exe in ("StataMP-64.exe", "StataSE-64.exe", "StataBE-64.exe", "Stata-64.exe"):
        if (loc.path / exe).exists():
            return loc.path / exe
    raise AssertionError(f"no Stata executable in {loc.path}")


def batch_env() -> dict:
    """Environment for a batch Stata with its OWN, empty temp folder.

    Stata names its temporary files after the process id (``%TEMP%\ST_<pid>_000001.tmp``). Stale files left by
    Stata processes that ended abnormally can collide with a new process that gets the same id (``file ... already
    exists``, r(602)). A fresh folder per run makes that impossible instead of relying on a re-run."""
    import os
    import tempfile

    d = Path(tempfile.mkdtemp(prefix="sa_stata_tmp_"))
    return {**os.environ, "TEMP": str(d), "TMP": str(d), "TMPDIR": str(d)}


def run_stata_do(path: Path, cwd: Path, timeout: int = 900) -> None:
    """``Stata /e do path`` in a fresh batch Stata with its own temp folder (see :func:`batch_env`)."""
    import shutil

    env = batch_env()
    try:
        subprocess.run([str(stata_exe()), "/e", "do", str(path)], cwd=cwd, timeout=timeout, check=False, env=env)
    finally:
        shutil.rmtree(env["TEMP"], ignore_errors=True)


def run_batch(dofile: Path, workdir: Path, i: str, t: str, timeout: int = 600, twice: bool = False) -> dict:
    """Run ``dofile`` in a fresh batch Stata; returns N, F, p, coefficients by name and the sample rows.

    ``twice``: run it two times in the same session (the do-file must be re-runnable)."""
    workdir.mkdir(parents=True, exist_ok=True)
    for f in ("res.txt", "sample.csv", "wrapper.log", "figure.pdf", "figure_data.csv"):
        (workdir / f).unlink(missing_ok=True)
    w = workdir / "wrapper.do"
    w.write_text(WRAPPER.format(dofile=dofile.as_posix(), out=workdir.as_posix(), i=i, t=t,
                                 repeat=f'do "{dofile.as_posix()}"\n' if twice else ""), encoding="utf-8")
    run_stata_do(w, workdir, timeout)
    log = (workdir / "wrapper.log").read_text(encoding="utf-8", errors="replace") if (workdir / "wrapper.log").exists() else ""
    if not (workdir / "res.txt").exists():
        raise AssertionError(f"batch Stata did not finish the do-file; log tail:\n{log[-3000:]}")
    out: dict = {"coef": {}, "log": log}
    for line in (workdir / "res.txt").read_text(encoding="utf-8").splitlines():
        parts = line.split("\t")
        if parts[0] == "b":
            out["coef"][parts[1]] = (_f(parts[2]), _f(parts[3]))
        else:
            out[parts[0]] = _f(parts[1])
    with (workdir / "sample.csv").open(encoding="utf-8") as fh:
        rows = list(csv.reader(fh))[1:]
    out["sample"] = sorted((float(a), float(b)) for a, b in rows)
    return out


def _f(s: str):
    s = s.strip()
    return None if s in (".", "") else float(s)


_SUFFIX = re.compile(r"_(m|p)(\d+)$")


def rel_of(name: str) -> int | None:
    name = name.removeprefix("o.")  # omitted coefficient (b = se = 0 is still checked)
    m = _SUFFIX.search(name)
    if not m or not name.startswith(("_es", "__es")):
        return None
    k = int(m.group(2))
    return -k if m.group(1) == "m" else k


def compare(fit: dict, sample_keys: list, batch: dict, tol: float = TOL) -> dict:
    """Panel fit (es result) vs the batch run. Returns a small report; raises AssertionError on mismatch."""
    rep = {"N": (fit["N"], batch["N"]), "max_abs_diff_b": 0.0, "max_abs_diff_se": 0.0, "n_coef": 0}
    assert int(batch["N"]) == int(fit["N"]), f"e(N): panel {fit['N']} vs do-file {batch['N']}"
    by_rel = {rel_of(n): v for n, v in batch["coef"].items() if rel_of(n) is not None}
    for c in fit["coefficients"]:
        k = c["rel_time"]
        b, se = by_rel[k]
        if c["omitted"]:
            assert b == 0 and se == 0, (k, b, se)
            continue
        db, ds = abs(b - c["coef"]), abs(se - c["se"])
        assert db < tol and ds < tol, f"rel {k}: b {c['coef']} vs {b}, se {c['se']} vs {se}"
        rep["max_abs_diff_b"] = max(rep["max_abs_diff_b"], db)
        rep["max_abs_diff_se"] = max(rep["max_abs_diff_se"], ds)
        rep["n_coef"] += 1
    for name, v in (fit.get("controls") or {}).items():
        if v.get("coef") is not None:
            b, se = batch["coef"][name]
            assert abs(b - v["coef"]) < tol and abs(se - v["se"]) < tol, (name, v, b, se)
            rep["n_coef"] += 1
    pt = fit.get("pretrend_test")
    if pt:
        assert abs(batch["F"] - pt["F"]) < tol * max(1, abs(pt["F"])), ("F", pt["F"], batch["F"])
        assert abs(batch["p"] - pt["p"]) < tol, ("p", pt["p"], batch["p"])
        rep["F"], rep["p"] = (pt["F"], batch["F"]), (pt["p"], batch["p"])
    else:
        assert batch["F"] is None, batch["F"]
    panel_rows = sorted((float(a), float(b)) for a, b in sample_keys)
    assert len(panel_rows) == len(batch["sample"]), (len(panel_rows), len(batch["sample"]))
    assert panel_rows == batch["sample"], "e(sample) differs by unit + time"
    rep["sample_rows"] = len(panel_rows)
    return rep

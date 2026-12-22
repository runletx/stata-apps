# Validation

This page summarises how the numbers shown by stata-apps were checked against Stata, and what those checks do
not cover. It describes specific test cases, not a general accuracy guarantee.

## Test environment

| | |
|---|---|
| Machine | The maintainer's development machine, Windows 11 |
| Stata | Stata 18 MP (64-bit), licensed locally |
| Python | 3.11 for the full test suite; 3.12 for the clean-environment wheel install test |
| Data | Synthetic data in [`tests/data/`](tests/data/) (the firm panel's numbers are made up); no private research data |

Validation date: **2026-12-19**, version **0.1.0**. The Python 3.11 run included
real Stata and Mock tests. Stata 17+ is expected to work. Other Stata versions remain untested.

### Running the real Stata tests

From the checkout root in PowerShell, use uv, Python 3.11, a local Stata MP installation with
PyStata and batch execution enabled, and a writable checkout. Install the community packages
`reghdfe` (6.12.3) and `ftools` (2.50.0) as recorded by the Event Study exports, plus
`ivreg2` and its dependency `ranktest` (versions installed at test time, exact versions unrecorded), and
[`estout`](https://repec.sowi.unibe.ch/stata/estout/) (`ssc install estout`; check with `which esttab`), which
`tests/test_workflow.py` calls. `estout` is needed only for this test; Table Kit does not use it.
If discovery fails, set `STATA_APPS_STATA_DIR` to the Stata folder and `STATA_APPS_EDITION` to `mp`.

```powershell
uv sync --python 3.11 --group dev
$env:STATA_APPS_AUTO_OPEN = "off"
uv run python -m pytest -q -m real_stata
```

The tests generate local reports under `tests/_artifacts/`. The clean installation check is separate.

```powershell
powershell -ExecutionPolicy Bypass -File scripts/smoke_wheel.ps1 -Python 3.12 -Build
```

On Python 3.12.13, all seven steps passed for `stata_apps-0.1.0-py3-none-any.whl` in a temporary
environment. They covered installation, wheel contents, version, doctor (10 OK, 5 warnings, 0 errors),
demo, MCP over stdio (regression N = 74 and event study N = 3,388) and setup preview with temporary
client configurations. The full numerical suite ran on Python 3.11 only.

### Demo without Stata on Linux

On 2026-12-22 the maintainer ran `stata-apps demo` by hand on Ubuntu 24.04.5 LTS (x86_64) with Python 3.12.3
and 3.11.18, and it worked on both. This check covers only the demo, which needs no Stata. It is a manual check,
not part of the automated tests, and compares no numbers. Every real Stata test on this page ran on Windows 11.

## Two kinds of tests

| | Real Stata tests | Public CI |
|---|---|---|
| Where | Only on the authorised developer machine (pytest marker `real_stata`) | [`.github/workflows/ci.yml`](.github/workflows/ci.yml), no Stata installed |
| What | Panel values compared with Stata's own output; exported do-files re-run in fresh Stata | Mock engine (results recorded once with real Stata), MCP protocol, browser security, front-end unit and end-to-end tests |
| Statistical comparison | Yes | Recorded chart results are compared with archived reference values ([`test_chartkit_mock.py`](tests/test_chartkit_mock.py), [`test_chartkit_b_mock.py`](tests/test_chartkit_b_mock.py)); real Stata is not started |

A passing CI run does not mean the statistical comparisons passed. Only the real Stata tests compare numbers with
Stata.

## What was compared

The reference comparisons use a mixed absolute and relative tolerance with a scale floor of one:
`abs(a-b) <= tol * max(1, |a|, |b|)`. Below unit scale the bound is absolute. Above it the bound
scales with the larger magnitude. Each tolerance is a test threshold, neither the largest observed
error nor a guarantee for other data.

| Area | Cases | Compared with | Tolerance | Test |
|---|---|---|---|---|
| Descriptive statistics | `tabstat`: default, grouped, listwise, grouped with `if`; 7 statistics | `r(StatTotal)`, `r(Stat#)` | 1e-12 | [`test_tablekit.py`](tests/test_tablekit.py) |
| Correlation | Pearson and Spearman × pairwise and listwise, with Bonferroni and Šidák; 6 combinations | `r(C)`, `r(sig)`, `r(Nobs)` / `r(Rho)`, `r(P)`, `r(Nobs)` | 1e-12 | [`test_tablekit.py`](tests/test_tablekit.py) |
| Regression extraction | 17 configurations (below) | b, SE vs `e(b)`, `e(V)`; p, CI, t/z vs `r(table)`; OR/IRR/RRR vs `estimates replay, or` | b, SE 1e-12; p, CI 1e-10 | [`test_tablekit.py`](tests/test_tablekit.py) |
| Estimation samples | Same N but different rows; columns with `if`, `in`, analytic weights; `reghdfe` dropping singletons; mutually exclusive groups; same rows after the data were changed in place | `e(sample)` row by row | exact | [`test_tablekit.py`](tests/test_tablekit.py) |
| Chart Kit, batch A | 18 charts: line, scatter (full and sampled), bar, histogram, kernel density, point-and-interval, coefficient plot; fits: linear, quadratic with turning point, restricted cubic spline, `lpoly`, `lowess` | An independent calculation of each number (7,047 values) | 1e-9; same command re-run 1e-12; fitted values and bands 1e-8; hand-computed local linear 1e-7 | [`test_chartkit.py`](tests/test_chartkit.py), [`ck_reference.py`](tests/ck_reference.py) |
| Chart Kit, batch B | 21 charts including the node-and-edge cases below: box, band, stacked area, spike, step, Kaplan–Meier, heatmap (correlation, mean, row %), pie, faceted histogram and scatter, scatter matrix | An independent calculation of each number | 1e-9; KM bounds 1e-8 | [`test_chartkit_b.py`](tests/test_chartkit_b.py), [`ck_reference_b.py`](tests/ck_reference_b.py) |
| Node-and-edge charts | Mediation (`sem` + `estat teffects` + `nlcom`), SEM path diagram (`sem`, `gsem`), network (directed and undirected) | Per-equation OLS for the recursive mediation model; delta-method SEs computed from `e(V)`; edge list recomputed from exported data. Batch B and these charts: 3,909 values in total | path b vs OLS 1e-6; SE 1e-10; delta SE and CI 1e-8 | [`test_chartkit_b.py`](tests/test_chartkit_b.py), [`ck_reference_b.py`](tests/ck_reference_b.py) |
| Event Study | Staggered adoption, missing controls, singletons, binned and trimmed endpoints, no never-treated group, empty periods, empty base period, non-absorbing treatment, known simulated effects | A hand-written Stata reference ([`es_reference.py`](tests/es_reference.py)): coefficients, SEs, N, clusters, omitted periods, pre-trend F and p | 1e-8 (largest difference observed: 0) | [`test_event_study_reference.py`](tests/test_event_study_reference.py) |

The two Chart Kit reports (`ck-numbers.json` and `ckb-numbers.json`) count **7,047 + 3,909 = 10,956**
values compared across 18 + 21 charts.

The 17 regression configurations are `regress` (plain; factor variables with clustered SEs; interaction),
`areg`, `xtreg, fe`, `reghdfe` (two-way fixed effects, clustered), `logit, or`, `logistic`, `probit`,
`poisson, irr`, `mlogit`, `ologit`, `heckman`, `sureg`, `ivregress 2sls`, `ivreg2` (no `r(table)`; uses the
`e(b)`/`e(V)` path) and `qreg`. See `MODELS` in [`test_tablekit.py`](tests/test_tablekit.py).

The Event Study reference also calls `reghdfe`, so it checks how stata-apps builds event-time dummies, samples
and tests, not `reghdfe` itself.

The Table Kit and Chart Kit tests also check that reading results leaves the user's data, sort order, `e()`, `r()`, stored
estimates and random-number state unchanged.

## Reproduction in a fresh Stata session

Exported do-files were run with `StataMP-64.exe /e do` in a new batch Stata process that shares nothing with
the MCP server's Stata session.

| Export | Do-files | Result |
|---|---|---|
| Table Kit | 3 (descriptive, Spearman matrix, regression) | Re-run values match the panel: 90 cells, 108 cells and 19 coefficients |
| Chart Kit, batch A | 14 | 4,325 `assert` statements pass; 3 models re-estimated, 10 coefficients and SEs match |
| Chart Kit, batch B and node-and-edge | 15 | 3,218 `assert` statements pass; PDF figures export |
| Event Study | 7 scenarios | Coefficients, SEs, `e(N)`, pre-trend F and p, and `e(sample)` row by row match the panel; largest difference 0 |

The total is **3 + 14 + 15 + 7 = 39** files or scenarios. The two chart batches account for
**4,325 + 3,218 = 7,543** assertions. These count checks within files, not independent test cases.
See the generated `tk-dofiles-rerun.json`, `ck-dofiles-rerun.json` (sum the `asserts` fields),
`ckb-dofiles-rerun.json` and `export-report.json`.

Table Kit and Chart Kit include numerical assertions for covered results, such as
`assert reldif(value, expected) < 1e-8`. Table Kit checks up to 400 values per export: descriptive and
correlation cells in table order; for regressions, coefficient and standard-error values in column order,
plus each model's N. The file's header states "checked X of Y" and says when a larger table is only partly
covered. The three Table Kit files above are under the cap and check every value. Chart checks sample up to
150 evenly spaced points per layer. Event Study checks event-time construction in the file. The test suite independently
compares the estimates after the file runs in a fresh Stata session.

Tests: [`test_tablekit.py`](tests/test_tablekit.py), [`test_chartkit.py`](tests/test_chartkit.py),
[`test_chartkit_b.py`](tests/test_chartkit_b.py), [`test_export.py`](tests/test_export.py),
[`dofile_check.py`](tests/dofile_check.py).

## Known limitations

- Mediation uses the delta method only; no bootstrap.
- `gsem` path diagrams show paths and intervals only; `estat teffects` does not support `gsem`, so there are no
  indirect effects.
- Estimation commands outside the tested list still work but show a warning asking you to check the numbers
  against Stata's own output.
- Kaplan–Meier curves do not support weighted `stset`. Intervals are pointwise log–log, not confidence bands.
- Regression tables and coefficient plots compare Stata data signatures when the worker can trace
  estimation and storage in the current session. They report a match, a change or an unknown version.
  Nested do-files, dynamic commands, imported estimates and resets may leave no reliable signature.
  The check covers data values and structure only. Matching rows alone cannot establish a match, and
  external files, command versions and random state are outside the check.
- Contour plots and geographic maps are unavailable in Chart Kit and have no numerical coverage.
- `lowess` has no confidence band and is refused above 10,000 observations. `lpoly` defaults to degree 1 (Stata's
  default is 0); the chart note states the degree.
- Scatter plots above 20,000 points show a random sample with a fixed seed; N, correlations and fits use the full
  sample.
- A regression do-file re-checks coefficients, SEs and N. It does not reproduce every star, footnote or layout
  detail, and it reproduces the estimation, not earlier data cleaning.
- The turning point interval uses `nlcom` normal critical values; fitted bands use t(`e(df_r)`).

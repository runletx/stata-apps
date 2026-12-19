# Mock engine snapshots

The `*.json.gz` files here are the only data source of the **Mock engine** (`stata-apps demo`, `serve --mock`). Every
number was produced by the real stata-apps back end with Stata 18 and reghdfe, recorded by the `scripts/record_*.py`
scripts on a machine with a licensed Stata; nothing is made up or approximated.

```
uv run python scripts/record_mock.py          # re-record the Event Study snapshots (needs a local Stata, ~5 minutes)
uv run python scripts/record_mock.py main     # one dataset only
uv run python scripts/record_kit.py           # Table Kit
uv run python scripts/record_chart.py         # Chart Kit
```

## Event Study (`main`, `dgp`, `no_never`)

Each snapshot stores the data source (CSV path in `tests/data/` and its SHA-256), the recording date, the Stata /
reghdfe / stata-apps versions, the open-time checks (`es_open`), the variable list, and for every specification of
the grid below the complete result (including the `reghdfe` output) and `e(sample)` (a unit × time bitmap, from which
the Mock engine computes sample changes with the same algorithm as the real back end).

| Snapshot | Data | Recorded specifications |
|---|---|---|
| `main` | `tests/data/es_main.csv` | Controls {none, x, z, x+z} × earliest lead {−3, −5, −8} × latest lag {3, 5, 8} × endpoints {bin, trim} × cluster {id, state}, unit + time fixed effects; unit-only and time-only fixed effects (default window and clustering) × 4 control sets; fixed sample for any two control sets with the default settings (16 pairs) |
| `dgp` | `tests/data/es_dgp.csv` (known true effects) | Controls {none, x} × 9 windows × {bin, trim}; fixed sample, 4 pairs |
| `no_never` | `tests/data/es_no_never.csv` (no never-treated units) | Controls {none, x} × earliest lead {−3, −5, −8, −9} × latest lag {3, 5, 8} × {bin, trim}; under-identified specifications recorded both withheld and exploratory; fixed sample, 4 pairs |

The base period is −1 and the confidence level 95% (the panel changes the level locally). A specification outside the
grid is answered "not recorded", with no numbers; an error of the real back end is returned unchanged.

## Table Kit (`kit.json.gz`)

`scripts/record_kit.py` records the raw results of `stata_table` on `tests/data/tk_firms.csv` (a synthetic firm panel):
the variable list, `estimates dir` and 16 requests (descriptive statistics, Pearson / Spearman matrices with pairwise or
listwise samples and Bonferroni / Šidák corrections, and regression tables of reghdfe, regress, logit and heckman
models). The same recording produces the formatting-engine golden cases in `tests/golden/`.

## Chart Kit (`chart.json.gz`)

`scripts/record_chart.py` records the raw results of `stata_chart` for the 18 reference cases of
`tests/ck_reference.py` on the same firm panel (plus `tests/data/ck_setup.do`). Every case is checked against an
independent calculation while recording (`tests/golden/chart_reference.json`). Other requests are answered "not
recorded".

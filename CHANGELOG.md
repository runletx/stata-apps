# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Documentation
- The demo that needs no Stata (`stata-apps demo`) has been checked by hand on Ubuntu 24.04 with Python 3.11 and
  3.12. Real Stata features are verified on Windows 11 with Stata 18 MP.

## [0.1.0] - 2026-12-19

First public release. Verified on Windows 11 with Stata 18 MP: the full test suite on Python 3.11, and a
clean-environment wheel install with a basic smoke test on Python 3.12. Other platforms and Stata versions are not
yet verified (see [VALIDATION.md](VALIDATION.md)).

### Stata Core
- `stata_run` runs commands, multi-line code or do-files in one persistent Stata session. Errors come back with the
  `r()` code, the failing line, Stata's message and a hint; long output is truncated and `stata_output` reads the
  rest; `help <command>` returns plain text.
- `stata_inspect` (dataset, variables, stored `e()` / `r()` results), `stata_session` (status, reset) and
  `stata_graph` (list graphs; export PNG / SVG / PDF).
- The MCP server and Stata run in separate processes: the MCP channel carries only protocol messages, and a crashed
  or reset Stata worker is reported as such.

### Event Study Lab
- `stata_event_study` opens an interactive `reghdfe` two-way fixed-effects event study on the data in memory:
  covariates, fixed effects, clustering, window, base period, binned or trimmed endpoints, dynamic or fixed sample,
  joint pre-trend test, a pinned baseline with overlay, and specification history. A change to the model
  specification is re-estimated by Stata without another chat turn; display settings (confidence level, display
  range, colours, baseline overlay) never re-run Stata.
- Sample changes between specifications are reported; omitted periods are never drawn as zero; under-identified
  models show no chart; the pre-trend test is never described as "passed"; colour never implies a verdict.
- `stata_event_study_status` reads the specification shown in the panel; `stata_event_study_export` writes a
  standalone do-file (after confirmation) that reproduces the result in a fresh Stata session.
- Publication figures: SVG and 300 dpi PNG from the panel, PDF drawn by Stata; single or double column; English or
  Chinese labels.

### Table Kit
- `stata_table`: descriptive statistics, Pearson / Spearman correlation matrices (pairwise or listwise, optional
  Bonferroni / Šidák correction) and one- or multi-model regression tables from stored estimates. Numbers come from
  Stata; the model only chooses variables and options.
- Samples are compared row by row with `e(sample)` ("same N, different rows" is flagged), and tables say when the
  data changed after estimation or cannot be verified.
- Interactive view and black-and-white three-line paper table; decimals, stars, the statistic in parentheses and
  row names and order are display settings and never re-run Stata.
- Export to editable Word, Excel, LaTeX (booktabs), Markdown, CSV and a do-file that re-runs the commands and
  checks numerical results: up to 400 checks per export for descriptive and correlation tables; for regressions,
  up to 400 coefficient and standard-error values plus each model's N (not stars or layout). The file states
  how many values it checks ("checked X of Y") and says when a large table is only partly covered.

### Chart Kit and Graph Viewer
- `stata_chart`: line, scatter (fixed-seed sampling above 20,000 points, always labelled), bar, histogram, kernel
  density, box, point and interval (group means or coefficient plots of up to four models), interval bands and
  stacked areas, spikes and steps, Kaplan–Meier survival curves, heatmaps, pie charts, small multiples and scatter
  matrices, and node-and-edge diagrams (mediation, SEM path diagrams, networks).
- Fitted curves are estimated by Stata: linear, quadratic (turning point with a delta-method interval), restricted
  cubic spline and `lpoly` with pointwise confidence bands, and `lowess` (no confidence band). A mediation diagram can be re-fitted from the
  panel with other variables using a fixed `sem` template.
- Every chart has an interactive view and a black-and-white paper figure (SVG / PNG from the panel, PDF drawn by
  Stata), chart-data CSV and a do-file that re-runs the Stata commands and asserts the results (up to 150 evenly
  spaced points per layer).
- `stata_graph_view` shows graphs drawn by Stata itself (zoom, switch graphs, export by `graph export`).

### Panels and clients
- One front end for every panel: embedded in MCP Apps clients (for example Claude Desktop) or opened as a companion
  browser workbench on a single-use loopback link in clients without embedded UI; the view follows the client's
  declared capabilities, and `stata_open_panel` renews a link.
- English and Simplified Chinese interface (automatic or manual), light and dark themes.
- The export dialog checks names on the spot, does not overwrite existing files by default and remembers the last
  folder.

### Tooling
- `stata-apps doctor` checks the environment (Python, Stata location and edition, pystata, community commands).
- `stata-apps setup` previews, applies and rolls back MCP configuration for Claude Desktop, Claude Code, Codex and
  other clients, keeping a backup and leaving other entries untouched.
- `stata-apps demo --open` opens Event Study Lab in the browser on results recorded from real Stata (clearly
  marked "Mock"; only the recorded specifications; no Stata needed). Without `--open` it prints the link; Ctrl+C
  quits.

### Known limitations
- Only Windows with Stata 18 has been verified; macOS, Linux and Stata 17 / 19 are untested.
- Event Study Lab estimates two-way fixed-effects models with `reghdfe`; heterogeneity-robust estimators are not
  included.
- Contour and geographic maps are not part of this release.

[Unreleased]: https://github.com/runletx/stata-apps/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/runletx/stata-apps/releases/tag/v0.1.0

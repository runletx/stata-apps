<p align="center">
  <img src="assets/stata-apps-mark.svg" width="72" alt="stata-apps logo">
</p>

<h1 align="center">stata-apps</h1>

<p align="center">
  <b>The interactive Stata workbench for AI agents.</b><br>
  <i>Real Stata. Interactive analysis. Reproducible research.</i><br>
  Run Stata, explore models, and export publication-ready results directly inside your AI chat or browser.
</p>

<p align="center">
  <img alt="Version 0.1.0 (alpha)" src="https://img.shields.io/badge/version-0.1.0%20alpha-555">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-4A4FD6"></a>
  <img alt="Python 3.11 | 3.12" src="https://img.shields.io/badge/python-3.11%20%7C%203.12-4A4FD6">
  <img alt="Tested on Windows 11 + Stata 18" src="https://img.shields.io/badge/tested%20on-Windows%2011%20%2B%20Stata%2018-555">
</p>

<p align="center">
  English · <a href="README.zh-CN.md">简体中文</a> · <a href="#quick-start">Quick start</a> · <a href="#chart-gallery">Gallery</a> · <a href="VALIDATION.md">Validation</a>
</p>

<p align="center">
  <img src="docs/demo/event-study-browser.gif" width="860" alt="Event Study Lab in the companion browser workbench">
  <br>
  <sub>Event Study Lab in the companion browser workbench · live Stata · synthetic data · <a href="docs/demo/event-study-browser.png">Still image</a></sub>
</p>

> **Not affiliated with StataCorp.** stata-apps is an independent open-source project. Stata is a registered
> trademark of StataCorp LLC. You need your own licensed Stata installation; this package does not ship any
> StataCorp files.

## Quick start

**1. Install** (Python 3.11 or 3.12):

```bash
uv tool install --python 3.11 stata-apps
# or
pipx install --python 3.11 stata-apps
```

**Try it without Stata (optional):**

```bash
stata-apps demo --open
```

This opens Event Study Lab in your browser on results recorded earlier with real Stata. Only the recorded
specifications are available and the page is labelled "Mock". Without `--open` it prints a link to open
yourself; press Ctrl+C to quit.

**2. Check the environment and connect your AI client:**

```bash
stata-apps doctor          # finds Stata, checks the setup
stata-apps setup           # preview: what would change in each client's config
stata-apps setup --apply   # write it
```

`setup --apply` adds a `stata-apps` entry to the configs of supported clients (Claude Desktop, Claude Code,
Codex, Antigravity, OpenCode), keeps backups and leaves other entries untouched. Add `--client claude-desktop`
(or another client) to limit it to one client; `stata-apps setup --rollback` undoes it.

> Once connected, the AI client can run any Stata code in your session through `stata_run`, with your
> permissions. See [SECURITY.md](SECURITY.md).

**3. Open a new conversation and ask**, for example:

> **Save your work or use a fresh session.** `sysuse auto, clear` replaces the dataset in memory.

- *"Use stata-apps: run `sysuse auto, clear` and show summary statistics for price, mpg and weight."*
- *"Regress price on mpg and weight and store it as m1, add foreign and store it as m2, then show m1 and m2 as a
  regression table."*
- *"Draw a scatter plot of price against mpg with a quadratic fit."*

For Event Study Lab, import the [synthetic panel](tests/data/es_main.csv) in a fresh session and ask:

- *"Open Event Study Lab with outcome y, unit id, time year, first treatment year g and control x.
  Cluster by id, pin the baseline, then compare it with the model without x."*

Tips:

- After installing or upgrading, **quit the client completely** and start a **new conversation**. An open
  conversation keeps the old tool list.
- If you have more than one Stata tool installed, say **"use stata-apps"**.
- The Event Study Lab needs the community packages `reghdfe` and `ftools`; `stata-apps doctor` checks them and
  prints install instructions.

<details>
<summary>Install from source, manual config, environment variables</summary>

From source (requires [uv](https://docs.astral.sh/uv/); Node.js is not needed, the built panel is committed):

```bash
git clone https://github.com/runletx/stata-apps.git
cd stata-apps
uv sync
uv run stata-apps doctor
uv run stata-apps setup --apply
```

Manual MCP config. This is what `stata-apps setup` writes for Claude Desktop (`claude_desktop_config.json`); merge
the `stata-apps` entry into an existing `mcpServers` object and use your own paths:

```json
{
  "mcpServers": {
    "stata-apps": {
      "command": "C:\\path\\to\\stata-apps.exe",
      "args": ["serve"],
      "env": {
        "PYTHONUNBUFFERED": "1",
        "PYTHONIOENCODING": "utf-8",
        "STATA_APPS_STATA_DIR": "C:\\Program Files\\Stata18",
        "STATA_APPS_EDITION": "mp"
      }
    }
  }
}
```

Other clients use other formats: Claude Code adds `"type": "stdio"`, OpenCode uses a `command` array with
`environment`, and Codex uses TOML (`~/.codex/config.toml`):

```toml
[mcp_servers.stata-apps]
command = "C:\\path\\to\\stata-apps.exe"
args = ["serve"]

[mcp_servers.stata-apps.env]
PYTHONUNBUFFERED = "1"
PYTHONIOENCODING = "utf-8"
STATA_APPS_STATA_DIR = "C:\\Program Files\\Stata18"
STATA_APPS_EDITION = "mp"
```

`stata-apps setup` (preview without `--apply`) prints the exact entry for each client.

Environment variables: `STATA_APPS_STATA_DIR` (Stata folder), `STATA_APPS_EDITION` (`mp` / `se` / `be`),
`STATA_APPS_LOG_FILE` (optional log file), `STATA_APPS_PROJECT_DIR` (suggested folder for exports),
`STATA_APPS_AUTO_OPEN` (`fallback` by default, `now` or `off`).

Use `uv tool install` rather than `uvx` before `setup`: `setup` writes the absolute path of the executable, and a
`uvx` environment is temporary.

</details>

## Why

If all you need is to run a do-file, Stata in batch mode plus a log the agent can read works well, and stata-apps
does not try to replace that. It covers what comes after the run. Applied research is iteration: add a control,
change the fixed effects, cluster differently, check what happened to the sample, compare with the previous column.

- **Numbers come from Stata, not from the model.** Tables and charts built through `stata_table` and `stata_chart`
  take their values from Stata's results; the model chooses variables and options but cannot pass in statistics.
  Tables export as editable Word three-line tables, LaTeX and other formats.
- **Re-estimate without another chat turn.** In Event Study Lab, change a control or the event window and Stata
  re-estimates within validated parameters. A mediation diagram refits a fixed `sem` template when you switch
  variables.
- **Changes are flagged.** Sample changes between specifications are reported. Regression tables and coefficient
  plots check whether the data changed after estimation, and say so when that cannot be verified.
- **Exports are re-run.** The test suite re-runs exported do-files in a fresh Stata session and compares the
  results with the panel ([Validation](VALIDATION.md)).
- **One session that stays open.** The AI client and the panel share **one persistent Stata session**, so data and
  stored estimates stay in memory between steps.

**Explore specifications, not significance.** Event Study Lab shows changes in samples, controls and
fixed effects without ranking or colouring results by significance.

## Chart gallery

Every number in these panels was computed by a local Stata 18. Data: Stata's example datasets (`sysuse auto`,
`nlsw88`, `cancer`) and the repository's synthetic data. Click a thumbnail for the full image; sources and commands
are listed in [docs/demo/gallery](docs/demo/gallery/README.md).

<table>
  <tr>
    <td align="center" width="33%"><a href="docs/demo/gallery/fit-quadratic.png"><img src="docs/demo/gallery/fit-quadratic.png" width="260" alt="Quadratic fit with a pointwise 95% CI and turning point"></a><br><sub>Quadratic fit with a pointwise 95% CI and turning point</sub></td>
    <td align="center" width="33%"><a href="docs/demo/gallery/coefplot.png"><img src="docs/demo/gallery/coefplot.png" width="260" alt="Coefficient plot, three models"></a><br><sub>Coefficient plot, three models</sub></td>
    <td align="center" width="33%"><a href="docs/demo/gallery/kaplan-meier.png"><img src="docs/demo/gallery/kaplan-meier.png" width="260" alt="Kaplan–Meier survival curves"></a><br><sub>Kaplan–Meier survival curves</sub></td>
  </tr>
  <tr>
    <td align="center" width="33%"><a href="docs/demo/gallery/heatmap-corr.png"><img src="docs/demo/gallery/heatmap-corr.png" width="260" alt="Correlation heatmap"></a><br><sub>Correlation heatmap</sub></td>
    <td align="center" width="33%"><a href="docs/demo/gallery/scatter-matrix.png"><img src="docs/demo/gallery/scatter-matrix.png" width="260" alt="Scatter matrix"></a><br><sub>Scatter matrix</sub></td>
    <td align="center" width="33%"><a href="docs/demo/gallery/box.png"><img src="docs/demo/gallery/box.png" width="260" alt="Box plot by group"></a><br><sub>Box plot by group</sub></td>
  </tr>
  <tr>
    <td align="center" width="33%"><a href="docs/demo/gallery/mediation.png"><img src="docs/demo/gallery/mediation.png" width="260" alt="Mediation diagram"></a><br><sub>Mediation diagram</sub></td>
    <td align="center" width="33%"><a href="docs/demo/gallery/sem-path.png"><img src="docs/demo/gallery/sem-path.png" width="260" alt="SEM path diagram"></a><br><sub>SEM path diagram</sub></td>
    <td align="center" width="33%"><a href="docs/demo/gallery/network.png"><img src="docs/demo/gallery/network.png" width="260" alt="Network graph"></a><br><sub>Network graph</sub></td>
  </tr>
  <tr>
    <td align="center" width="33%"><a href="docs/demo/gallery/event-study.png"><img src="docs/demo/gallery/event-study.png" width="260" alt="Event Study Lab"></a><br><sub>Event Study Lab</sub></td>
    <td align="center" width="33%"><a href="docs/demo/gallery/regression-table.png"><img src="docs/demo/gallery/regression-table.png" width="260" alt="Regression table, paper style"></a><br><sub>Regression table, paper style</sub></td>
    <td align="center" width="33%"><a href="docs/demo/gallery/graph-viewer.png"><img src="docs/demo/gallery/graph-viewer.png" width="260" alt="Graph Viewer, native Stata graph"></a><br><sub>Graph Viewer, native Stata graph</sub></td>
  </tr>
</table>

**Tour (67 s):** Watch Event Study Lab, Chart Kit, Table Kit and Graph Viewer with live Stata.

https://github.com/user-attachments/assets/575317ee-6ae3-47ad-af2e-859004a582f2

## Features

- **Stata Core.** Run commands and do-files in a persistent session, read datasets and stored results, export and
  view native Stata graphs. Errors come back with the `r()` code, the failing line and a hint.
- **Table Kit.** Descriptive statistics, correlation matrices (Pearson / Spearman, pairwise / listwise) and
  regression tables from stored estimates. Samples are compared row by row with `e(sample)`, so "same N, different
  rows" is flagged. Switch between an interactive view and a three-line publication table; export Word, Excel,
  LaTeX, Markdown, CSV or a do-file.
- **Chart Kit.** Line, scatter, bar, histogram, kernel density, point-and-interval and coefficient plots, box,
  band, area, spike, step and Kaplan–Meier, heatmap, pie, facets and scatter matrices, plus mediation, SEM path
  and network diagrams. Fitted curves (quadratic with turning point, splines, `lpoly`, `lowess`) come from Stata;
  the panel never smooths or bins data itself.
- **Event Study Lab.** `reghdfe` two-way fixed-effects event studies: covariates, fixed effects, clustering,
  window, base period, binned or trimmed endpoints, fixed or dynamic sample, joint pre-trend test, pinned baseline
  and specification history.
- **Graph Viewer** displays and exports native Stata graphs only.
- **Exports** include do-files for supported analyses and publication figures in SVG, 300 dpi PNG and PDF.
- **Mock demo.** `stata-apps demo` opens the workbench on results recorded with real Stata, with a permanent
  "Mock" badge. No Stata needed.

Chart Kit and Table Kit use fixed Stata templates and preserve your data and stored estimates. Stata also
estimates fitted curves temporarily and restores the prior state. Live calculations run in Stata; Mock mode uses
recorded results.

<details>
<summary>Architecture</summary>

```mermaid
flowchart TD
    A["AI client"] --> B["MCP / MCP Apps"]
    B -->|fallback| W["Companion browser workbench"]
    B --> P["Panel tools"]
    W --> P
    P --> C["Scientific Apps"]
    P --> D["Chart Kit"]
    P --> E["Table Kit"]
    P --> F["Graph Viewer"]
    B -->|stata_run| G["Stata Core · server process + worker subprocess"]
    C --> G
    D --> G
    E --> G
    F --> G
    G --> H["PyStata"] --> I["Licensed local Stata"]
```

</details>

<details>
<summary>Model-visible tools</summary>

| Tool | What it does |
|---|---|
| `stata_run` | Run commands, multi-line code or a do-file in a persistent Stata session |
| `stata_output` | Full text of a truncated output |
| `stata_inspect` | Dataset structure, variables, and stored results (`e()`, `r()`) |
| `stata_graph` | List graphs in memory; export PNG / SVG / PDF |
| `stata_graph_view` | Show native Stata graphs in the panel |
| `stata_session` | Session status; reset (restarts the Stata worker and says so) |
| `stata_table` | Summary, correlation and regression tables |
| `stata_chart` | Interactive charts and publication figures |
| `stata_open_panel` | Open or renew a browser link for a result |
| `stata_event_study` | Open the Event Study Lab on the data in memory |
| `stata_event_study_status` | The specification and result currently selected in the panel |
| `stata_event_study_export` | Standalone do-file for the panel's result (writes only after confirmation) |

Panel-only tools (`kit_*`, `es_*`, `gv_*`) are hidden from the model.

</details>

<details>
<summary>Econometric display principles</summary>

- Omitted periods are never drawn as zero; the base period is labelled as the normalised base.
- Under-identified event-study models produce no chart, only the reason and how to fix it.
- The pre-trend test has three states: not rejected ("does not mean parallel trends hold"), rejected, or not
  available. Nothing is ever called "passed".
- Colour never implies a verdict: no green / red for significant / insignificant.
- Staggered adoption triggers a note on TWFE bias under heterogeneous effects.

</details>

## Works with

**Requirements** — Licensed Stata with PyStata and Python 3.11 or 3.12.

**Tested on** — Windows 11 + Stata 18 MP with Python 3.11 (full suite) and 3.12 (wheel smoke test).
Stata 17+ is expected to work. Versions other than 18 have yet to be tested.
The demo that needs no Stata (`stata-apps demo`) has also been checked by hand on Ubuntu 24.04 with
Python 3.11 and 3.12.

Claude Desktop, **Codex (desktop app)** and Antigravity have been tested with embedded panels.
In other MCP clients, including OpenCode and command-line clients, panels open automatically in the
companion browser workbench by default. Both modes share the same Stata session. Support in `setup`
covers configuration and does not imply every interaction has been tested in that client.

## How we verify

Validation compares 10,956 chart values across 39 charts with independent calculations, checks regression
extraction in 17 configurations of 15 estimation commands, and re-runs 39 exported do-files or scenarios in a fresh
Stata session (the chart do-files among them run 7,543 assertions). Numerical results are tested against Stata's
native output or independent reference calculations using case-specific numerical tolerances, as tight as 1e-12.
See [VALIDATION.md](VALIDATION.md) for coverage and limitations.

Exported do-files reproduce supported analyses from the original data or a saved snapshot. Table Kit and
Chart Kit exports include numerical checks for covered results. Table Kit checks up to 400 values per export
(regressions: coefficients and standard errors, plus each model's N). Chart Kit samples up to 150 evenly
spaced points per layer. Event Study exports are independently verified by the test suite in fresh Stata sessions.
The file itself checks event-time construction. The suite compares the estimates.

The maintainer runs numerical tests locally with licensed Stata. Public CI covers Mock, protocol and front-end tests.

## Demos and screenshots

Click a cover to play the demo.

| Chart Kit | Table Kit |
|---|---|
| [![Chart Kit](docs/demo/chart-kit.png)](docs/demo/chart-kit.gif) | [![Table Kit](docs/demo/table-kit.png)](docs/demo/table-kit.gif) |
| Scatter with a quadratic fit, switched to linear and lowess, then the paper figure | Three regression models: t statistics in parentheses, then the paper three-line table |

| Embedded in an MCP Apps host |
|---|
| [![Event Study Lab embedded in the MCP Apps reference host](docs/demo/main-reference-host.png)](docs/demo/main-reference-host.gif) |
| Event Study Lab embedded in the official MCP Apps reference host ([`basic-host`](https://github.com/modelcontextprotocol/ext-apps/tree/main/examples/basic-host)). The tools are called from the host's tool form; there is no AI model in it. |

The mediation re-fit and the Word export are shown in the [67-second tour](https://github.com/user-attachments/assets/575317ee-6ae3-47ad-af2e-859004a582f2).

| Chat card, light | Chat card, dark |
|---|---|
| <img src="assets/readme-chat-light.png" alt="Chat card, light theme"> | <img src="assets/readme-chat-dark.png" alt="Chat card, dark theme"> |

| Browser workbench | Publication figure (exported PNG) |
|---|---|
| <img src="assets/readme-workbench.png" alt="Browser workbench"> | <img src="assets/readme-figure.png" alt="Publication figure"> |

## Security

- Enable stata-apps only in AI clients you trust. Review commands that can modify data or files.
- Stata computes locally. Results sent back to your AI client are subject to its provider’s data policies.
- **`stata_run` is trusted local code execution**, exactly like typing into your own Stata. There is no sandbox.
- **The panel's interface is structured.** It takes parameters only, checks variable names against the data, and
  has no route that runs free-form Stata code.
- **Browser mode** binds `127.0.0.1` only, checks `Host` and `Origin`, and requires a single-use link plus a CSRF
  header and session cookie.
- Exports write only after you confirm, and do not overwrite an existing file by default.

Report vulnerabilities privately through GitHub as described in [SECURITY.md](SECURITY.md).

## Limitations

- The Event Study Lab covers `reghdfe` TWFE with absorbing treatment; heterogeneity-robust DID estimators are planned.
- One Stata session per server instance. If the worker restarts, the session is reset and you are told.
- Do-files omit unrecorded data cleaning and may omit stars, footnotes and layout details.
- More in [VALIDATION.md](VALIDATION.md#known-limitations).

## Roadmap

| Version | Plan |
|---|---|
| v0.1.x | Stability fixes from real use; more tested environments |
| v0.2 | Modern DID (`did_imputation`, `csdid`, `eventstudyinteract`) side by side with TWFE |
| v0.3 | Specification curve |

## Related projects

There are several community Stata MCP servers, mostly for running Stata code from an AI client. stata-apps is an
independent implementation focused on interactive, reproducible econometrics in the conversation. It can be
installed alongside them: `setup` only touches its own `stata-apps` entry.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md). Changes are listed in
[CHANGELOG.md](CHANGELOG.md).

## Citation

If you use stata-apps in your research, please cite it with the metadata in [CITATION.cff](CITATION.cff).

## License

[MIT](LICENSE). Stata and PyStata are products of StataCorp LLC and are not covered by this license.

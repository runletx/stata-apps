# Demos

Recorded with live Stata 18 using example and synthetic datasets: every number was computed by a local Stata 18.
The data are Stata's own example datasets (`sysuse auto`, `nlsw88`, `cancer`) or synthetic data generated for the demos (the panels
in `tests/data/` and a staggered-adoption panel built in Stata). Recordings use the English interface and the light
theme.

| Demo | Files | What it shows | How it was recorded |
|---|---|---|---|
| Event Study Lab | [MP4](event-study-browser.mp4) · [GIF](event-study-browser.gif) · [still](event-study-browser.png) | Pin a baseline, add the controls x and z, Stata re-estimates each time and the sample change is reported (synthetic panel `tests/data/es_main.csv`) | Playwright driving the companion browser workbench (`scripts/demo/event_study_browser.mjs`) |
| Chart Kit | [MP4](chart-kit.mp4) · [GIF](chart-kit.gif) · [still](chart-kit.png) | Scatter with a quadratic fit, switched to linear and lowess (fitted by Stata), then the paper figure (`sysuse auto`) | Playwright, companion browser workbench (`scripts/demo/chart_kit_browser.mjs`) |
| Table Kit | [MP4](table-kit.mp4) · [GIF](table-kit.gif) · [still](table-kit.png) | Three regression models, t statistics in parentheses, paper three-line table (`sysuse auto`) | Playwright, companion browser workbench |
| Event Study Lab, embedded | [MP4](main-reference-host.mp4) · [GIF](main-reference-host.gif) · [still](main-reference-host.png) | The same panel embedded in an MCP Apps host: pin, add two controls, re-estimation, sample-change notice (synthetic panel built in Stata) | The MCP Apps reference host ([ext-apps `basic-host`](https://github.com/modelcontextprotocol/ext-apps/tree/main/examples/basic-host)); the tools are called from the host's tool form, there is no AI model in it |
| Tour (67 s) | [MP4](tour.mp4) · [cover](tour.png) | Event Study Lab, Chart Kit (several chart types, re-fits), Table Kit (paper table, Word export), Graph Viewer | Playwright, companion browser workbench; only page-loading time is cut |

The [chart gallery](gallery/README.md) has twelve stills of the panels with their data sources and Stata commands.

## Re-recording

The scripts are in [`scripts/demo/`](../../scripts/demo/) and need a local Stata, the repository's `.venv` and
`frontend` dependencies, Microsoft Edge (Playwright drives it headless) and `ffmpeg`:

- `node scripts/demo/event_study_browser.mjs` and `node scripts/demo/chart_kit_browser.mjs` — the two short browser
  demos;
- `node scripts/demo/gallery.mjs` — the gallery stills;
- `node scripts/demo/tour.mjs` — the tour video and its cover;
- `node scripts/demo/record_reference_host.mjs`, then `node scripts/demo/cut_reference_host.mjs` — the reference-host
  demo (set `EXTAPPS_DIR` to a built clone of `modelcontextprotocol/ext-apps`; the steps are at the top of the script).

The Table Kit demo was recorded once with Playwright against the same workbench; `tour.mjs` covers the same panel.
The README stills in `assets/` come from the "readme stills" test in `frontend/e2e/demo.spec.ts` (it writes them to
`docs/img/`; copy the four `readme-*.png` files to `assets/`).

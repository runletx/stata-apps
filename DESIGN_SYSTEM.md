<img src="docs/brand/stata-apps-mark.svg" width="40" alt="stata-apps">

# stata-apps Design System — Scientific Minimalism

A small, shared design language for every stata-apps panel (today: Event Study Lab; later: coefficient plots,
modern DID comparisons, specification curves, placebo, heterogeneity and marginal-effect plots).

**One sentence:** a journal figure sitting in a very quiet tool. In chat it is a refined result card, in the
browser a modern workbench, in the paper a rigorous black-and-white figure — three presentations, one language.

> **Frozen (2026-12-11).** The C3 visual system is frozen: tokens, type scale, components, the two
> layouts and both chart styles stay as documented here. New charts reuse them; changes to the system itself
> need the maintainer's approval. C3.1 added only the language switch, segmented / swatch rules, the short baseline
> line and the quieter Mock badge.

The final visual reference (approved in December 2026; the reference images are kept with the maintainer):
`ref-1-chat-light.png` (chat card, light — the target of layout A), `ref-2-system-board.png` (brand colours,
type scale, key components, chart styles, light / dark / narrow cards, paper export), `ref-3-chat-dark.png`,
`ref-4-paper-figure.png`. Numbers in the references are illustrative; the product always shows real estimates.

> 中文要点：品牌靛蓝 #5B57E6 突出「当前模型」和「可操作 / 已选中」，中性灰表示基准；状态色只表示软件或方法状态；
> **任何颜色都不评判研究结果**。聊天里是卡片（A），浏览器里是工作台（B），同一套 token 和组件。识别不足时图退场，
> 原因和改法占主位。论文图永远白底黑灰（学术主题），与交互图分开。新图表先用 Chart Kit 和 Publication Export。

| Layer | Frontend | Backend (Stata) |
|---|---|---|
| Design System (tokens, controls, layout, icons, small components) | `frontend/src/design/` | — |
| Interface copy (English / Chinese) | `frontend/src/i18n.ts` | warnings carry `en` / `zh` |
| Chart Kit (interactive panel charts, ECharts; heat cells) | `frontend/src/chartkit/` | — |
| Kit base + Table Kit (`chart.html` panel, tables, formatting engine, exports) | `frontend/src/kit/` | `src/stata_apps/kit/` |
| Publication Export (paper figures: SVG / PNG / PDF) | `frontend/src/pubfig/` | `src/stata_apps/pubfig.py` |
| App-specific (Event Study) | `Lab.tsx`, `Chart.tsx`, `figure.ts`, `style.css` | `figure.py` |
| Brand assets | `docs/brand/` | — |

## 1. Brand

| | |
|---|---|
| Mark | Rounded indigo tile; a zero line, a hollow reference point and two estimates with CIs (the smallest abstraction of a coefficient plot). No letter S; nothing borrowed from StataCorp or any other brand. |
| Files | `docs/brand/stata-apps-mark.svg` (≥ 24 px), `-mark-16.svg` (16–20 px), `-mark-mono.svg`, `-lockup-light/dark.svg` |
| Lockup | `<BrandLockup app="Event Study Lab">`: mark 22 px + `stata-apps` (16 / 600) + hairline divider + app name (14, secondary) — ref-1 top left |
| Icons | 16 px grid, 1.5 px stroke, round caps, `currentColor` (`design/icons.tsx`): pin, image, download, copy, sliders, more, sun, moon, chevronDown, expand, table, history, terminal, card, info, close |

## 2. Tokens (`design/tokens.css`)

Light and dark are the same design at two brightness levels. Dark follows the MCP Apps host (`<html data-theme>`),
else `prefers-color-scheme`; the card's theme button can override. `theme.test.ts` checks WCAG AA for every pair
used (text 4.5:1; control boundaries and chart marks 3:1).

**Brand palette (ref-2)**

| Name | Value | Token | Use |
|---|---|---|---|
| Primary | `#5B57E6` | `--brand` `--primary` `--chart-main` | logo tile, primary button, current model in charts |
| Primary Light | `#EDEBFF` | `--brand-light` `--accent-weak` | selected pills / chips |
| Baseline | `#9CA3AF` → `#858B98` on screen | `--chart-base` (`--chart-ref` keeps `#9CA3AF` for reference lines) | baseline / comparison series; one step darker so the series keeps 3:1 on white |
| Grid | `#E5E7EB` | `--chart-grid` `--border` | horizontal grid, hairlines |
| Bg (post) | `#F8F7FF` (`#F6F5FF`) | `--chart-post` (`--chart-post-fill` = 5 % indigo, translucent) | post-treatment wash |

| Group | Tokens | Light | Dark | Use |
|---|---|---|---|---|
| Surfaces | `--canvas` `--bg` `--bg-subtle` `--bg-well` `--bg-hover` `--bg-active` | `#F6F6F9` / white / `#F7F7FA` / `#F5F5F8` … | `#0C0C0F` / `#17171C` / `#1B1B21` / `#212129` … | page behind cards, card, sidebar, pre-trend box and settings well |
| Lines | `--card-border` `--border` `--border-strong` `--pill-border` `--control-border` | | | hairlines; inputs ≥ 3:1 |
| Text | `--text` `--text-2` `--text-3` | `#111118` `#4B4F5C` `#666B7A` | `#F2F2F5` `#B8BAC5` `#9799A6` | primary, secondary, tertiary |
| Interactive | `--primary` `--on-primary` `--accent` `--accent-weak` `--focus` | indigo / white / `#4F4BD8` | `#5B57E6` / white / `#ABA8FF` | buttons, focus, selected borders |
| Status | `--err*` `--warn*` `--info*` `--ok*` | | | **software / method state only** |
| Mock | `--mock` `--mock-ink` `--mock-bg` `--mock-text` | `#B54708` badge, `#FFF6EF` strip | `#C2560F`, `#2A1A10` | demo banner only (C3.1: tinted strip + 2 px rule + filled badge; no stripes) |
| Chart | `--chart-main` `--chart-main-band` `--chart-base` `--chart-grid` `--chart-ref` `--chart-post(-fill)` `--chart-text` `--chart-region` `--chart-axis` | | | interactive charts (paper figures ignore the theme) |

**Type scale (ref-2 "字体层级")** — numbers `tabular-nums`, true minus signs. **Faces:** Latin, digits and
punctuation in an embedded Inter subset (`design/fonts.css`, about 106 KB woff2 inlined as `data:`, OFL 1.1,
weights 400–700, tabular figures kept; Latin incl. Extended-A/B and Vietnamese, Greek, Cyrillic, punctuation,
super- and subscripts, currency, arrows and math operators, generated by `frontend/scripts/make-inter-subset.py`),
so every MCP Apps host draws them alike and Stata symbols (α, ≤, ±, ²) never switch face; Chinese in the system faces (`--font-cjk`: PingFang SC / Microsoft
YaHei / Noto Sans SC …, before `system-ui`); no font URLs (host CSPs); a host that blocks `data:` fonts gets the system
stack. Host style variables are not used for type or colour; only the host theme is (`hostContext.theme`, else the
lightness of `--color-background-primary`, else `prefers-color-scheme`).

| Role | Token | Size / weight | Example |
|---|---|---|---|
| Title | `--fs-title` (`--fs-title-sm` narrow) | 28 / 700 (22 narrow) | Event study |
| Metric | `--fs-metric` (`--fs-metric-sm`) | 26 / 700 (19 narrow) | 3,161 |
| Subtitle | `--fs-subtitle` | 15 / 400 | Dynamic treatment effects · TWFE |
| Body, pills, buttons, legend | `--fs-body` | 14 / 400–500 | Covariates: x |
| Labels | `--fs-label` | 13 / 500 | Observations · Clusters |
| Caption, ticks, notes | `--fs-xs` | 12–13 | 95% CI |

Space: 4 px grid (`--sp-1…7` = 4 / 8 / 12 / 16 / 24 / 32 / 40). Radius: controls 8, wells 12–14, cards 16,
pills fully round. Heights: pill 34, button 36, control 30. Shadows only on the menu, segmented thumb and primary.

**Colour rules**

1. Indigo = the current model in a chart, and "you can act here / selected". Grey = the baseline / comparison.
2. Status colours = state of the software or method (error, caution, stale, sample changed), never a verdict.
3. **No colour judges a research result.** Significance, sign, size and the pre-trend outcome use words,
   glyphs (● / ○ / dashed ○) and line / marker shape. The series-colour option (indigo / green / mono) only
   re-colours the current series.
4. Paper figures: black and greys only.

## 3. Components

CSS: `design/base.css`, `design/controls.css`, `design/layout.css`. Components: `design/components.tsx`.
Native elements underneath (keyboard, screen readers, test selectors), styled on top.

| Component | API | Notes |
|---|---|---|
| Brand lockup | `<BrandLockup app>`; `<AppHeader title>` | ref-1 top left |
| Pill | `<Pill k v onClick icon? expanded? changed? testid>` | ref-1 "Covariates: x ⌄"; `changed` = edited, not yet estimated (indigo dot) |
| Choice pills | `<ChoicePills name label value options onChange testid>` | radio group drawn as pills; **use inside chat cards instead of native dropdowns** (an MCP Apps iframe can clip their popup); radio test ids are `${testid}-${value}` |
| Metric | `<Metric label value sub? testid secondary?>` + `<GroupedInt n>` | ref-1 metric row; thousands separators drawn by CSS so the text stays the exact number |
| Button | `<button class="btn secondary|primary">` or `<ToolButton variant>` | ref-1 bottom: Pin baseline / Export figure (secondary), Export .do (primary) |
| Icon button | `<IconButton icon label>` | header: theme, "…" |
| Choice menu | `<ChoiceMenu label icon short value options onChange testid>` | C3.1: compact header button (icon + short value) with a `menuitemradio` popover; the **language switch** (globe · `Auto`/`EN`/`中`), placed just left of the theme button in both layouts; item test ids `${testid}-${value}`; options may carry a `hint` line |
| Swatch | `<Swatch colors>`; `swatch` on `Segmented` / `ChoicePills` options | C3.1: 10 px colour squares before an option's text (series colour). Decorative (`aria-hidden`): the text names the colour; colours come from the live tokens, so they follow light / dark |
| Menu | `<Menu label items>` | "…" popover inside the card; closes on Escape / outside click |
| Toolbar | `<Toolbar>` + `<ToolButton>` + `<ToolSep>` | workbench top bar |
| Segmented / Switch / Chip | `<Segmented>`, `<Switch>`, `.chip` | settings. `Segmented` takes string or number values. **When to use which (C3.1):** 2–3 short, fixed, ordered options → segmented (confidence level 90 / 95 / 99, endpoints, sample); a few named options with a visual → choice pills with swatches (series colour); open-ended or data-driven lists (cluster variable, base period, window values) → native `select` in the workbench, choice pills in the chat card. Do not turn every control into pills |
| Field / group | `<fieldset class="group">` + `<Field label>` | "Re-estimates" vs "Display only" |
| One-line notice | `.notice-row.{error,caution,info,neutral,ok}`; `details.notice-row` | ref-1: icon · label · text on one line, click for the full text; `.banner` for top-of-card states |
| Pre-trend box | `.pretrend` | neutral well, glyph + fixed wording + F / p |
| Under-identified card | `.under-card` | replaces the chart: reason, dropped periods, numbered fixes |
| Disclosure / kv / table | `details.section`, `dl.kv`, `table` | coefficient table, history, session details |
| Mock banner | `.mock-banner` + `.mock-tag` | sticky, always visible, bilingual on purpose. C3.1: light tint (`--mock-bg`), 2 px `--mock` bottom rule, filled orange **MOCK** badge (the unmistakable part), title in `--mock-text`, details in `--text-2`; the chat card's border takes a 45 % orange tint. No diagonal stripes |
| Baseline line | `details.baseline-row` | C3.1: one line = pin glyph · **Baseline** · only the fields that differ from the current spec, in the baseline's values (`specDiff`) or "same specification" · `N = …`. Ellipsis when narrow; the full specification is the summary's tooltip and opens below with **Unpin** |

### Layouts

| | A · chat card (MCP Apps inline) | B · workbench (browser; MCP Apps fullscreen) |
|---|---|---|
| Reading order | brand row → title + method → pills → three metrics → chart → pre-trend → notices → actions | top bar (lockup, variables, status, toolbar) → left: settings + history → right: title, six metrics, large chart, pre-trend, notices, coefficient table + baseline comparison, session details |
| Parameters | pills open **Model settings inside the card** (two groups) | always visible in the left column |
| Actions | Pin baseline · Export figure · **Export .do**; "…" = copy code, coefficient table, history, session details, open workbench | toolbar: Pin · Export figure · Copy code · **Export .do** |
| Narrow (≤ 560 px) | compact metrics, compact chart (no axis titles), chart on the first screen, no inner scroll, no horizontal scroll at 320 px | one column |

Switching: the browser opens B; MCP Apps opens A. "Open workbench" asks the host for `fullscreen`
(`requestDisplayMode`) when the host context lists it, and shows B there; otherwise the item is hidden (the
companion-browser link from the tool result stays the way to the workbench). B's "…" switches back.

**Always visible:** errors, under-identification (takes the chart's place), sample changes, stale results,
identified-by-binning / no never-treated / omitted periods / few clusters (own rows), pre-trend in the fixed
three states. **Folded into one named row:** absorbing treatment assumed and staggered timing (TWFE bias) — the
row names them — plus minor information. **Behind the menu:** coefficient table, history, session details.

## 4. Interface copy (`frontend/src/i18n.ts`)

All visible text lives in one dictionary with English and Chinese (same keys, `i18n.test.ts`).

**Language (C3.1).** A manual choice — **Auto / English / 简体中文** in the globe menu next to the theme button
(chat card and workbench) — wins. Auto follows the MCP Apps host context `locale`, else `navigator.language`:
`zh-*` → Chinese, anything else → English (`resolveLang`). The choice is saved by the backend (`es_prefs`, an
app-only tool; the browser page uses the same route) in `%APPDATA%\stata-apps\prefs.json` because the MCP Apps
sandbox may give the iframe a fresh origin (empty `localStorage`) each time; `localStorage` is only a fallback.
Switching re-renders only: it never re-runs Stata. The paper figure's text language (`figure_lang`) is a
separate saved setting and does not follow the interface. Session details show the language source
(choice · host locale · browser locale). Backend notices carry `en` / `zh`; `pick(obj)` chooses the same language. The pre-trend wording is
fixed in both languages; nothing ever says "passed".

## 5. Chart Kit (`frontend/src/chartkit/`) — interactive style

| Export | What it does |
|---|---|
| `useEChart(build, deps)` | one ECharts instance per element; re-renders on data / theme change |
| `chartColors()`, `paletteColors(p)` | axis / grid / reference / region / post-wash colours and the series colours from tokens |
| `SERIES_STYLES`, `seriesStyle(i)`, `dodge(i)` | 0 = solid 2 px + filled circle (current), 1 = dashed + hollow triangle (baseline), 2 = dotted + diamond |
| `errorBarSeries(name, data, color, { band, cap, width })` | current model: crisp bar + soft narrow band (no caps); comparison: thin capped bar |
| `estimateSeries(name, data, color, i, { markLine, markArea, bg })` | connected estimates; `null` = gap (never bridged, never 0) |
| `hollowPointSeries(...)` | hollow reference points (base period) |
| `refLines(c, { y, x })` | dashed zero line, dashed onset line |
| `regions(c, [{ from, to, label, fill }])` | PRE-TREATMENT / POST-TREATMENT labels above the plot, post-treatment wash |
| `axisBase(c)`, `tooltip(c, fmt)` | axis styling, tooltip card |
| `<ChartLegend items meta>` | keys drawn with the same line + marker, CI level right-aligned |

Rules: quiet horizontal grid only; y ticks from `niceTicks` with fixed decimals (0.0 / 0.5 / 1.0) and
computed from estimates **and** interval ends; ticks name ≤−k / ≥k endpoints, the base period and omitted
periods; compact mode for narrow cards.

## 6. Publication Export — academic style (unchanged look, new option)

Paper figures are separate from panel charts: white background, black / grey, sizes in inches, the default
theme of the paper export only. Default **no title** (the paper's caption carries it); notes stay under the plot.
Stage C3 adds an **"Include title"** export option ("Figure 1. Dynamic treatment effects (event-study
estimates)"), SVG / PNG only.

| Frontend `pubfig/` | Backend `stata_apps/pubfig.py` | |
|---|---|---|
| `FIG_SIZES` | `SIZES` | single 3.5 × 2.5 in (8 / 7 / 6 pt), double 7 × 3.6 in (9 / 8 / 7 pt) |
| `FIG_STYLES`, `figStyle(j)` | `STYLES`, `offset(j, n)` | black solid + ● / grey dashed + ▲ |
| `FIG_FONTS` (en / zh) | Stata graph font | |
| `plotFrame({ title? })`, `axes`, `axisTitles`, `titleText` | `axis_options`, `ydec_lines` | left + bottom axes, outward ticks, no grid |
| `hRef`, `vRef`, `errorBar`, `gappedLine`, `marker`, `legend`, `notes` | `estimate_layers`, `ci_lines`, `legend_option`, `finish_options` | |
| `renderPng(fig, 300)` | `export_command` | PNG with pHYs 300 dpi; PDF via `graph export` |

## 7. Adding a new chart (example: regression coefficient plot)

1. **Data → points.** `{ x, coef, lo, hi, isRef?, missing? }` (t-based CIs like `stats.ts`). Missing = `null`, never 0.
2. **Panel chart.** `useEChart(c => ({ grid, xAxis: {...axisBase(c)}, yAxis (niceTicks), tooltip: tooltip(c, fmt),
   series: models.flatMap((m, i) => [errorBarSeries(m.name, data, color, i ? { cap: 3 } : { cap: 0, band }),
   estimateSeries(m.name, pts, color, i, i ? undefined : { markLine: refLines(c, { y: [0] }) })]) }), deps)`
   + `<ChartLegend meta="95% CI">`. Indigo for the model in focus, `--chart-base` for comparisons.
3. **Paper figure.** `niceTicks` → `plotFrame` → `svgOpen` → `hRef/vRef` → `axes` → `axisTitles` → per model
   `errorBar` + `gappedLine` + `marker` → `legend` → `notes` (+ `titleText` only as an export option).
4. **Stata PDF.** `pubfig.ci_lines`, `ydec_lines`, `estimate_layers`, `axis_options`, `legend_option`,
   `finish_options`, `export_command`.
5. **Panel layout.** Chat card: lockup + `…` + theme, title + method subtitle, `Pill`s opening an in-card
   settings well (`ChoicePills`, chips, `Segmented`, `Switch`), `Metric` row (≤ 3 in chat), the chart,
   neutral result box, `notice-row`s, secondary + primary buttons. Workbench: the same pieces in B's grid.
6. **Copy.** Add keys to both dictionaries in `i18n.ts`.
7. **Tests.** Contrast is automatic for tokens; figure tests like `figure.test.ts`; i18n keys checked.

## 7a. Kit base and Table Kit (`frontend/src/kit/`, `src/stata_apps/kit/`)

One panel, `ui://stata-apps/chart.html` (second Vite entry, `vite build --mode kit`), shows every Kit spec and
dispatches on `spec.kind`: `table.grid` (descriptive statistics), `table.matrix` (correlation matrix, also the input
of Chart Kit's heatmap), `table.models` (one or many regressions); Chart Kit kinds: section 7b. Every number comes from a
read-only Stata recipe (`stata_table` → `kit/ops.py`); the model never passes numbers.

| Layer | Frontend | Backend |
|---|---|---|
| Protocol | `kit/types.ts`: `SpecCommon` (title, subtitle, notes, warnings, provenance with session / epoch / commands / sample rule) + `TableView` | `kit/specs.py` (+ `ResultSet` for regressions, shared later by coefficient plots and path diagrams) |
| Formatting engine | `kit/layout.ts` | `kit/layout.py` — twins, same golden cases (`tests/golden/kit_layout.json`) |
| Components | `KitTable` (pure: spec + view + lang), `TableControls`, `KitApp` (card) | — |
| Heat cells | `chartkit/heat.ts` (`heatColor`, `inkOn`, `legendStops`) | — |
| Files | `ExportDialog` (shared) | `kit/exporters.py` (Word, Excel, LaTeX, Markdown, CSV), `kit/dofile.py` |

**Two modes.** *Interactive* (browse, tk-1 / tk-3 / tk-5): C3 tokens, hairline after each coefficient + bracket pair,
the focus row (first coefficient by default) in `--accent`, numbers centred (regression, correlation) or right-aligned
(descriptive). *Paper* (tk-2): a white sheet with black text in light **and** dark theme (like the paper figures),
on a grey desk under the short tag "论文三线表" / "Paper table (three-line)" (no words like "white paper, black ink" in
the tag),
exactly three rules (top of header 2 px, under the header 1 px, bottom 2 px) plus short rules under grouped column
headers, no vertical rules, optional "Table n." caption, "Notes:" below.

**Formatting rules (both engines).** Rounding on the shortest decimal form of the double, half away from zero;
a value that rounds to zero has no sign; true minus U+2212 on screen, `-` in CSV / LaTeX / Excel; N with thousands
separators; stars when p < threshold (default 0.10 / 0.05 / 0.01, editable); absent coefficient "—"; omitted / base
levels hidden unless asked. Views never call Stata; recipe options (statistics, groups, method, sample, correction,
models) re-run the read-only recipe.

**Heat scale (tokens `--heat-n3 … --heat-p3`, light and dark).** Diverging: warm brown (negative) → neutral grey
(0) → indigo-violet (positive), three steps each side, interpolated; ink is pure black or white per cell (≥ 4.5:1 along
the whole ramp, `kit.test.ts`). Colour shows sign and size only; significance stays in stars / p-values. The heatmap
is a browse view; the paper mode and every export are the table.

**Overlay styles.** Four: solid + circle, dashed grey + triangle, dotted + diamond, dash-dot grey +
square — in Chart Kit (`SERIES_STYLES`), the paper SVG (`FIG_STYLES`) and Stata (`pubfig.STYLES`). New primitives:
horizontal intervals (`errorBarSeries(..., { orientation: "h" })`, `errorBarH`, `pubfig.interval_layers_h`) and a
category axis (`categoryAxis`, `categoryAxisY`, `pubfig.category_ylabel`). Two-series behaviour is unchanged.

**Always visible in the card:** sample warnings (columns on different e(sample) — with "copy re-estimation code" —,
same N but different observations, unknown sample, data changed after estimation), different standard errors,
untested commands, inference computed without r(table), stale data (epoch), no Stata session in this process.

## 7b. Chart Kit A batch and Graph Viewer (`frontend/src/kit/ChartKit.tsx`, `GraphView.tsx`, `src/stata_apps/kit/chart_*.py`)

Same panel as Table Kit (`chart.html`), dispatched on `spec.kind`: `chart.xy`, `chart.point_interval`, `graph.native`
(Graph Viewer); `chart.node_edge` is reserved (type only, B batch). Model tools: `stata_chart`, `stata_graph_view`;
panel-only: `kit_*` (shared with Table Kit), `gv_render`, `gv_list`. Every number comes from a read-only Stata recipe;
the model says *what* to draw and never passes numbers.

**ChartSpec** (`kit/types.ts` ⇄ `kit/charts.py`, `SpecCommon` shared with Table Kit):

| Kind | Content |
|---|---|
| `chart.xy` | `x` (value / category axis), `y`, `layers[]` — `line` (role data / fit / normal), `band` (x, lo, hi), `rect` (histogram bins x0..x1), `bar` (category, y, optional lo / hi, n), `scatter` — plus `ref` lines (zero, turning point), `sampling` (shown / total / seed) and `fit` (method, N, level, params, turning point, ResultSet id) |
| `chart.point_interval` | `categories[]`, up to four `series[]` of `{cat, b, lo, hi, n / se / p}`, `orientation` (a view option), `source` data / estimates, `models[]` |
| `chart.node_edge` | B batch (section 7c): `nodes[]` (observed / latent), `edges[]` (path / covariance / link, estimate + interval from a ResultSet), `effects[]`, deterministic positions |
| `graph.native` | a graph drawn by Stata: `name`, `graphs[]`, `current` (no numbers) |

`ChartView` (orientation, show_ci, show_data, paper size) never changes a number and never calls Stata; recipe
options (variables, statistic, bins, kernel, fit method, knots, models…) re-run the recipe (`kit_data`).

**Re-runs update in place**: while Stata works the old chart stays, only a corner label ("Stata is
computing…", `ck-updating`) shows it, and the controls stay usable (the newest choice wins). One ECharts instance per
canvas for the card's life; a new option replaces series / axes / grid with `replaceMerge` (never dispose + init).
Rows that appear for one option (spline knots) keep their place when hidden, so the chart never jumps. **A re-run that
fails** keeps the previous chart — same instances, nothing cleared — and shows the reason in an error bar over
the top of the plot (`ck-rerun-error`, "Not updated (the previous chart is kept): …", dismissable); the control falls
back to the chart shown. Only a lost Stata session is a card-level row.

**Interactive / Paper figure**: a segmented switch above
the controls; *Paper figure* shows `chartFigure(spec, view, lang, size)` — the very SVG the SVG / PNG export writes —
as an image on a white sheet (also in dark mode), with Single / Double column; the export dialog uses the same width.
A note under it says the PDF (Stata) is drawn by Stata from the same numbers and looks close (fonts, line widths).
The two modes cannot be confused: the paper sheet sits on a grey desk (`.ck-paper-desk`, also in dark
mode) at the figure's **actual size** (`width: <w>in`, 1 SVG unit = 1 pt, so text is at the printed size; narrower
cards scale it down), with a tag "Paper figure · single column · actual size 3.5 × 2.5 in" (size only, no
"black and white"); paper mode **folds the editing controls away** (only the mode switch, the width and Export stay;
no ECharts), and a switch scrolls the figure into view when it is not.

**Mediation variables**: one summary line `size → dig, inno → perf · 0 controls · Edit variables`; opened,
independent variable / outcome are `ChoicePills` and mediators (1–3) / controls (0–6) are `MultiPills` (design: the
same pill, font, radius and selected state with a checkbox underneath). No checkbox chips or monospace in chart
controls. Every chart kind's plot starts on the first screen (760 × 1000) in interactive mode (e2e `chartkit_paper.spec.ts`).

**Variable pickers** (`kit/pickers.ts`, Chart Kit and Table Kit): buttons in data order; choosing one moves only the
highlight. Value pickers list measured variables (`kit_vars` role `continuous`; ID / time variables from `xtset` and
group codes are left out), x pickers also time variables, group pickers group codes — only codes that
are non-missing on at least half of the rows (codes on few rows, e.g. a demo axis, an edge-list weight or an event flag
on one row per firm, get role `other` and appear in no picker) and with no more groups than the kind can draw
(`MAX_GROUPS_FOR`: 4 overlaid series, facets 9, pie 12, box / bar 20; `kit_vars` reports `levels`). One variable never takes two
roles: the other picker's variable is disabled, choosing the group variable as the value sets the group to "none",
and `chart_guard` refuses it in plain English and Chinese (`message_zh`) before Stata runs.

**Tool selection**: `kit/chart_guide.py` is the one list of kinds with the words people use (English and
Chinese). It leads the `stata_chart` description, fills the server instructions, ends every chart result ("stata_chart
on this server draws: …") and the Graph Viewer's hint when a graph was drawn by hand (`graph describe` r(command)).
Add a new kind there too, or `tests/test_tool_selection.py` fails.

**Components** (pure functions, OpenUI-ready props = spec + serialisable view):

| Piece | Where | Notes |
|---|---|---|
| `xyOption`, `pointIntervalOption` | `chartkit/chartspec.ts` | spec → ECharts option; `smooth: false` on every line, no sampling / `large` mode, Stata's points only |
| `bandSeries`, `rectSeries`, `barSeries` | `chartkit/chartspec.ts` | band = one polygon (upper edge, lower edge back); bins as rects; dodged category bars with an optional whisker |
| `KitChart`, `ChartControls` | `kit/ChartKit.tsx` | the card body; the sampling label sits on the plot (top right; above the plot at ≤ 420 px) and is never folded away; fit line "method · N · band · turning point" under the plot; method + Stata commands folded |
| `chartFigure` | `pubfig/chart.ts` | black-and-white paper SVG / PNG (4 grayscale styles `FIG_STYLES`, bar fills `BAR_FILLS`, band `BAND_FILL`); twin of `chart_export.figure_code` (Stata PDF) |
| `GraphView` | `kit/GraphView.tsx` | Stata's SVG through `<img src="data:…">` (never inline), PNG fallback, fit / 100 % / 200 % / wheel zoom, drag, full screen, graph switcher |

**Colour.** Series: `--chart-main` (indigo), `--chart-base`, `--chart-s2`, `--chart-s3` (neutral greys) — they only tell
series apart; a positive and a negative estimate look the same. **Categories** (pie slices, any chart that needs more than
four category colours): `--cat-1 … --cat-12` (`chartkit/categorical.ts`), indigo first, then alternating light /
dark muted hues (amber, teal, pink, brown, sky, charcoal, sand, plum, grey, ochre, lavender) so that neighbours — and the
last and first slice of every pie of 5–12 slices — stay ≥ 0.12 apart in OKLab for normal vision and simulated deutan,
protan and tritan vision (`categorical.test.ts`); no red / green pair, no hue carries a meaning, every slice is labelled.
Paper figures stay grey (fills + labels outside). Bands are a light tint of the series; fits are drawn
over grey raw data. Paper figures are always black / white / grey.

**Always visible:** scatter sampling ("Showing n of N points (random sample)") on the plot *and* as a warning row; sample
warnings of a coefficient plot; turning point outside the data; stale data (epoch; not for Stata graphs, which do not
depend on the data epoch); Mock engine. Technical detail (method, commands) is folded.

**Adding a new chart type**

1. `kit/chart_guard.py`: kind + allowed keys (`CHART_KEYS`), every value an enum, a checked name, the restricted `if` or a
   range-checked number.
2. `kit/chart_ops.py`: a fixed Stata template inside `Frame(...)` (temporary frame, `set type double`, restored) and
   `Guarded(...)` (`_return hold`, `_estimates hold` for fits); record the exact lines in `commands`.
3. `kit/charts.py`: build the spec (layers / series, bilingual notes and warnings, provenance; fits → ResultSet).
4. `chartkit/chartspec.ts`: map the spec to marks (no statistics in the frontend); `ChartKit.tsx`: controls.
5. Paper figure in both `pubfig/chart.ts` and `chart_export.figure_code`; do-file asserts in `chart_export._group_asserts`.
6. Tests: an independent route in `tests/ck_reference.py` (+ `scripts/record_chart.py` for the Mock and golden specs),
   `chartspec.test.ts`, the e2e case and screenshots (`CK_SHOTS=1 npm run e2e:chart`), copy in both dictionaries.

## 7c. Chart Kit B batch and node-and-edge diagrams (`chartkit/chartB.ts`, `pubfig/chartB.ts`, `kit/chart_*_b.py`)

Same tool (`stata_chart`), same panel, same rules as 7b: every number from a read-only Stata recipe (temporary frame,
`_return hold`, `_estimates hold, copy` whenever a model is read or fitted, `set type double`), the model only says
what to draw, views never call Stata. `Guarded(estimates=True)` also puts back the variable order and the
data-changed flag (`estimates restore` moves the hidden `_est_*` variables).

| Kind (`stata_chart`) | Spec | Stata | Marks |
|---|---|---|---|
| `box` | `chart.box` (`groups[]`: n, q1, median, q3, mean, lav, uav, outside[]) | `summarize, detail` + adjacent values within 1.5 IQR = `graph box` (checked against its serset) | white-tinted box in `--chart-main`, median 2.5 px, whiskers + caps in `--chart-text`, hollow grey outside dots; vertical / horizontal is a view |
| `band` | `chart.xy`, `band` layers role `data` (+ centre `line`) | the data columns, sorted by x | one tinted polygon per run; a missing lo / hi breaks the band; views: **Steps** (hold until the next x), **Edges only**; the 2nd–4th bands are always dashed edges (fills never stack) |
| `area` | `chart.xy`, `band` role `area` (lo = top of the layer below) | `collapse` + `fillin` + running sums (`percent`: shares) | fills mixed from the series colours, edge on top |
| `spike` / `step` | `chart.xy`, `spike` layer / `line` with `step: "end"` | raw or `collapse` per x | 2 px spikes from the base; stairsteps |
| `step` + `source: "km"` | `chart.xy`, per group a `band` role `ci` (step) + a step `line` | `sts generate s / lb(s) / ub(s)` in the frame (re-`stset` on `_t _t0 _d`), origin S(0) = 1 | the CI band is the **Show intervals** view; 2nd group dashed edges |
| `heatmap` | `chart.heatmap` (rows, cols, cells, ns, scale, fmt) | `correlate` r(C), or `collapse` + `fillin` (count, row / column / cell %, mean) | **Table Kit's heat cells** (`chartkit/heat.ts`, `--heat-n3 … --heat-p3`): warm brown < 0, grey 0, indigo-violet > 0; ink black / white ≥ 4.5:1; numbers printed when a cell is ≥ 30 × 16 px; ramp legend under the plot |
| `pie` | `chart.pie` (slices: v, n, pct) | `collapse` + `egen total` | the categorical palette `--cat-1 …`; label + percent outside every slice |
| `facet` | `chart.facet` (`panels[]` of `chart.xy`, `layout` wrap / matrix) | the A-batch recipe per `by` value (histograms share the pooled bins); scatter matrix = lower triangle, listwise | compact mini charts (190 px), shared axes (matrix: per column / row variable), 3 → 2 → 1 columns at 520 / 420 px |
| `mediation`, `path`, `network` | `chart.node_edge` | `sem` (fixed template; the panel may re-fit it with other x / mediators / y / controls / level) + `estat teffects` + `nlcom`; stored `sem` / `gsem` replayed; ties and degrees by `collapse` | boxes (observed), ovals (latent), arrows (paths), curved two-headed arrows (covariances), the estimate `[CI]` on a background-coloured label; networks: indigo dots sized by degree, grey ties by weight |

**Node-and-edge geometry.** Positions are computed in the backend (`kit/graph_layout.py`: mediation template, layered
SEM columns with items next to their latent variable, Fruchterman–Reingold from a fixed circle), never random, so the
panel, the paper SVG and the Stata PDF place nodes identically. Box sizes come from the label and the paper font
(`node_geom_size` ⇄ `nodeWH`), edges are cut where they leave a box / oval (`edge_ends` ⇄ `edgeEnds`); the twins are
checked number by number (`tests/golden/node_geometry.json`). Measurement items show their variable names.
a path that skips a column gets a slot of its own in every column it crosses (so it never runs through a
node; a one-node column sits level with it — gsem1 becomes the mediation triangle), columns are ordered by their
parents. **Edge labels** sit beside their line (offset by half the label across the line, outer side first), placed in
order at 50 / 38 / 62 / 28 / 72 / 20 / 80 % along the edge and one or two label heights farther out, at the first spot
that touches no node, placed label or edge and stays on the page (`placeLabels` ⇄ `_place_labels`). Loadings
(latent → item) show the estimate only (intervals in the edge table); a phone-width card that cannot fit every
"estimate [interval]" shows estimates only. `diagramOverlaps` (and its Python twin in `tests/test_diagram_layout_mock.py`) checks
node / node, label / label, label / node, labels off the page and edges through a node.

**Paper figures (both twins).** Bands gs13 / dashed edges, area fills gs8 / black / white / gs13, heat cells in seven
greys by |value| (gs15 … gs3) with the value printed (white ink from gs7), pie fills black / gs8 / white / gs13 … with
labels outside, node labels on white boxes (`text(..., box)` in Stata), facets as panels (`graph combine`).

**Always visible:** the effects of a mediation / SEM diagram (direct, indirect, total, per mediator; source named),
sampling of facet panels, a facet panel's "too few observations; not fitted", `gsem` "paths only", lo > hi rows, negative
stacked values. Limits: box ≤ 20 groups, bands / areas / KM curves ≤ 4, heatmap ≤ 30 × 30 (correlation ≤ 12 variables),
pie ≤ 12 slices, facets ≤ 9 panels (matrix ≤ 5 variables), mediators ≤ 3 and controls ≤ 6, SEM ≤ 40 variables / 80
paths, networks ≤ 150 nodes / 600 ties.

## 8. Principles and anti-patterns

- Reuse before adding; native controls underneath; keyboard and screen readers keep working.
- 320 px minimum width, no horizontal scroll; no scrolling inside the chat card.
- Light and dark are the same design. Interactive and paper styles are different on purpose.
- Size budget: the single-file panel grows by a few KB per shared component; no UI libraries.
- Never: a form on top with the chart below it, every parameter visible at once in chat, native dropdowns
  inside a chat card, a box per field, big yellow / red fills, colour announcing a result, "parallel trends
  passed", hyphen-minus for negatives, a screenshot of the screen chart used as a paper figure.

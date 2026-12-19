# Chart gallery

Panels rendered by stata-apps in the companion browser workbench, every number computed by a local Stata 18
(no Mock engine). English UI, light theme, 1000 px wide at 2x, panel area only. Regenerate with
`node scripts/demo/gallery.mjs`.

| File | What it shows | Data | Stata |
|---|---|---|---|
| [fit-quadratic.png](fit-quadratic.png) | Quadratic fit with a pointwise 95% CI and turning point (Chart Kit line chart) | Synthetic firm panel (`tests/data/tk_firms.csv` + setup do-files) | `regress` with `c.size#c.size`, `predict`, `nlcom` for the turning point |
| [coefplot.png](coefplot.png) | Coefficient plot of three stored models with a common-sample notice | Synthetic firm panel | `regress`, `reghdfe`, `estimates` |
| [kaplan-meier.png](kaplan-meier.png) | Kaplan–Meier survival curves with pointwise 95% confidence intervals (log–log), placebo vs active drug | `sysuse cancer` | `stset`, `sts generate` |
| [heatmap-corr.png](heatmap-corr.png) | Correlation heatmap (Pearson, listwise) | `sysuse auto` | `correlate` |
| [scatter-matrix.png](scatter-matrix.png) | Scatter matrix of price, mileage and weight | `sysuse auto` | fixed `matrix` template |
| [box.png](box.png) | Horizontal box plot of hourly wage by occupation | `sysuse nlsw88` | `summarize, detail` |
| [mediation.png](mediation.png) | Mediation diagram with two parallel mediators and effect decomposition | Synthetic firm panel | fixed `sem` template, `estat teffects`, `nlcom` |
| [sem-path.png](sem-path.png) | SEM path diagram with two latent constructs | Synthetic firm panel | stored `sem` model, `estat teffects` |
| [network.png](network.png) | Directed, weighted network of 30 nodes | Synthetic edge list in the firm panel | `collapse` |
| [event-study.png](event-study.png) | Event Study Lab after adding a control, against a pinned baseline, with the sample-change notice | Synthetic staggered-adoption panel generated in Stata | `reghdfe`, joint pre-trend test |
| [regression-table.png](regression-table.png) | Table Kit: three regression models as a paper (three-line) table | `sysuse auto` | `regress`, `estimates store` |
| [graph-viewer.png](graph-viewer.png) | Graph Viewer showing a native Stata graph as drawn by Stata | `sysuse auto` | `twoway scatter` + `qfit`, `graph export` |

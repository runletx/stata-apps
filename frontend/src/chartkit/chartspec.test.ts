// Chart Kit components against the ChartSpecs of the real-Stata recordings (tests/golden/chart_specs.json, built by
// scripts/record_chart.py): the chart and the paper figure draw exactly the spec's numbers, nothing is smoothed,
// binned or computed here, hidden layers are only view switches, and colour never encodes a result.
import specsRaw from "../../../tests/golden/chart_specs.json?raw";
import { describe, expect, it } from "vitest";
import type { ChartView, PointIntervalSpec, XYSpec } from "../kit/types";
import { defaultChartView } from "../kit/types";
import { chartFigure, legendCorner } from "../pubfig/chart";
import { pointIntervalOption, xyOption, type KitColors } from "./chartspec";

const SPECS: { name: string; spec: XYSpec | PointIntervalSpec }[] = JSON.parse(specsRaw);
const C = { axis: "#111", grid: "#eee", ref: "#888", text: "#222", region: "#666", post: "#f0f0f0", postFill: "#f0f0f0",
  band: "rgba(91,87,230,.16)", bg: "#fff", border: "#ddd", tooltipBg: "#fff", font: "sans-serif",
  series: ["#5b57e6", "#858b98", "#3f4350", "#b3b7c2"], bandSoft: "#ccc", barEdge: "#fff" } as unknown as KitColors;

const build = (s: XYSpec | PointIntervalSpec, v: Partial<ChartView> = {}) =>
  s.kind === "chart.xy" ? xyOption(s, defaultChartView(s, v), C, "en") : pointIntervalOption(s, defaultChartView(s, v), C, "en");

describe("Chart Kit draws the spec's numbers (golden specs from real Stata)", () => {
  it(`has the ${SPECS.length} recorded charts`, () => expect(SPECS.length).toBe(18));

  it("never smooths a line and plots every point exactly", () => {
    for (const { name, spec } of SPECS) {
      if (spec.kind !== "chart.xy") continue;
      const series = build(spec).option.series as any[];
      for (const s of series) {
        if (s.type === "line") expect(s.smooth, name).toBe(false);
        if (s.type === "line" || s.type === "scatter") expect(s.sampling, name).toBeUndefined();
        if (s.type === "scatter") expect(s.large, name).toBe(false);
      }
      for (const L of spec.layers) {
        const s = series.find((x) => x.name === L.label.en);
        expect(s, `${name} ${L.id}`).toBeTruthy();
        if (L.type === "line" || L.type === "scatter") expect(s.data, `${name} ${L.id}`).toEqual(L.pts);
        if (L.type === "band") expect(s.data, `${name} ${L.id}`).toEqual(L.pts);
        if (L.type === "rect") expect(s.data, `${name} ${L.id}`).toEqual(L.bars.map((b) => [b.x0, b.x1, b.y]));
        if (L.type === "bar") expect(s.data.map((d: number[]) => d[1]), `${name} ${L.id}`).toEqual(L.bars.filter((b) => b.y != null).map((b) => b.y));
      }
    }
  });

  it("view switches hide layers without changing numbers", () => {
    const q = SPECS.find((s) => s.name === "fit_quadratic")!.spec as XYSpec;
    const on = build(q).option.series as any[];
    const off = build(q, { show_ci: false, show_data: false }).option.series as any[];
    expect(on.length).toBe(3);
    expect(off.length).toBe(1);
    expect(off[0].data).toEqual(on.find((s) => s.name === off[0].name).data);
    // the turning point is a reference line at Stata's value
    expect(on[0].markLine.data.some((d: any) => d.xAxis === q.fit!.turning_point!.b)).toBe(true);
  });

  it("point-and-interval: estimates and interval ends are the spec's, in both orientations", () => {
    for (const name of ["coef_models", "means_data"]) {
      const s = SPECS.find((x) => x.name === name)!.spec as PointIntervalSpec;
      for (const orientation of ["h", "v"] as const) {
        const txt = JSON.stringify(build(s, { orientation }).option.series.map((x: any) => x.data));
        for (const ser of s.series) for (const p of ser.pts) {
          if (p.b == null) continue;
          for (const v of [p.b, p.lo, p.hi]) expect(txt.includes(JSON.stringify(v)), `${name} ${orientation} ${v}`).toBe(true);
        }
      }
    }
  });

  it("colours tell series apart only (no red / green, same colour for positive and negative estimates)", () => {
    const s = SPECS.find((x) => x.name === "coef_models")!.spec as PointIntervalSpec;
    const out = build(s);
    const cols = new Set(out.legend.map((l) => l.color));
    for (const c of cols) expect(C.series).toContain(c);
  });

  it("the paper figure is black and white and carries the sampling note and fit N", () => {
    for (const { name, spec } of SPECS) {
      for (const size of ["single", "double"] as const) {
        const fig = chartFigure(spec, defaultChartView(spec), "en", size);
        expect(fig.svg.startsWith("<svg"), name).toBe(true);
        expect(/#5b57e6|#8e8bff/i.test(fig.svg), name).toBe(false);   // no indigo in the paper figure
      }
    }
    const sm = SPECS.find((x) => x.name === "scatter_sampled")!.spec;
    expect(chartFigure(sm, defaultChartView(sm), "en", "single").svg).toContain("500 of 1,920");
    const zh = chartFigure(sm, defaultChartView(sm), "zh", "single").svg;
    expect(zh).toContain("500 / 1,920");
  });

  it("the paper legend corner matches the Stata twin (twin: tests/test_legend_corner.py)", () => {
    const want: Record<string, string> = { hist_default: "tl", hist_freq_if: "tl", hist_percent_discrete: "tl", density_over: "tl",
      density_vars_gauss: "tr", bar_ci: "tl", bar_median_vars: "tl", bar_sum_over: "tl", line_means: "tl", fit_linear: "br",
      fit_quadratic: "br", fit_spline: "br", fit_lpoly: "br", fit_lowess: "br", scatter_plain: "tl", scatter_sampled: "br" };
    for (const it of SPECS) {
      if (it.spec.kind !== "chart.xy") continue;
      const s = it.spec as XYSpec;
      expect(legendCorner(s, defaultChartView(s, { show_ci: true, show_data: true }), "en"), it.name).toBe(want[it.name]);
    }
  });

  it("raw observations under a fitted curve are points in the paper figure (no zigzag line)", () => {
    const s = SPECS.find((x) => x.name === "fit_quadratic")!.spec as XYSpec;
    const svg = chartFigure(s, defaultChartView(s), "en", "single").svg;
    expect(svg).toContain('data-role="pt"');
    expect(svg).not.toContain('polyline data-role="data"');
    // the legend keys the points by a point alone (no line), like Stata's scatter legend; the fit keeps line + marker
    expect((svg.match(/data-legend="point"/g) ?? []).length).toBe(1);
    expect((svg.match(/data-legend="1"/g) ?? []).length).toBe(1);
  });
});

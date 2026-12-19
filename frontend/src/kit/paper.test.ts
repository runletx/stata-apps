// every chart kind can show its paper figure in the card. The preview is chartFigure(spec, view, lang,
// size) -- the very function the SVG / PNG export calls with the same view and width (KitApp useKitExport) -- so here:
// every recorded chart of the A and B batches gives a black-and-white figure in both widths and both languages,
// and the figure follows the view switches (intervals) like the export does.
import specsA from "../../../tests/golden/chart_specs.json?raw";
import specsB from "../../../tests/golden/chart_specs_b.json?raw";
import { describe, expect, it } from "vitest";
import { chartFigure } from "../pubfig/chart";
import { defaultChartView, type ChartSpec } from "./types";

const ALL: { name: string; spec: ChartSpec }[] = [...JSON.parse(specsA), ...JSON.parse(specsB)];

describe("paper preview: every chart kind has its paper figure", () => {
  it("covers every chart kind and recipe", () => {
    expect(new Set(ALL.map((s) => s.spec.kind))).toEqual(new Set(["chart.xy", "chart.point_interval", "chart.box", "chart.heatmap", "chart.pie", "chart.facet", "chart.node_edge"]));
    expect(new Set(ALL.map((s) => s.spec.recipe)).size).toBeGreaterThanOrEqual(17);
  });
  for (const { name, spec } of ALL) {
    it(`${name}: single / double, en / zh, grayscale only`, () => {
      for (const size of ["single", "double"] as const) for (const lang of ["en", "zh"] as const) {
        const f = chartFigure(spec, defaultChartView(spec, { size }), lang, size);
        expect(f.svg.startsWith("<svg")).toBe(true);
        expect(f.widthIn).toBeGreaterThan(0);
        const colours = [...f.svg.matchAll(/#([0-9a-f]{6})\b/gi)].map((m) => m[1].toLowerCase());
        for (const c of colours) expect(c.slice(0, 2) === c.slice(2, 4) && c.slice(2, 4) === c.slice(4, 6), `${name}: #${c}`).toBe(true);
      }
    });
  }
  it("the figure follows the view like the export (intervals off -> no interval text on the diagram)", () => {
    const s = ALL.find((x) => x.name === "mediation2")!.spec;
    const on = chartFigure(s, defaultChartView(s, { show_ci: true }), "en", "single").svg;
    const off = chartFigure(s, defaultChartView(s, { show_ci: false }), "en", "single").svg;
    expect(on).toContain("[");
    expect(off).not.toMatch(/data-role="edge-label"[^>]*>[^<]*\[/);
  });
});

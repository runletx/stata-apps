// Chart Kit B batch and node-and-edge diagrams against the ChartSpecs of the real-Stata recordings
// (tests/golden/chart_specs_b.json, scripts/record_chart.py): every mark is the spec's number (no smoothing,
// binning or estimation here), a missing band edge breaks the band, steps hold until the next x, the heat scale
// shows size and sign with readable ink, the paper figures are black and white, and the paper SVG computes the
// same node-and-edge geometry as the Stata twin (tests/golden/node_geometry.json).
import specsRaw from "../../../tests/golden/chart_specs_b.json?raw";
import geomRaw from "../../../tests/golden/node_geometry.json?raw";
import { describe, expect, it } from "vitest";
import type { BoxSpec, ChartSpec, FacetSpec, HeatmapSpec, NodeEdgeSpec, PieSpec, XYSpec } from "../kit/types";
import { defaultChartView } from "../kit/types";
import { facetRanges } from "../kit/ChartKit";
import { chartFigure, legendCorner } from "../pubfig/chart";
import { nodeGeom, nodePos, paperLabelOpts } from "../pubfig/chartB";
import { bandRuns, boxOption, edgeGeom, edgeLabel, heatmapOption, heatText, nodeEdgeOption, nodeEdgeRows, pieOption } from "./chartB";
import { xyOption, type KitColors } from "./chartspec";
import { contrast, heatColor, HEAT_STOPS, inkOn } from "./heat";

const SPECS: { name: string; spec: ChartSpec }[] = JSON.parse(specsRaw);
const GEOM: Record<string, any> = JSON.parse(geomRaw);
const get = <T extends ChartSpec>(n: string) => SPECS.find((s) => s.name === n)!.spec as T;
const C = { axis: "#111", grid: "#eee", ref: "#888", text: "#222", region: "#666", post: "#f0f0f0", band: "rgba(91,87,230,.16)", bg: "#ffffff",
  border: "#ddd", tooltipBg: "#fff", font: "sans-serif", series: ["#5b57e6", "#858b98", "#3f4350", "#b3b7c2"], bandSoft: "#ccc", barEdge: "#fff" } as unknown as KitColors;
const V = (s: ChartSpec, v = {}) => defaultChartView(s, v);

describe("Chart Kit B batch draws the spec's numbers (golden specs from real Stata)", () => {
  it("has the 21 recorded B-batch charts", () => expect(SPECS.length).toBe(21));

  it("box plots: every box is Stata's five numbers, every outside value is drawn", () => {
    for (const n of ["box_over", "box_vars"]) {
      const s = get<BoxSpec>(n);
      const opt = boxOption(s, V(s), C, "en").option;
      expect(opt.series[0].data).toEqual(s.groups.map((g, i) => [i, g.lav, g.q1, g.median, g.q3, g.uav]));
      const outs = s.groups.reduce((a, g) => a + g.outside.length, 0);
      if (outs) expect(opt.series[1].data.length).toBe(outs);
      for (const g of s.groups) expect(g.lav <= g.q1 && g.q1 <= g.median && g.median <= g.q3 && g.q3 <= g.uav).toBe(true);
      const h = boxOption(s, V(s, { orientation: "h" }), C, "en").option;
      expect(h.series[0].data).toEqual(opt.series[0].data);   // orientation is a view switch only
    }
  });

  it("bands: the data are the spec's points; a missing lo / hi breaks the band; steps hold until the next x", () => {
    const s = get<XYSpec>("band_over");
    const series = xyOption(s, V(s), C, "en").option.series as any[];
    for (const L of s.layers) {
      const se = series.find((x) => x.name === L.label.en);
      if (L.type === "band") expect(se.data).toEqual(L.pts);
      if (L.type === "line") { expect(se.data).toEqual(L.pts); expect(se.smooth).toBe(false); }
    }
    const b1 = s.layers.find((l) => l.id === "band1") as Extract<XYSpec["layers"][number], { type: "band" }>;
    expect(bandRuns(b1.pts, false).length).toBe(2);
    const step = bandRuns(b1.pts, true);
    expect(step.flat().length).toBe(2 * b1.pts.filter((p) => p[1] != null).length - step.length);
    expect(step[0][1]).toEqual([b1.pts[1][0], b1.pts[0][1], b1.pts[0][2]]);
  });

  it("Kaplan-Meier: step lines through Stata's S(t), the CI band only a view switch; spikes and steps from data", () => {
    const s = get<XYSpec>("km_soe");
    const on = xyOption(s, V(s), C, "en").option.series as any[];
    const off = xyOption(s, V(s, { show_ci: false }), C, "en").option.series as any[];
    const lines = on.filter((x) => x.type === "line");
    expect(lines.length).toBe(2);
    for (const l of lines) { expect(l.step).toBe("end"); expect(l.smooth).toBe(false); }
    expect(lines[0].data).toEqual((s.layers.find((l) => l.id === "s0") as any).pts);
    expect(off.length).toBe(on.length - 2);
    const sp = get<XYSpec>("spike_mean");
    expect((xyOption(sp, V(sp), C, "en").option.series as any[])[0].data).toEqual((sp.layers[0] as any).pts);
    const st = get<XYSpec>("step_median");
    expect((xyOption(st, V(st), C, "en").option.series as any[])[0].step).toBe("end");
  });

  it("stacked areas: each layer starts where the one below ends (Stata's running sums), shares end at 100", () => {
    const s = get<XYSpec>("area_pct");
    const L = s.layers as any[];
    for (let i = 1; i < L.length; i++) L[i].pts.forEach((p: number[], j: number) => expect(p[1]).toBeCloseTo(L[i - 1].pts[j][2], 9));
    L[L.length - 1].pts.forEach((p: number[]) => expect(p[2]).toBeCloseTo(100, 9));
  });

  it("heatmaps: Table Kit's scale (sign and size), the printed number is Stata's, the ink is readable", () => {
    const s = get<HeatmapSpec>("heat_corr");
    const opt = heatmapOption(s, V(s), C, "en", "light").option;
    expect(opt.series[0].data.length).toBe(s.rows.length * s.cols.length);
    const neg = heatColor(-0.5, HEAT_STOPS.light, s.scale)!, pos = heatColor(0.5, HEAT_STOPS.light, s.scale)!;
    expect(neg).not.toBe(pos);
    for (const row of s.cells) for (const v of row) {
      const bg = heatColor(v, HEAT_STOPS.light, s.scale)!;
      expect(contrast(bg, inkOn(bg))).toBeGreaterThanOrEqual(4.5);
    }
    expect(heatText(-0.0004, "r2")).toBe("0.00");
    const m = get<HeatmapSpec>("heat_mean");
    expect(m.scale.type).toBe("diverging");
    expect(heatText(m.cells[0][0], m.fmt)).toBe(Number(m.cells[0][0]!.toFixed(3)).toFixed(3).replace("-", "−"));
  });

  it("pie charts: Stata's shares, every slice labelled, colours only tell slices apart", () => {
    const s = get<PieSpec>("pie_count");
    expect(s.slices.reduce((a, x) => a + x.pct, 0)).toBeCloseTo(100, 9);
    const b = pieOption(s, V(s), C, "en");
    expect(b.option.series[0].data.length).toBe(s.slices.length);
    expect(new Set(b.legend.map((l) => l.color)).size).toBe(s.slices.length);
  });

  it("node-and-edge: edge labels are Stata's estimates and intervals; a constrained loading says so", () => {
    const m = get<NodeEdgeSpec>("mediation2");
    for (const e of m.edges) expect(edgeLabel(e, true)).toContain(`[`);
    expect(nodeEdgeRows(m, "en").length).toBe(m.edges.length);
    expect(m.effects.map((e) => e.key)).toEqual(["indirect", "direct", "total", "indirect_dig", "indirect_inno"]);
    const p = get<NodeEdgeSpec>("path_sem1");
    expect(p.edges.filter((e) => e.constrained).map((e) => edgeLabel(e, true))).toEqual(["1 (fixed)", "1 (fixed)"]);
    expect(p.nodes.filter((n) => n.shape === "latent").map((n) => n.id).sort()).toEqual(["Culture", "Perf"]);
    const net = get<NodeEdgeSpec>("network_dir");
    expect(nodeEdgeOption(net, V(net), C, "en").option.series[0].type).toBe("custom");
    expect(net.nodes.every((n) => n.pos.x >= 0 && n.pos.x <= 1 && n.pos.y >= 0 && n.pos.y <= 1)).toBe(true);
  });

  it("the paper SVG computes the same node sizes, positions and edge geometry as the Stata twin", () => {
    let n = 0;
    for (const [key, want] of Object.entries(GEOM)) {
      const [name, size] = key.split("|") as [string, "single" | "double"];
      const s = get<NodeEdgeSpec>(name);
      const g = nodeGeom(s, "en", size);
      const P = nodePos(s, g);
      for (const [id, v] of Object.entries(want.geom as Record<string, number[]>)) {
        expect(g[id][0]).toBeCloseTo(v[0], 12); expect(g[id][1]).toBeCloseTo(v[1], 12); expect(g[id][2]).toBe(v[2]); n += 2;
      }
      for (const [id, v] of Object.entries(want.pos as Record<string, { x: number; y: number }>)) { expect(P[id].x).toBeCloseTo(v.x, 12); expect(P[id].y).toBeCloseTo(v.y, 12); n += 2; }
      const eg = edgeGeom(s, P, g, 1, s.recipe === "network" ? undefined : paperLabelOpts(s, V(s, { show_ci: true }), size));
      (want.edges as any[]).forEach((w, i) => {
        for (const k of ["x1", "y1", "x2", "y2", "cx", "cy", "lx", "ly"]) { expect((eg[i] as any)[k]).toBeCloseTo(w[k], 12); n++; }
        expect(edgeLabel(eg[i].e, true)).toBe(w.label);
        expect(eg[i].la ?? 0, `${key} ${w.id} label alignment`).toBe(w.la);   // text aligned towards a steep line
      });
    }
    expect(n).toBeGreaterThan(500);
  });

  it("facets: shared axes come from the panels' own numbers; the matrix shares per column / row", () => {
    const f = get<FacetSpec>("facet_hist");
    const r = facetRanges(f);
    expect(new Set(r.map((x) => JSON.stringify(x))).size).toBe(1);
    const m = get<FacetSpec>("matrix3");
    const rm = facetRanges(m);
    m.panels.forEach((p, i) => m.panels.forEach((q, j) => { if (p.col === q.col) expect(rm[i].x).toEqual(rm[j].x); }));
    for (const p of m.panels) expect(p.spec.sampling!.shown).toBe(400);
  });

  it("paper figures of every B kind are black and white (greys only) and carry their marks", () => {
    const roles: Record<string, string> = { box_over: 'data-role="box"', heat_corr: 'data-role="cell"', pie_count: 'data-role="slice"',
      mediation2: 'data-role="edge"', network_dir: 'data-role="node"', band_over: 'data-role="band', area_pct: 'data-role="area"',
      spike_mean: 'data-role="spike"', km_soe: 'data-role="band', facet_hist: 'data-role="panel"', matrix3: 'data-role="panel"' };
    for (const { name, spec } of SPECS) {
      for (const lang of ["en", "zh"] as const) {
        const fig = chartFigure(spec, V(spec), lang, "single");
        expect(fig.svg.startsWith("<svg"), name).toBe(true);
        for (const col of fig.svg.match(/#[0-9a-f]{6}\b/gi) ?? []) {
          const [r, g, b] = [1, 3, 5].map((i) => parseInt(col.slice(i, i + 2), 16));
          expect(r === g && g === b, `${name} ${col}`).toBe(true);
        }
        if (roles[name]) expect(fig.svg, name).toContain(roles[name]);
      }
    }
  });

  it("the paper legend goes to the corner with the fewest data points (twin: tests/test_legend_corner.py)", () => {
    const want: Record<string, string> = { band_over: "tl", area_pct: "below", area_sum: "tl", spike_mean: "tl", step_median: "tl", km_soe: "bl" };
    for (const [name, c] of Object.entries(want)) {
      const s = get<XYSpec>(name);
      expect(legendCorner(s, V(s, { show_ci: true, show_data: true }), "en"), name).toBe(c);
    }
    const km = get<XYSpec>("km_soe");
    expect(chartFigure(km, V(km), "en", "single").svg).toContain('data-corner="bl"');
    const ar = get<XYSpec>("area_pct");
    expect(chartFigure(ar, V(ar), "en", "single").svg).toContain('data-corner="below"');
  });
});

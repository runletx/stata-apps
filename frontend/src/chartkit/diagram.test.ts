// node-and-edge diagrams are laid out cleanly. Automatic check of every
// drawn version -- the panel at chat widths (and with / without intervals) and the paper figure (single / double
// column; the Stata PDF uses the same geometry, node_geometry.json) -- for gsem1, sem1 (latent variables with
// measurement items) and the mediation diagrams (one, two and three mediators): node boxes never overlap each other,
// edge labels never overlap each other or a node, labels stay on the page, and no edge runs through a node that is
// not one of its ends (gsem1's direct path used to cross the Digitalization box).
import specsRaw from "../../../tests/golden/chart_specs_b.json?raw";
import { describe, expect, it } from "vitest";
import type { NodeEdgeSpec } from "../kit/types";
import { defaultChartView } from "../kit/types";
import { nodeGeom, nodePos, paperLabelOpts } from "../pubfig/chartB";
import { diagramOverlaps, edgeGeom, panelDiagram } from "./chartB";

const SPECS: { name: string; spec: any }[] = JSON.parse(specsRaw);
const get = (n: string) => SPECS.find((s) => s.name === n)!.spec as NodeEdgeSpec;

/** Mediation diagrams with the backend's template positions (graph_layout.mediation) for 1 and 3 mediators. */
function mediation(meds: string[]): NodeEdgeSpec {
  const base = get("mediation2");
  const pos: Record<string, [number, number]> = meds.length === 1 ? { size: [0.1, 0.8], perf: [0.9, 0.8], [meds[0]]: [0.5, 0.14] }
    : { size: [0.1, 0.5], perf: [0.9, 0.5], ...Object.fromEntries(meds.map((m, i) => [m, [0.5, [0.1, 0.5, 0.9][i]]])) };
  const est = (b: number) => ({ b, se: 0.01, ll: b - 0.02, ul: b + 0.02, p: 0.001 });
  const lab = (v: string) => ({ en: { size: "Firm size", perf: "Performance", dig: "Digitalization", inno: "Innovation", lev: "Leverage" }[v] ?? v, zh: v });
  const nodes = ["size", ...meds, "perf"].map((v) => ({ id: v, label: lab(v), var: v, shape: "observed" as const, pos: { x: pos[v][0], y: pos[v][1] }, role: v === "size" ? "x" : v === "perf" ? "y" : "m" }));
  const edges = meds.flatMap((m, i) => [{ id: `${m}:size`, from: "size", to: m, kind: "path" as const, est: est(0.459 - i * 0.1) }, { id: `perf:${m}`, from: m, to: "perf", kind: "path" as const, est: est(0.426 - i * 0.07) }]);
  edges.push({ id: "perf:size", from: "size", to: "perf", kind: "path", est: est(0.074), ...(meds.length === 3 ? { bend: true } : {}) } as any);
  return { ...base, nodes, edges } as NodeEdgeSpec;
}

const CASES: [string, NodeEdgeSpec][] = [["gsem1", get("path_gsem")], ["sem1", get("path_sem1")], ["mediation (2)", get("mediation2")],
  ["mediation (1)", mediation(["dig"])], ["mediation (3)", mediation(["dig", "inno", "lev"])]];

describe("node-and-edge diagrams: no overlaps (automatic check)", () => {
  for (const [name, s] of CASES) {
    for (const ci of [true, false]) {
      const view = defaultChartView(s, { show_ci: ci });
      // chat card canvas widths (360 px phone, narrow card, the usual card) and the panel height of a diagram
      for (const W of [330, 480, 700]) {
        it(`${name}: panel ${W} px${ci ? "" : ", no intervals"}`, () => {
          const d = panelDiagram(s, view, W, 360, "en");
          expect(diagramOverlaps(d.geoms, d.P, d.G, d.L)).toEqual([]);
          // intervals stay on the edges at the usual card width; only a phone-width card may drop them
          if (ci && W >= 480) expect(d.showCi, "intervals shown").toBe(true);
        });
      }
      for (const size of ["single", "double"] as const) {
        it(`${name}: paper figure (${size})${ci ? "" : ", no intervals"}`, () => {
          const g = nodeGeom(s, "en", size), P = nodePos(s, g), L = paperLabelOpts(s, view, size);
          expect(diagramOverlaps(edgeGeom(s, P, g, 1, L), P, g, L)).toEqual([]);
        });
      }
    }
  }
  it("gsem1 is a triangle: the direct path runs below the mediator, not through it", () => {
    const s = get("path_gsem");
    const y = Object.fromEntries(s.nodes.map((n) => [n.id, n.pos.y]));
    expect(y.size).toBe(y.perf);
    expect(y.dig).toBeLessThan(y.size - 0.4);
  });
  it("labels sit beside their line, not on it", () => {
    for (const [, s] of CASES) {
      const d = panelDiagram(s, defaultChartView(s), 700, 360, "en");
      for (const g of d.geoms) {
        const sz = d.L.size(g.e);
        if (!sz || g.curve) continue;
        // distance of the label centre from the line >= half the label's extent across the line
        const dx = g.x2 - g.x1, dy = g.y2 - g.y1, len = Math.hypot(dx, dy);
        const dist = Math.abs((g.lx - g.x1) * dy - (g.ly - g.y1) * dx) / len;
        const half = (Math.abs(dy / len) * sz[0]) / 2 + (Math.abs(dx / len) * sz[1]) / 2;
        expect(dist).toBeGreaterThanOrEqual(half - 1e-6);
      }
    }
  });
});

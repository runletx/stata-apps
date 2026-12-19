// Categorical palette: enough colours, indigo first, neighbours distinct for colour-blind readers
// (simulated deutan / protan / tritan), no red / green signal, tokens = constants, used by the pie chart.
import { describe, expect, it } from "vitest";
// @ts-ignore node builtin (vitest runs in node)
import { readFileSync } from "node:fs";
import specsRaw from "../../../tests/golden/chart_specs_b.json?raw";
import { CAT_COLORS, CAT_MIN_DISTANCE, catDistance, oklab } from "./categorical";
import { pieOption } from "./chartB";
import { defaultChartView, type PieSpec } from "../kit/types";

const css: string = readFileSync(new URL("../design/tokens.css", import.meta.url), "utf8");
const tokenValues = (from: number) => {
  const i = css.indexOf("--cat-1:", from);
  const out: string[] = [];
  for (let k = 1; k <= 12; k++) out.push(css.slice(css.indexOf(`--cat-${k}:`, i)).match(/#[0-9a-f]{6}/i)![0].toLowerCase());
  return { out, at: i };
};

describe("categorical palette (pie slices, > 4 category colours)", () => {
  for (const theme of ["light", "dark"] as const) {
    const P = CAT_COLORS[theme];
    it(`${theme}: 12 colours, indigo first, all distinct`, () => {
      expect(P.length).toBeGreaterThanOrEqual(12);
      expect(P[0]).toBe(theme === "light" ? "#5b57e6" : "#8e8bff");   // = --chart-main
      expect(new Set(P).size).toBe(P.length);
    });
    it(`${theme}: neighbours (and last–first of every pie of 5–12 slices) differ for normal and colour-blind vision`, () => {
      for (let n = 5; n <= P.length; n++) {
        for (let i = 0; i < n; i++) {
          const a = P[i], b = P[(i + 1) % n];
          expect(catDistance(a, b), `${theme} n=${n}: ${a} vs ${b}`).toBeGreaterThanOrEqual(CAT_MIN_DISTANCE);
        }
      }
    });
    it(`${theme}: no saturated red or green (colour never says good / bad)`, () => {
      for (const c of P) {
        const [, a, b] = oklab(c);
        const chroma = Math.hypot(a, b), hue = ((Math.atan2(b, a) * 180) / Math.PI + 360) % 360;
        const red = hue < 40 || hue > 350, green = hue > 120 && hue < 165;
        expect(chroma > 0.1 && (red || green), `${c} hue ${hue.toFixed(0)} chroma ${chroma.toFixed(3)}`).toBe(false);
      }
    });
  }
  it("the tokens hold the same values (light block, then both dark blocks)", () => {
    const l = tokenValues(0);
    expect(l.out).toEqual(CAT_COLORS.light);
    const d1 = tokenValues(l.at + 10), d2 = tokenValues(d1.at + 10);
    expect(d1.out).toEqual(CAT_COLORS.dark);
    expect(d2.out).toEqual(CAT_COLORS.dark);
  });
  it("the eight-slice pie (#16) uses eight different palette colours in order", () => {
    const specs: { name: string; spec: any }[] = JSON.parse(specsRaw);
    const s = specs.find((x) => x.name === "pie_count")!.spec as PieSpec;
    expect(s.slices.length).toBe(8);
    const C: any = { axis: "#111", text: "#222", bg: "#fff", font: "sans-serif", series: ["#5b57e6", "#858b98", "#3f4350", "#b3b7c2"], cat: CAT_COLORS.light };
    const b = pieOption(s, defaultChartView(s), C, "en");
    expect(b.legend.map((l) => l.color)).toEqual(CAT_COLORS.light.slice(0, 8));
    expect(b.legend.filter((l) => ["#858b98", "#3f4350", "#b3b7c2"].includes(l.color)).length).toBeLessThanOrEqual(1);
  });
});

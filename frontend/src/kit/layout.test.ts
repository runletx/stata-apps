// The TypeScript formatting engine against the shared golden cases (tests/golden/kit_layout.json, produced with
// the Python copy from real Stata specs): both copies must agree to the character.
import goldRaw from "../../../tests/golden/kit_layout.json?raw";
import specsRaw from "../../../tests/golden/kit_specs.json?raw";
import { describe, expect, it } from "vitest";
import { fmtNum, layout, starsOf, toTsv } from "./layout";

const G = JSON.parse(goldRaw);
const SPECS = JSON.parse(specsRaw);

describe("Table Kit layout (golden, shared with Python)", () => {
  it("formats numbers like the Python engine (hand-written cases)", () => {
    for (const [v, d, group, want] of G.fmt) expect(fmtNum(v, d, group), `${v} ${d}`).toBe(want);
  });
  it("puts stars with p < threshold", () => {
    for (const [p, th, want] of G.stars) expect(starsOf(p, { on: true, thresholds: th, symbols: ["*", "**", "***"] })).toBe(want);
  });
  it(`reproduces all ${G.cases.length} golden layouts`, () => {
    expect(G.cases.length).toBeGreaterThanOrEqual(100);
    for (const c of G.cases) expect(layout(SPECS[c.spec], c.view, c.lang), c.name).toEqual(c.layout);
  });
  it("copies as tab-separated text with ASCII minus", () => {
    const t = toTsv(layout(SPECS.find((s: any) => s.kind === "table.models"), {}, "en"));
    expect(t).toContain("\t");
    expect(t).not.toContain("−");
  });
});

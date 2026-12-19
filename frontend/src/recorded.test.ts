import { describe, expect, it } from "vitest";
import { normalizeSpec, recKey, Recorded } from "./recorded";
import type { RecSpec, Spec } from "./types";

const rs = (over: Partial<RecSpec> = {}): RecSpec => ({
  controls: [], absorb: ["id", "year"], cluster: ["id"], lead_min: -5, lag_max: 5, base: -1, endpoints: "bin", ...over,
});
const sp = (over: Partial<Spec> = {}): Spec => ({ ...rs(), sampleMode: "dynamic", allowUnderidentified: false, ...over } as Spec);

// a small grid shaped like the recorded `main` dataset
const specs: RecSpec[] = [];
for (const controls of [[], ["x"], ["z"], ["x", "z"]])
  for (const lead_min of [-3, -5, -8])
    for (const lag_max of [3, 5, 8])
      for (const endpoints of ["bin", "trim"] as const)
        for (const cluster of [["id"], ["state"]]) specs.push(rs({ controls, lead_min, lag_max, endpoints, cluster }));
for (const controls of [[], ["x"]]) specs.push(rs({ controls, absorb: ["id"] }), rs({ controls, absorb: ["year"] }));
const fixed: [RecSpec, RecSpec][] = [];
for (const a of [[], ["x"]]) for (const b of [[], ["x"]]) fixed.push([rs({ controls: a }), rs({ controls: b })]);
const rec = new Recorded({ specs, fixed });

describe("recorded grid (demo mode)", () => {
  it("key ignores order of variables", () => {
    expect(recKey(rs({ controls: ["z", "x"], absorb: ["year", "id"] }))).toBe(recKey(rs({ controls: ["x", "z"] })));
  });
  it("base other than -1 is not offered (only -1 recorded)", () => {
    expect(rec.allows(sp(), { base: -3 }, null)).toBe(false);
    expect(rec.allows(sp(), { base: -1 }, null)).toBe(true);
  });
  it("window values: only recorded ones", () => {
    expect(rec.leadMins).toEqual([-8, -5, -3]);
    expect(rec.lagMaxes).toEqual([3, 5, 8]);
    expect(rec.allows(sp(), { lead_min: -4 }, null)).toBe(false);
    expect(rec.allows(sp(), { lead_min: -8 }, null)).toBe(true);
  });
  it("combinations: FE without year only at the default window", () => {
    expect(rec.allows(sp(), { absorb: ["id"] }, null)).toBe(true);
    expect(rec.allows(sp({ lead_min: -3 }), { absorb: ["id"] }, null)).toBe(false);
    expect(rec.allows(sp({ controls: ["z"] }), { absorb: ["id"] }, null)).toBe(false);
    expect(rec.allows(sp(), { absorb: [] }, null)).toBe(false);
  });
  it("fixed sample: only pairs recorded with this baseline", () => {
    const b = rs();
    expect(rec.allows(sp({ controls: ["x"] }), { sampleMode: "fixed" }, b)).toBe(true);
    expect(rec.allows(sp({ controls: ["z"] }), { sampleMode: "fixed" }, b)).toBe(false);
    expect(rec.allows(sp({ controls: ["x"] }), { sampleMode: "fixed" }, rs({ lead_min: -3 }))).toBe(false);
    expect(rec.allows(sp({ controls: ["x"] }), { sampleMode: "fixed" }, null)).toBe(false);
    // in fixed mode, other dimensions only within the pairs
    expect(rec.allows(sp({ sampleMode: "fixed" }), { lead_min: -3 }, b)).toBe(false);
  });
  it("edits are checked after the panel's own normalisation", () => {
    expect(normalizeSpec(sp({ lead_min: -1 })).lead_min).toBe(-2);
    expect(normalizeSpec(sp({ base: -3, lead_min: -3 })).base).toBe(-2);
  });
  it("nearest recorded spec keeps the variables and moves the window", () => {
    expect(rec.nearest(sp({ controls: ["x"], lead_min: -4, base: -3 }), null)).toMatchObject({
      controls: ["x"], lead_min: -3, lag_max: 5, base: -1, endpoints: "bin", sampleMode: "dynamic" });
    expect(rec.nearest(sp({ lead_min: -6 }), null)).toMatchObject({ lead_min: -5 });
  });
  it("nearest falls back to the dynamic sample when no pair exists for the baseline", () => {
    const p = rec.nearest(sp({ controls: ["z"], sampleMode: "fixed" }), rs({ lead_min: -3 }));
    expect(p).toMatchObject({ controls: ["z"], sampleMode: "dynamic" });
    const q = rec.nearest(sp({ controls: ["z"], sampleMode: "fixed" }), rs());
    expect(q).toMatchObject({ sampleMode: "fixed" });
    expect(rec.has({ ...sp({ controls: ["z"] }), ...q } as Spec, rs())).toBe(true);
  });
});

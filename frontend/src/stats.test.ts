import { describe, expect, it } from "vitest";
import { ciWith, invttail, recomputeCI, tCrit, ttail } from "./stats";

// Reference values: Stata 18, `display %21.0g invttail(df, (1-level/100)/2)`.
const STATA: [number, number, number][] = [
  [299, 95, 1.967929669065668685],
  [11, 90, 1.795884818704044816],
  [11, 95, 2.200985160091637916],
  [1, 95, 12.7062047361746977],
  [2, 99, 9.924843200918285646],
  [30, 80, 1.310415025391395316],
  [1000, 99.9, 3.300282648423944032],
  [4, 50, 0.7406970841126825356],
  [59, 95, 2.000995378088266108],
  [299, 99, 2.592371884119476277],
];

describe("t critical values (display-only CI changes)", () => {
  it.each(STATA)("invttail(%d) at %d%% matches Stata", (df, level, ref) => {
    expect(Math.abs(tCrit(df, level) - ref)).toBeLessThan(1e-9);
  });
  it("is not 1.96", () => {
    expect(tCrit(11, 95)).toBeGreaterThan(2.2);
  });
  it("ttail and invttail are inverse", () => {
    for (const df of [1, 3, 17, 250]) for (const p of [0.001, 0.025, 0.2, 0.7]) {
      expect(Math.abs(ttail(df, invttail(df, p)) - p)).toBeLessThan(1e-12);
    }
  });
});

describe("recomputeCI", () => {
  const coefs = [
    { rel_time: -2, coef: 0.5, se: 0.1 },
    { rel_time: 0, coef: null, se: null }, // omitted: stays missing, never drawn as 0
  ];
  it("uses df_r from the backend", () => {
    const r = recomputeCI(coefs, { dist: "t", df_r: 11 }, 90)!;
    expect(Math.abs(r.t - 1.795884818704044816)).toBeLessThan(1e-9);
    expect(r.points[0].lo).toBeCloseTo(0.5 - 0.1 * 1.795884818704044816, 12);
    expect(r.points[0].hi).toBeCloseTo(0.5 + 0.1 * 1.795884818704044816, 12);
    expect(r.points[1]).toEqual({ rel_time: 0, coef: null, lo: null, hi: null });
  });
  it("reproduces the backend's own 95% CI", () => {
    const t = 1.967929669065668685; // backend t_crit for df_r=299
    const p = ciWith([{ rel_time: 1, coef: 1.2, se: 0.3 }], t)[0];
    expect(recomputeCI([{ rel_time: 1, coef: 1.2, se: 0.3 }], { dist: "t", df_r: 299 }, 95)!.points[0].lo).toBeCloseTo(p.lo!, 9);
  });
  it("returns null when inference info is insufficient (caller asks the backend)", () => {
    expect(recomputeCI(coefs, { dist: "t", df_r: null }, 95)).toBeNull();
    expect(recomputeCI(coefs, { dist: "normal", df_r: 10 }, 95)).toBeNull();
    expect(recomputeCI(coefs, null, 95)).toBeNull();
  });
});

import { describe, expect, it } from "vitest";
import { chartRange, plotPoints, pretrendView, specDiff, warningList, modelSummary } from "./present";
import { buildOption } from "./Chart";
import { ciWith } from "./stats";

const coef = (k: number, extra: any = {}) => ({ rel_time: k, var: `v${k}`, definition: "", coef: k / 10, se: 0.1,
  ci_low: 0, ci_high: 0, omitted: false, binned: false, n_obs_in_sample: 10, ...extra });

function fit(over: any = {}) {
  return {
    label: null, command: "", spec: { controls: [], absorb: ["id", "t"], cluster: ["id"], lead_min: -3, lag_max: 2, base: -1, endpoints: "bin", outcome: "y" },
    coefficients: [coef(-3, { binned: true }), coef(-2), coef(0), coef(1, { omitted: true, omitted_reason: "no_obs", coef: null, se: null }), coef(2, { binned: true })],
    N: 100, N_clust: 20, num_singletons: 0, df_r: 19, t_crit: 2.09, inference: { dist: "t", df_r: 19 },
    omitted_periods: [1], omitted_reasons: { "1": "no_obs" }, identification: { status: "identified", extra_normalized_periods: [] },
    pretrend_test: { F: 1.1, p: 0.3, df: 2, df_r: 19, rel_times: [-3, -2], significant: false },
    pretrend_status: "not_significant", pretrend_unavailable_reason: null, warnings: [], plot_allowed: true, withheld: false, n_trimmed: 0,
    ...over,
  } as any;
}

describe("plot points", () => {
  const f = fit();
  const pts = plotPoints(f, ciWith(f.coefficients, 2.09));
  it("base period is 0 and marked as normalised base", () => {
    expect(pts.find((p) => p.rel_time === -1)).toMatchObject({ coef: 0, isBase: true });
  });
  it("omitted periods are null (a gap), never 0", () => {
    const p = pts.find((p) => p.rel_time === 1)!;
    expect(p.coef).toBeNull();
    expect(p.omitted).toBe(true);
    expect(p.omittedReason).toContain("没有");
  });
  it("binned endpoints are labelled ≤ / ≥ by the actual window", () => {
    expect(pts[0].binnedLabel).toBe("≤−3");
    expect(pts[pts.length - 1].binnedLabel).toBe("≥2");
  });
});

describe("pre-trend wording (three states)", () => {
  it("not significant", () => {
    expect(pretrendView(fit(), 95).text).toBe("未拒绝前期系数联合为零的原假设，但这不等于平行趋势成立。");
  });
  it("significant", () => {
    const v = pretrendView(fit({ pretrend_test: { F: 9, p: 0.001, rel_times: [-3, -2] } }), 95);
    expect(v.state).toBe("significant");
    expect(v.text).toBe("存在显著的前期差异，解释因果效应时需谨慎。");
  });
  it("follows the display level", () => {
    const f = fit({ pretrend_test: { F: 3, p: 0.07, rel_times: [-3, -2] } });
    expect(pretrendView(f, 95).state).toBe("not_significant");
    expect(pretrendView(f, 90).state).toBe("significant");
  });
  it("unavailable shows N/A and the reason", () => {
    const v = pretrendView(fit({ pretrend_test: null, pretrend_unavailable_reason: { code: "NO_LEADS", zh: "窗口里除了基期以外没有前期", en: "" } }), 95);
    expect(v.state).toBe("unavailable");
    expect(v.text).toContain("N/A");
    expect(v.text).toContain("没有前期");
  });
  it("English wording (fixed text, same three states)", () => {
    expect(pretrendView(fit(), 95, "en").text).toBe("The null that the pre-period coefficients are jointly zero is not rejected, but this does not mean parallel trends hold.");
    const v = pretrendView(fit({ pretrend_test: { F: 9, p: 0.001, rel_times: [-3, -2] } }), 95, "en");
    expect(v.text).toBe("There are significant pre-period differences; interpret causal effects with caution.");
    const u = pretrendView(fit({ pretrend_test: null, pretrend_unavailable_reason: { code: "NO_LEADS", zh: "没有前期", en: "no leads" } }), 95, "en");
    expect(u.text).toBe("Pre-trend test: N/A (no leads)");
  });
  it("never says passed", () => {
    for (const p of [0.001, 0.5]) {
      for (const l of ["zh", "en"] as const) {
        const v = pretrendView(fit({ pretrend_test: { F: 1, p, rel_times: [-2] } }), 95, l);
        expect(v.text).not.toMatch(/passed|通过/i);
      }
    }
    const s = modelSummary({ fit: fit(), roles: { outcome: "y", id: "id", time: "t", first_treat: "g", treat: null },
      spec: { ...fit().spec, sampleMode: "dynamic", allowUnderidentified: false }, level: 95, t: 2.09,
      ci: ciWith(fit().coefficients, 2.09), sessionId: "s", epoch: 0 });
    expect(s).not.toMatch(/passed/i);
    expect(s).toContain("does not establish parallel trends");
  });
});

describe("warnings", () => {
  it("sorted by severity, pre-trend notes not repeated", () => {
    const ws = warningList([
      { code: "SINGLETONS_DROPPED", severity: "info", en: "", zh: "" },
      { code: "PRETREND_NOT_PROOF", severity: "info", en: "", zh: "" },
      { code: "UNDERIDENTIFIED", severity: "error", en: "", zh: "" },
      { code: "STAGGERED_ADOPTION", severity: "caution", en: "", zh: "" },
    ] as any);
    expect(ws.map((w) => w.code)).toEqual(["UNDERIDENTIFIED", "STAGGERED_ADOPTION", "SINGLETONS_DROPPED"]);
  });
});

describe("plot range for the result on screen", () => {
  const w = (lead_min: number, lag_max: number) => ({ lead_min, lag_max });
  it("follows the result's own window when the display range is the whole current window", () => {
    // a reported case: the window edited to -4..5 (not recorded); the older -5..5 result stays on screen
    expect(chartRange(w(-5, 5), w(-4, 5), { rangeMin: -4, rangeMax: 5 })).toEqual([-5, 5]);
    expect(chartRange(w(-5, 5), w(-5, 5), { rangeMin: -5, rangeMax: 5 })).toEqual([-5, 5]);
    expect(chartRange(w(-3, 3), w(-8, 8), { rangeMin: -8, rangeMax: 8 })).toEqual([-3, 3]);
  });
  it("keeps a narrower range the user chose, clipped to the result's window", () => {
    expect(chartRange(w(-5, 5), w(-5, 5), { rangeMin: -3, rangeMax: 4 })).toEqual([-3, 4]);
    expect(chartRange(w(-3, 3), w(-8, 8), { rangeMin: -6, rangeMax: 6 })).toEqual([-3, 3]);
  });
  it("binned endpoint labels are always shown on the axis", () => {
    const f = fit();
    const pts = plotPoints(f, ciWith(f.coefficients, 2.09));
    const o: any = buildOption([{ name: "a", color: "#000", points: pts, offset: 0 }], chartRange(f.spec, w(-2, 2), { rangeMin: -2, rangeMax: 2 }), 95);
    expect(o.xAxis.axisLabel.customValues[0]).toBe(-3);
    expect(o.xAxis.axisLabel.formatter(-3)).toBe("≤−3");
    expect(o.xAxis.axisLabel.showMinLabel).toBe(true);
    expect(o.xAxis.axisLabel.showMaxLabel).toBe(true);
  });
});

describe("baseline line keeps only the key differences (C3.1)", () => {
  const sp = (o: any = {}) => ({ controls: ["x"], absorb: ["id", "year"], cluster: ["id"], lead_min: -5, lag_max: 5, base: -1, endpoints: "bin", ...o }) as any;
  it("same specification: nothing", () => {
    expect(specDiff(sp(), sp({ controls: ["x"] }), "en")).toEqual([]);
  });
  it("lists the baseline's values of the differing fields only", () => {
    // copy change: was "covariates none" (read "differs in covariates none"); now "Baseline uses no covariates"
    expect(specDiff(sp({ controls: [] }), sp(), "en")).toEqual(["no covariates"]);
    expect(specDiff(sp({ controls: ["z", "x"] }), sp(), "en")).toEqual(["covariates z, x"]);
    expect(specDiff(sp({ controls: [] }), sp(), "zh")).toEqual(["无控制变量"]);
    expect(specDiff(sp({ lead_min: -3, endpoints: "trim" }), sp(), "en")).toEqual(["window −3..5", "trimmed endpoints"]);
    expect(specDiff(sp({ cluster: ["state"], base: -2 }), sp(), "zh")).toEqual(["聚类 state", "基期 -2"]);
  });
});

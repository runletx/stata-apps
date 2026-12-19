import { describe, expect, it } from "vitest";
import { baselineFor, initialSpec, restoreSpec, sameOpen } from "./restore";
import type { Baseline, HistoryEntry, HistoryResponse, OpenConfig } from "./types";

const roles = { outcome: "y", id: "id", time: "year", first_treat: "g", treat: null };

function cfg(over: Partial<OpenConfig> = {}): OpenConfig {
  return {
    session_id: "s1", epoch: 3, worker_alive: true, roles, frame: "default", N: 100, unit_time_unique: true,
    control_candidates: ["x", "z"], control_candidates_auto: false, fe_candidates: ["id", "year"],
    cluster_candidates: ["id", "state"], panel: { n_units_never_treated: 1, n_units_treated: 2, cohorts: [], rel_range: null },
    warnings: [], defaults: { lead_min: -5, lag_max: 5, base: -1, endpoints: "bin", level: 95, absorb: ["id", "year"], cluster: ["id"] },
    open_id: "o-A", ...over,
  };
}

function entry(seq: number, over: Partial<HistoryEntry> = {}): HistoryEntry {
  return {
    seq, epoch: 3, job_id: `j${seq}`, kind: "estimate", at: "10:00:00", N: 90, N_clust: 10, pretrend_p: 0.3,
    identification: "identified", withheld: false, roles, open_id: "o-A", allow_underidentified: false,
    spec: { controls: ["x"], absorb: ["id", "year"], cluster: ["state"], lead_min: -8, lag_max: 3, base: -2, endpoints: "trim" },
    ...over,
  };
}

function hist(history: HistoryEntry[], over: Partial<HistoryResponse> = {}): HistoryResponse {
  return { session_id: "s1", epoch: 3, worker_alive: true, history, baseline: null, open_config: null, counters: {}, ...over };
}

describe("restore the last spec of a re-mounted panel", () => {
  it("fresh open (no entry of this open_id): defaults", () => {
    expect(restoreSpec(cfg(), hist([entry(1, { open_id: "o-OTHER" })]))).toBeNull();
    expect(restoreSpec(cfg(), hist([]))).toBeNull();
  });

  it("re-mount: the last entry of the same opened lab wins", () => {
    const r = restoreSpec(cfg(), hist([entry(1), entry(2, { spec: { ...entry(2).spec, controls: ["z"] } }), entry(3, { open_id: "o-B" })]));
    expect(r?.entry.seq).toBe(2);
    expect(r?.spec).toMatchObject({ controls: ["z"], cluster: ["state"], lead_min: -8, lag_max: 3, base: -2, endpoints: "trim", sampleMode: "dynamic" });
  });

  it("other session, other data (epoch) or other variables: defaults", () => {
    expect(restoreSpec(cfg(), hist([entry(1)], { session_id: "s2" }))).toBeNull();
    expect(restoreSpec(cfg(), hist([entry(1, { epoch: 2 })]))).toBeNull();
    expect(restoreSpec(cfg(), hist([entry(1, { roles: { ...roles, outcome: "y2" } })]))).toBeNull();
  });

  it("controls that are no longer candidates are dropped; allow flag kept", () => {
    const r = restoreSpec(cfg({ control_candidates: ["z"] }), hist([entry(1, { allow_underidentified: true })]));
    expect(r?.spec.controls).toEqual([]);
    expect(r?.spec.allowUnderidentified).toBe(true);
  });

  it("fixed-sample mode only comes back with a baseline of this lab on this data", () => {
    const fixed = entry(4, { kind: "fixed" });
    const bl = { job_id: "j1", epoch: 3, spec: {}, result: {} as any, pinned_at: "", entry: entry(1) } as Baseline;
    expect(restoreSpec(cfg(), hist([fixed], { baseline: bl }))?.spec.sampleMode).toBe("fixed");
    expect(restoreSpec(cfg(), hist([fixed]))?.spec.sampleMode).toBe("dynamic");
    const other = { ...bl, entry: entry(1, { open_id: "o-B" }) };
    expect(restoreSpec(cfg(), hist([fixed], { baseline: other }))?.spec.sampleMode).toBe("dynamic");
    expect(baselineFor(cfg(), other)).toBeNull();
    expect(baselineFor(cfg(), bl)).toBe(bl);
  });

  it("sameOpen uses open_id when present", () => {
    expect(sameOpen(cfg(), cfg())).toBe(true);
    expect(sameOpen(cfg(), cfg({ open_id: "o-B" }))).toBe(false);
    expect(sameOpen(cfg({ open_id: undefined }), cfg({ open_id: undefined }))).toBe(true);
    expect(initialSpec(cfg()).controls).toEqual([]);
  });
});

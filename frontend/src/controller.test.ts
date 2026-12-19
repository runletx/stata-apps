import { describe, expect, it } from "vitest";
import { checkConsistency, EstimateController, NO_SESSION_HERE, specKey, type Outcome, type Snapshot } from "./controller";
import type { EngineTransport } from "./transport";
import type { EstimateRequest, JobStatus, Spec } from "./types";

const roles = { outcome: "y", id: "id", time: "year", first_treat: "g", treat: null };
const baseSpec: Spec = {
  controls: [], absorb: ["id", "year"], cluster: ["id"], lead_min: -5, lag_max: 5, base: -1,
  endpoints: "bin", sampleMode: "dynamic", allowUnderidentified: false,
};

function fitFor(spec: Spec, tag: string) {
  return {
    label: null, command: tag, spec: { ...spec, outcome: "y" }, coefficients: [], N: 100, N_clust: 10,
    num_singletons: 0, df_r: 9, t_crit: 2.26, inference: { dist: "t", df_r: 9 }, omitted_periods: [],
    omitted_reasons: {}, identification: { status: "identified", extra_normalized_periods: [] },
    pretrend_test: null, pretrend_status: "unavailable", pretrend_unavailable_reason: null, warnings: [],
    plot_allowed: true, withheld: false, n_trimmed: 0,
  } as any;
}

/** Fake transport: each job finishes after `delays[n]` ms of fake time (manually advanced). */
class FakeTransport implements Partial<EngineTransport> {
  kind = "mcp-apps" as const;
  submits: EstimateRequest[] = [];
  jobs = new Map<string, { req: EstimateRequest; resolveAt: number; mutate?: (j: JobStatus) => void }>();
  now = 0;
  delays: number[] = [];
  mutate: ((j: JobStatus) => void) | undefined;
  async submit(req: EstimateRequest) {
    const id = `j${this.submits.length}`;
    this.submits.push(structuredClone(req));
    this.jobs.set(id, { req, resolveAt: this.now + (this.delays[this.submits.length - 1] ?? 0), mutate: this.mutate });
    return { job_id: id, state: "queued" as const, session_id: "s1", epoch: 0, worker_alive: true };
  }
  async submitFixed(req: EstimateRequest) { return this.submit(req); }
  async job(id: string): Promise<JobStatus> {
    const j = this.jobs.get(id)!;
    while (this.now < j.resolveAt) await new Promise((r) => setTimeout(r, 0));
    const st: JobStatus = {
      job_id: id, kind: j.req.spec.sampleMode === "fixed" ? "fixed" : "estimate", state: "done",
      spec: { ...j.req.spec }, result: fitFor(j.req.spec, id), session_id: "s1", epoch: 0, worker_alive: true,
    };
    j.mutate?.(st);
    return st;
  }
}

function setup(delays: number[] = []) {
  const t = new FakeTransport();
  t.delays = delays;
  let spec: Spec = { ...baseSpec };
  let timers: { fn: () => void; at: number; id: number }[] = [];
  let clock = 0;
  let nextId = 1;
  const outcomes: Outcome[] = [];
  const snap = (): Snapshot => ({ roles, spec, panel_id: "panel-1", session_id: "s1", epoch: 0 });
  const c = new EstimateController(t as unknown as EngineTransport, snap, { onOutcome: (o) => outcomes.push(o) }, {
    debounceMs: 300, waitMs: 1000,
    setTimer: (fn, ms) => { const id = nextId++; timers.push({ fn, at: clock + ms, id }); return id; },
    clearTimer: (id) => { timers = timers.filter((x) => x.id !== id); },
  });
  const advance = (ms: number) => {
    clock += ms;
    const due = timers.filter((x) => x.at <= clock);
    timers = timers.filter((x) => x.at > clock);
    due.forEach((x) => x.fn());
  };
  return { t, c, outcomes, advance, setSpec: (s: Partial<Spec>) => { spec = { ...spec, ...s }; } };
}

const flush = () => new Promise((r) => setTimeout(r, 5));

describe("debounce", () => {
  it("5 quick changes -> exactly one request, with the final state", async () => {
    const { t, c, advance, setSpec, outcomes } = setup();
    for (const k of ["a", "b", "c", "d", "e"]) {
      setSpec({ controls: [k] });
      c.schedule();
      advance(100);
    }
    expect(t.submits.length).toBe(0);
    advance(300);
    await flush();
    expect(t.submits.length).toBe(1);
    expect(t.submits[0].spec.controls).toEqual(["e"]);
    expect(outcomes.map((o) => o.type)).toEqual(["accepted"]);
  });
});

describe("Latest-Wins", () => {
  it("an older request that finishes last is never shown", async () => {
    const { t, c, setSpec, outcomes } = setup([50, 0]); // first job slow, second fast
    setSpec({ controls: ["x"] });
    const p1 = c.fire();
    setSpec({ controls: ["z"] });
    const p2 = c.fire();
    await flush();
    t.now = 100; // release the slow first job
    await Promise.all([p1, p2]);
    const accepted = outcomes.filter((o) => o.type === "accepted");
    expect(accepted.length).toBe(1);
    expect(accepted[0].version).toBe(2);
    expect((accepted[0] as any).fit.spec.controls).toEqual(["z"]);
    const dropped = outcomes.find((o) => o.version === 1)!;
    expect(dropped).toMatchObject({ type: "dropped", reason: "newer-request" });
  });

  it("errors of older requests are dropped too", async () => {
    const { c, outcomes, t } = setup();
    (t as any).submit = async () => { throw new Error("boom"); };
    const p1 = c.fire();
    c.cancelAll();
    await p1;
    expect(outcomes[0]).toMatchObject({ type: "dropped" });
  });

  it("five rapid fires: only the last is accepted", async () => {
    const { t, c, setSpec, outcomes } = setup([40, 30, 20, 10, 0]);
    const ps: Promise<unknown>[] = [];
    for (const k of ["a", "b", "c", "d", "e"]) {
      setSpec({ controls: [k] });
      ps.push(c.fire());
    }
    await flush();
    t.now = 1000;
    await Promise.all(ps);
    const acc = outcomes.filter((o) => o.type === "accepted");
    expect(acc.length).toBe(1);
    expect((acc[0] as any).fit.spec.controls).toEqual(["e"]);
  });
});

describe("result / UI consistency check", () => {
  const snap = (spec: Spec): Snapshot => ({ roles, spec, panel_id: "p", session_id: "s1", epoch: 0 });
  const job = (spec: Spec, extra: Partial<JobStatus> = {}): JobStatus => ({
    job_id: "j", kind: spec.sampleMode === "fixed" ? "fixed" : "estimate", state: "done", spec: { ...spec },
    result: fitFor(spec, "j"), session_id: "s1", epoch: 0, worker_alive: true, ...extra,
  });

  it("accepts a matching result; control order does not matter", () => {
    const s = { ...baseSpec, controls: ["x", "z"] };
    expect(checkConsistency(job({ ...s, controls: ["z", "x"] }), snap(s)).ok).toBe(true);
  });
  it("rejects when the UI changed after submission", () => {
    expect(checkConsistency(job(baseSpec), snap({ ...baseSpec, controls: ["x"] }))).toMatchObject({ ok: false });
    expect(checkConsistency(job(baseSpec), snap({ ...baseSpec, lag_max: 4 }))).toMatchObject({ ok: false });
    expect(checkConsistency(job(baseSpec), snap({ ...baseSpec, endpoints: "trim" }))).toMatchObject({ ok: false });
  });
  it("rejects when the backend estimated something else than requested", () => {
    const j = job(baseSpec);
    (j.result as any).spec.cluster = ["state"];
    expect(checkConsistency(j, snap(baseSpec))).toMatchObject({ ok: false, why: "estimated spec differs" });
  });
  it("rejects results from another session or sample mode", () => {
    expect(checkConsistency(job(baseSpec, { session_id: "s0" }), snap(baseSpec))).toMatchObject({ ok: false, why: "session changed" });
    expect(checkConsistency(job(baseSpec), snap({ ...baseSpec, sampleMode: "fixed" }))).toMatchObject({ ok: false });
  });
  it("a mismatching result is dropped by the controller", async () => {
    const { t, c, outcomes } = setup();
    t.mutate = (j) => { (j.result as any).spec.lead_min = -4; };
    await c.fire();
    expect(outcomes[0]).toMatchObject({ type: "dropped", reason: "mismatch" });
  });
  it("specKey ignores order but not content", () => {
    expect(specKey({ ...baseSpec, controls: ["a", "b"] })).toBe(specKey({ ...baseSpec, controls: ["b", "a"] }));
    expect(specKey(baseSpec)).not.toBe(specKey({ ...baseSpec, base: -2 }));
  });
});

describe("session reset", () => {
  it("a job reporting another session id becomes session_reset", async () => {
    const { t, c, outcomes } = setup();
    t.mutate = (j) => { j.session_id = "s2"; };
    await c.fire();
    expect(outcomes[0].type).toBe("session_reset");
  });

  it("an answer from a server process without any session says so (two server processes)", async () => {
    const { t, c, outcomes } = setup();
    t.mutate = (j) => { j.session_id = null; j.worker_alive = false; j.state = "session_reset"; };
    await c.fire();
    expect(outcomes[0]).toMatchObject({ type: "session_reset", detail: NO_SESSION_HERE });
  });

  it("a dead worker of the same session is still the plain reset", async () => {
    const { t, c, outcomes } = setup();
    t.mutate = (j) => { j.worker_alive = false; };
    await c.fire();
    expect(outcomes[0]).toMatchObject({ type: "session_reset", detail: "Stata worker is not running" });
  });
});

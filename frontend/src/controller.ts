// Debounce + Latest-Wins + polling + "does this result still match the UI?" check.
// Pure TypeScript (no React), so it is unit-tested with a fake transport (controller.test.ts).
import type { EngineTransport } from "./transport";
import { TransportError } from "./transport";
import type { FitResult, FixedResult, JobStatus, Roles, Spec } from "./types";

export interface Snapshot {
  roles: Roles;
  spec: Spec;
  panel_id: string;
  session_id: string;
  epoch: number;
  open_id?: string | null;
}

export type Outcome =
  | { type: "accepted"; version: number; job: JobStatus; fit: FitResult; fixed: FixedResult | null }
  | { type: "dropped"; version: number; reason: "newer-request" | "superseded" | "mismatch"; detail?: string }
  | { type: "stale"; version: number; job: JobStatus }
  | { type: "session_reset"; version: number; job: JobStatus | null; detail: string }
  | { type: "error"; version: number; message: string; invalid: boolean; kind?: string };

export interface ControllerHandlers {
  onPending?(version: number, snap: Snapshot): void;
  onSubmitted?(version: number, jobId: string): void;
  onOutcome(o: Outcome): void;
}

export interface ControllerOptions {
  debounceMs: number;
  waitMs: number;
  setTimer: (fn: () => void, ms: number) => unknown;
  clearTimer: (h: unknown) => void;
}

/** session_reset detail: the server process that answered has no Stata session. */
export const NO_SESSION_HERE = "no Stata session in the server process that answered";

const TERMINAL = new Set(["done", "error", "stale", "superseded", "session_reset", "unknown"]);

const sortedCopy = (a: string[] | undefined | null) => [...(a ?? [])].sort();

/** Canonical key of everything that requires re-estimation. Order of controls/FE/cluster does not matter. */
export function specKey(s: Pick<Spec, "controls" | "absorb" | "cluster" | "lead_min" | "lag_max" | "base" | "endpoints"> &
  Partial<Pick<Spec, "sampleMode" | "allowUnderidentified">>): string {
  return JSON.stringify([
    sortedCopy(s.controls), sortedCopy(s.absorb), sortedCopy(s.cluster),
    s.lead_min, s.lag_max, s.base, s.endpoints, s.sampleMode ?? null, !!s.allowUnderidentified,
  ]);
}

/** Main fit of a job result (in fixed mode: the "current" specification). */
export function mainFit(job: JobStatus): { fit: FitResult | null; fixed: FixedResult | null } {
  const r: any = job.result;
  if (!r) return { fit: null, fixed: null };
  if (r.sample_mode === "fixed") {
    const fit = (r.specs as FitResult[]).find((s) => s.label === "current") ?? null;
    return { fit, fixed: r as FixedResult };
  }
  return { fit: r as FitResult, fixed: null };
}

/**
 * Does a finished job still describe what the UI shows right now? Checked on the job's echo of the request
 * AND on the spec the backend actually estimated (after its own validation), plus session and mode.
 */
export function checkConsistency(job: JobStatus, cur: Snapshot): { ok: boolean; why?: string } {
  if (job.session_id && job.session_id !== cur.session_id) return { ok: false, why: "session changed" };
  const wantFixed = cur.spec.sampleMode === "fixed";
  if ((job.kind === "fixed") !== wantFixed) return { ok: false, why: "sample mode changed" };
  const { fit } = mainFit(job);
  if (!fit) return { ok: false, why: "no result" };
  const estKey = (s: any) => specKey({ ...s, sampleMode: undefined, allowUnderidentified: false });
  const curKey = estKey(cur.spec);
  if (job.spec && estKey(job.spec) !== curKey) return { ok: false, why: "request spec differs" };
  if (estKey(fit.spec) !== curKey) return { ok: false, why: "estimated spec differs" };
  if (fit.spec.outcome !== cur.roles.outcome) return { ok: false, why: "outcome differs" };
  if (fit.exploratory && !cur.spec.allowUnderidentified) return { ok: false, why: "exploratory result no longer requested" };
  return { ok: true };
}

export class EstimateController {
  private version = 0;
  private timer: unknown = null;
  readonly stats = { scheduled: 0, submitted: 0, polls: 0, accepted: 0, dropped: 0 };

  constructor(
    private readonly t: EngineTransport,
    private readonly snapshot: () => Snapshot | null,
    private readonly h: ControllerHandlers,
    private readonly o: ControllerOptions = {
      debounceMs: 350,
      waitMs: 1500,
      setTimer: (fn, ms) => setTimeout(fn, ms),
      clearTimer: (x) => clearTimeout(x as any),
    },
  ) {}

  get latestVersion() {
    return this.version;
  }

  isLatest(v: number) {
    return v === this.version;
  }

  /** Debounced: many quick changes -> one request with the state at the end. */
  schedule() {
    this.stats.scheduled++;
    if (this.timer !== null) this.o.clearTimer(this.timer);
    this.timer = this.o.setTimer(() => {
      this.timer = null;
      void this.fire();
    }, this.o.debounceMs);
  }

  /** Invalidate everything in flight (e.g. session reset); nothing older will be shown. */
  cancelAll() {
    if (this.timer !== null) this.o.clearTimer(this.timer);
    this.timer = null;
    this.version++;
  }

  /** Submit now (no debounce). Returns the outcome (also passed to onOutcome). */
  async fire(): Promise<Outcome | null> {
    const snap = this.snapshot();
    if (!snap) return null;
    const v = ++this.version;
    this.h.onPending?.(v, snap);
    const req = { roles: snap.roles, spec: snap.spec, panel_id: snap.panel_id, req_version: v,
                  session_id: snap.session_id, epoch: snap.epoch, open_id: snap.open_id ?? null };
    let jobId: string;
    try {
      const ack = snap.spec.sampleMode === "fixed" ? await this.t.submitFixed(req) : await this.t.submit(req);
      this.stats.submitted++;
      jobId = ack.job_id;
      this.h.onSubmitted?.(v, jobId);
    } catch (e: any) {
      return this.emit({ type: "error", version: v, message: String(e?.message ?? e),
                         invalid: e instanceof TransportError && e.kind === "invalid" });
    }
    let job: JobStatus;
    for (;;) {
      if (!this.isLatest(v)) return this.emit({ type: "dropped", version: v, reason: "newer-request" });
      try {
        this.stats.polls++;
        job = await this.t.job(jobId, this.o.waitMs);
      } catch (e: any) {
        return this.emit({ type: "error", version: v, message: String(e?.message ?? e), invalid: false });
      }
      if (job.session_id && job.session_id !== snap.session_id) {
        return this.emit({ type: "session_reset", version: v, job, detail: "session id changed" });
      }
      // No session at all on the answering process while the panel was opened on one: the call reached another
      // stata-apps process (Claude Desktop keeps two connections per local server) or a restarted server.
      if (!job.worker_alive && !job.session_id && snap.session_id) {
        return this.emit({ type: "session_reset", version: v, job, detail: NO_SESSION_HERE });
      }
      if (!job.worker_alive) return this.emit({ type: "session_reset", version: v, job, detail: "Stata worker is not running" });
      if (TERMINAL.has(job.state)) break;
    }
    if (!this.isLatest(v)) return this.emit({ type: "dropped", version: v, reason: "newer-request" });
    switch (job.state) {
      case "superseded":
        return this.emit({ type: "dropped", version: v, reason: "superseded" });
      case "stale":
        return this.emit({ type: "stale", version: v, job });
      case "session_reset":
      case "unknown":
        return this.emit({ type: "session_reset", version: v, job, detail: job.error?.message ?? job.state });
      case "error":
        return this.emit({ type: "error", version: v, message: job.error?.message ?? "error", invalid: false,
                           kind: job.error?.kind });
    }
    // done: does it still match the UI right now?
    const cur = this.snapshot();
    const chk = cur ? checkConsistency(job, cur) : { ok: false, why: "no UI state" };
    if (!chk.ok) return this.emit({ type: "dropped", version: v, reason: "mismatch", detail: chk.why });
    const { fit, fixed } = mainFit(job);
    return this.emit({ type: "accepted", version: v, job, fit: fit!, fixed });
  }

  private emit(o: Outcome): Outcome {
    // Anything about an older request is dropped, whatever it says (Latest-Wins).
    if (o.type !== "dropped" && !this.isLatest(o.version)) o = { type: "dropped", version: o.version, reason: "newer-request" };
    if (o.type === "accepted") this.stats.accepted++;
    if (o.type === "dropped") this.stats.dropped++;
    this.h.onOutcome(o);
    return o;
  }
}

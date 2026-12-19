// Demo (Mock) mode: which specifications have a recorded result, so the panel offers only those.
// Pure functions, unit-tested (recorded.test.ts). Not used with live Stata (grid = null -> everything allowed).
import type { RecordedGrid, RecSpec, SampleMode, Spec } from "./types";

const sorted = (a: string[]) => [...a].sort();

/** Same key as mock_engine.spec_key (order of controls / FE / clusters does not matter). */
export function recKey(s: RecSpec): string {
  return JSON.stringify([sorted(s.controls), sorted(s.absorb), sorted(s.cluster), s.lead_min, s.lag_max, s.base, s.endpoints]);
}

/** The panel's own adjustments after an edit (bin needs a pre-period besides the base, base inside the window). */
export function normalizeSpec(spec: Spec): Spec {
  const s = { ...spec };
  if (s.endpoints === "bin" && s.lead_min > -2) s.lead_min = -2;
  if (s.base < s.lead_min) s.base = s.lead_min === -1 ? -1 : Math.min(-1, Math.max(s.lead_min + 1, s.base));
  if (s.endpoints === "bin" && s.base === s.lead_min && s.lead_min !== -1) s.base = s.lead_min + 1;
  return s;
}

export class Recorded {
  private readonly single: Set<string>;
  private readonly pairs: Map<string, RecSpec[]>;
  /** Window values that occur anywhere in the grid (the dropdowns list these). */
  readonly leadMins: number[];
  readonly lagMaxes: number[];

  constructor(private readonly grid: RecordedGrid) {
    this.single = new Set(grid.specs.map(recKey));
    this.pairs = new Map();
    for (const [b, c] of grid.fixed) {
      const k = recKey(b);
      if (!this.pairs.has(k)) this.pairs.set(k, []);
      this.pairs.get(k)!.push(c);
    }
    this.leadMins = [...new Set(grid.specs.map((s) => s.lead_min))].sort((a, b) => a - b);
    this.lagMaxes = [...new Set(grid.specs.map((s) => s.lag_max))].sort((a, b) => a - b);
  }

  /** Specs that can be shown in this sample mode (fixed: only pairs recorded with this baseline). */
  candidates(mode: SampleMode, baseline: RecSpec | null): RecSpec[] {
    if (mode === "fixed") return baseline ? this.pairs.get(recKey(baseline)) ?? [] : [];
    return this.grid.specs;
  }

  has(spec: Spec, baseline: RecSpec | null): boolean {
    const k = recKey(spec);
    if (spec.sampleMode === "fixed") return !!baseline && (this.pairs.get(recKey(baseline)) ?? []).some((c) => recKey(c) === k);
    return this.single.has(k);
  }

  /** Would this edit (after the panel's own normalisation) land on a recorded spec? */
  allows(spec: Spec, patch: Partial<Spec>, baseline: RecSpec | null): boolean {
    return this.has(normalizeSpec({ ...spec, ...patch }), baseline);
  }

  /**
   * The recorded spec closest to `spec` (fewest / smallest changes), as a patch for the panel.
   * In fixed mode without any recorded pair for this baseline it falls back to the dynamic sample.
   */
  nearest(spec: Spec, baseline: RecSpec | null): Partial<Spec> | null {
    let mode: SampleMode = spec.sampleMode;
    let cands = this.candidates(mode, baseline);
    if (!cands.length && mode === "fixed") {
      mode = "dynamic";
      cands = this.candidates(mode, baseline);
    }
    let best: RecSpec | null = null;
    let bestD = Infinity;
    for (const c of cands) {
      const d = distance(spec, c);
      if (d < bestD) {
        bestD = d;
        best = c;
      }
    }
    if (!best) return null;
    return { controls: [...best.controls], absorb: [...best.absorb], cluster: [...best.cluster], lead_min: best.lead_min,
             lag_max: best.lag_max, base: best.base, endpoints: best.endpoints, sampleMode: mode };
  }
}

const symDiff = (a: string[], b: string[]) => a.filter((x) => !b.includes(x)).length + b.filter((x) => !a.includes(x)).length;

function distance(a: RecSpec, b: RecSpec): number {
  // variables outweigh window steps: keep the user's controls / FE / cluster, move the window first
  return 4 * (symDiff(a.controls, b.controls) + symDiff(a.absorb, b.absorb) + symDiff(a.cluster, b.cluster)) +
    2 * Number(a.endpoints !== b.endpoints) + Math.abs(a.lead_min - b.lead_min) + Math.abs(a.lag_max - b.lag_max) +
    Math.abs(a.base - b.base);
}

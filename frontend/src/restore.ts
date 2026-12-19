// What a (re-)mounted panel starts from.
//
// Claude Desktop re-renders old panels (scrolling back, reopening a chat). The backend keeps the session's
// spec history and baseline, so a re-mounted panel that started from the defaults would compare its first
// result with the last spec the user had and report "sample changed". Rule: a panel restores the last spec
// *of the same opened lab* (same open_id), in the same session and on the same data (same epoch). A fresh
// stata_event_study call (new open_id) starts from the defaults, as before.
import type { Baseline, HistoryEntry, HistoryResponse, OpenConfig, Roles, Spec } from "./types";

export function initialSpec(cfg: OpenConfig): Spec {
  const d = cfg.defaults;
  return {
    controls: [], absorb: [...d.absorb], cluster: [...d.cluster], lead_min: d.lead_min, lag_max: d.lag_max,
    base: d.base, endpoints: d.endpoints, sampleMode: "dynamic", allowUnderidentified: false,
  };
}

const rolesEqual = (a: Roles | undefined, b: Roles) =>
  !!a && a.outcome === b.outcome && a.id === b.id && a.time === b.time && a.first_treat === b.first_treat &&
  (a.treat ?? null) === (b.treat ?? null);

/** Is this the same opened lab (re-delivered tool result, re-mount)? */
export function sameOpen(a: OpenConfig, b: OpenConfig): boolean {
  if (a.open_id || b.open_id) return a.open_id === b.open_id;
  return a.session_id === b.session_id && JSON.stringify(a.roles) === JSON.stringify(b.roles);
}

/** The baseline as this panel may use it: pinned from this lab, in this session, on this data. */
export function baselineFor(cfg: OpenConfig, b: Baseline | null): Baseline | null {
  if (!b) return null;
  const from = b.entry?.open_id;
  if (from && cfg.open_id && from !== cfg.open_id) return null;
  return b;
}

export function restoreSpec(cfg: OpenConfig, h: HistoryResponse): { spec: Spec; entry: HistoryEntry } | null {
  if (!cfg.open_id || !cfg.session_id || h.session_id !== cfg.session_id) return null;
  const mine = h.history.filter((e) => e.open_id === cfg.open_id && e.epoch === cfg.epoch && rolesEqual(e.roles, cfg.roles));
  const e = mine[mine.length - 1];
  if (!e) return null;
  const d = initialSpec(cfg);
  const sp = e.spec as Partial<Spec> & Record<string, unknown>;
  const bl = baselineFor(cfg, h.baseline);
  const fixedOk = e.kind === "fixed" && !!bl && bl.epoch === cfg.epoch;
  const list = (v: unknown, dflt: string[]) => (Array.isArray(v) ? (v as string[]) : dflt);
  return {
    entry: e,
    spec: {
      controls: list(sp.controls, []).filter((c) => cfg.control_candidates.includes(c)),
      absorb: list(sp.absorb, d.absorb),
      cluster: list(sp.cluster, d.cluster),
      lead_min: typeof sp.lead_min === "number" ? sp.lead_min : d.lead_min,
      lag_max: typeof sp.lag_max === "number" ? sp.lag_max : d.lag_max,
      base: typeof sp.base === "number" ? sp.base : d.base,
      endpoints: sp.endpoints === "trim" ? "trim" : sp.endpoints === "bin" ? "bin" : d.endpoints,
      sampleMode: fixedOk ? "fixed" : "dynamic",
      allowUnderidentified: !!e.allow_underidentified,
    },
  };
}

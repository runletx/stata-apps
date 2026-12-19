// Request / result shapes shared by every transport (MCP Apps and HTTP).
// They mirror the JSON the Python backend returns (src/stata_apps/event_study.py, jobs.py).

export type Endpoints = "bin" | "trim";
export type SampleMode = "dynamic" | "fixed";
export type Severity = "info" | "caution" | "error";

export interface Roles {
  outcome: string;
  id: string;
  time: string;
  first_treat: string;
  treat: string | null;
}

/** Everything that requires re-running Stata. */
export interface Spec {
  controls: string[];
  absorb: string[];
  cluster: string[];
  lead_min: number;
  lag_max: number;
  base: number;
  endpoints: Endpoints;
  sampleMode: SampleMode;
  allowUnderidentified: boolean;
}

/** Everything that is display-only (never re-runs Stata). */
export interface Display {
  level: number; // confidence level in percent
  rangeMin: number;
  rangeMax: number;
  palette: "blue" | "green" | "mono";
  showBaseline: boolean;
}

export interface Bookkeeping {
  panel_id: string;
  req_version: number;
  session_id: string;
  epoch: number;
}

export interface EstimateRequest extends Bookkeeping {
  roles: Roles;
  spec: Spec;
  /** Which opened lab sent it (a re-mounted panel restores its last spec by this id). */
  open_id?: string | null;
}

export interface Warning {
  code: string;
  severity: Severity;
  en: string;
  zh: string;
  detail?: unknown;
}

export interface Coef {
  rel_time: number;
  var: string;
  definition: string;
  coef: number | null;
  se: number | null;
  ci_low: number | null;
  ci_high: number | null;
  omitted: boolean;
  omitted_reason?: "no_obs" | "collinear";
  binned: boolean;
  n_obs_in_sample: number;
  withheld?: boolean;
}

export interface Inference {
  dist: string;
  df_r: number | null;
  level: number;
  t_crit: number;
  vce: string;
  vcetype: string;
  clustvar: string;
  N_clust: number | null;
}

export interface PretrendTest {
  F: number | null;
  p: number | null;
  df: number | null;
  df_r: number | null;
  rel_times: number[];
  significant: boolean;
}

export interface Remedy {
  code: string;
  en: string;
  zh: string;
}

export interface SampleInfo {
  key: string;
  n: number;
  hash: string;
  token: string | null;
  compare: Record<string, { available: boolean; same?: boolean; n_ref?: number; only_here?: number; only_ref?: number }>;
}

export interface FitResult {
  label: string | null;
  command: string;
  spec: {
    controls: string[];
    absorb: string[];
    cluster: string[];
    lead_min: number;
    lag_max: number;
    base: number;
    endpoints: Endpoints;
    [k: string]: unknown;
  };
  coefficients: Coef[];
  N: number;
  N_clust: number | null;
  num_singletons: number | null;
  df_r: number | null;
  t_crit: number;
  inference: Inference;
  omitted_periods: number[];
  omitted_reasons: Record<string, string>;
  identification: { status: string; extra_normalized_periods: number[]; remedies?: Remedy[] };
  pretrend_test: PretrendTest | null;
  pretrend_status: "significant" | "not_significant" | "unavailable";
  pretrend_unavailable_reason: { code: string; en: string; zh: string } | null;
  warnings: Warning[];
  plot_allowed: boolean;
  withheld: boolean;
  exploratory?: boolean;
  sample?: SampleInfo;
  n_trimmed: number;
}

export interface FixedResult {
  sample_mode: "fixed";
  achieved: boolean;
  status_text: string;
  candidate_N: number;
  final_common_N: number;
  iterations: unknown[];
  specs: FitResult[];
  warnings: Warning[];
  sample?: SampleInfo;
  sample_differences: { dynamic_N: Record<string, number> };
}

export type JobState = "queued" | "running" | "done" | "error" | "stale" | "superseded" | "session_reset" | "unknown";

export interface SessionState {
  session_id: string | null;
  epoch: number;
  worker_alive: boolean;
  /** "stata" (live) or "mock" (recorded snapshots, no Stata). */
  engine?: "stata" | "mock";
}

export interface JobStatus extends SessionState {
  job_id: string;
  kind?: "estimate" | "fixed";
  state: JobState;
  req_version?: number;
  spec?: Record<string, unknown>;
  superseded_by?: string | null;
  history_seq?: number | null;
  error?: { kind: string; message: string; [k: string]: unknown };
  result?: FitResult | FixedResult;
  run_ms?: number | null;
}

export interface SubmitAck extends SessionState {
  job_id: string;
  state: JobState;
}

export interface HistoryEntry {
  seq: number;
  epoch: number | null;
  job_id: string;
  kind: string;
  at: string;
  spec: Record<string, unknown>;
  N: number | null;
  N_clust: number | null;
  pretrend_p: number | null;
  identification: string | null;
  withheld: boolean | null;
  roles?: Roles;
  open_id?: string | null;
  allow_underidentified?: boolean;
}

export interface Baseline {
  job_id: string;
  epoch: number | null;
  spec: Record<string, unknown>;
  result: FitResult;
  pinned_at: string;
  entry: HistoryEntry | null;
}

export interface OpenConfig extends SessionState {
  roles: Roles;
  frame: string;
  N: number;
  unit_time_unique: boolean;
  control_candidates: string[];
  control_candidates_auto: boolean;
  fe_candidates: string[];
  cluster_candidates: string[];
  panel: { n_units_never_treated: number; n_units_treated: number; cohorts: number[]; rel_range: number[] | null };
  warnings: Warning[];
  defaults: { lead_min: number; lag_max: number; base: number; endpoints: Endpoints; level: number; absorb: string[]; cluster: string[] };
  open_id?: string;
  mock?: MockInfo | null;
}

export interface MockDataset {
  name: string;
  title_zh: string;
  title_en: string;
  csv: string;
  description_zh: string;
  n_estimates: number;
  n_fixed: number;
}

export interface MockInfo {
  notice_zh: string;
  notice_en: string;
  dataset: string;
  title_zh: string;
  csv: string;
  recorded_with: { stata_version: string; stata_apps: string; reghdfe: string | null };
  recorded_at: string;
  datasets: MockDataset[];
  /** Recorded specifications (no numbers); the panel offers only these. */
  recorded?: RecordedGrid;
}

/** The part of a specification that selects a recorded Mock result. */
export type RecSpec = Pick<Spec, "controls" | "absorb" | "cluster" | "lead_min" | "lag_max" | "base" | "endpoints">;

export interface RecordedGrid {
  specs: RecSpec[];
  /** Fixed sample: recorded (baseline, current) pairs. */
  fixed: [RecSpec, RecSpec][];
}

export interface HistoryResponse extends SessionState {
  history: HistoryEntry[];
  baseline: Baseline | null;
  open_config: OpenConfig | null;
  counters: Record<string, number>;
}

/** es_export_do result (do-file export). */
export interface ExportResult {
  status: string;
  job_id: string;
  kind: "estimate" | "fixed";
  code: string;
  path: string | null;
  written: boolean;
  snapshot_path: string | null;
  data_source: { kind: "snapshot" | "file" | "placeholder"; path?: string; why?: string; hint?: string | null };
  same_data: boolean;
  suggested_path: string;
  notes: string[];
  /** export dialog: starting folder (last export folder, else the project folder guess), name without extension */
  default_dir?: string | null;
  suggested_name?: string;
  /** a snapshot of the used variables is needed for an exact rerun (data not an unchanged .dta) */
  snapshot_needed?: boolean;
  snapshot_vars?: number;
  snapshot_N?: number | null;
}

/** es_figure arguments (publication figure). */
export interface FigureArgs {
  jobId: string;
  format: "svg" | "png" | "pdf";
  path?: string;
  write?: boolean;
  overwrite?: boolean;
  /** svg: the SVG text; png: base64 of the PNG bytes (both drawn by the panel). */
  content?: string;
  /** pdf (drawn by Stata): confidence level, plotted range, size, overlaid baseline. */
  level?: number;
  range?: [number, number];
  size?: "single" | "double";
  baselineJobId?: string | null;
}

export interface FigureResult {
  status: string;
  job_id: string;
  format: "svg" | "png" | "pdf";
  path: string | null;
  written: boolean;
  bytes: number;
  suggested_path: string;
  default_dir?: string | null;
}

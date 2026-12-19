// Kit data protocol: one SpecCommon shared by Table Kit and Chart Kit; the panel dispatches on
// `kind`. Every number in a spec was computed by Stata (backend recipes); formatting is a separate, serialisable
// TableView, so a component is a pure function (spec, view, lang) -> table (ready for an OpenUI registry later).

export interface Txt { en: string; zh: string }
export interface KitWarning { code: string; en: string; zh: string }

export interface Provenance {
  session_id: string | null;
  epoch: number | null;
  stata_version?: string | null;
  data: { file?: string | null; datasignature?: string | null; changed?: boolean | null; frame?: string | null; N?: number | null };
  commands: string[];
  source: string;
  sample: { rule: "e(sample)" | "listwise" | "pairwise" | "per-variable"; if?: string | null; n: number | null; n_range?: [number, number] | null };
}

interface SampleCheck {
  audit?: { en: string; zh: string };
  n_esample: (number | null)[];
  same: (boolean | null)[][];
  common: number | null;
}

export interface SpecCommon {
  sample_check?: SampleCheck;
  spec_version: 1;
  id: string;
  kind: string;
  recipe?: string;
  results_id?: string;
  title?: Txt | null;
  subtitle?: Txt | null;
  notes: Txt[];
  warnings: KitWarning[];
  provenance: Provenance;
  args?: Record<string, unknown>;
}

// ------------------------------------------------------------------------- tables ----
export interface Num { v: number | null; p?: number | null; n?: number | null }
export interface Est {
  b: number | null; se: number | null; stat: number | null; p: number | null; ll: number | null; ul: number | null;
  df: number | null; dist: "t" | "z"; omitted?: "collinear" | "base" | "empty" | null; source?: string;
  eb?: number | null; ese?: number | null; ell?: number | null; eul?: number | null;
}

export interface GridSpec extends SpecCommon {
  kind: "table.grid";
  columns: { key: string; stat?: string; label: Txt; fmt: "int" | "dec" | "pct" | "text"; group?: string | null }[];
  col_groups?: { key: string; label: Txt }[] | null;
  row_groups?: { key: string; label: Txt }[] | null;
  rows: { key: string; label: Txt; var?: string; group?: string; cells: Record<string, number | null> }[];
  by?: { name: string; label: string } | null;
}

export interface MatrixSpec extends SpecCommon {
  kind: "table.matrix";
  method?: "pearson" | "spearman" | "matrix";
  sample?: "pairwise" | "listwise";
  correction?: "none" | "bonferroni" | "sidak";
  vars: { key: string; label: Txt }[];
  cols?: { key: string; label: Txt }[];
  symmetric: boolean;
  cells: Num[][];
  scale: { type: "diverging" | "sequential"; domain: [number, number] };
}

export interface ModelMeta {
  key: string; label: Txt; estimates_name: string; cmd: string; cmdline: string; title?: string;
  depvar: { name: string; label: Txt };
  vce: { vce: string; vcetype: string; clustvar?: string[] | null; n_clust?: number | null };
  se_desc: Txt; dist: "t" | "z"; df_r?: number | null; weight?: string | null; inference: string; replay_ok: boolean;
  tested: boolean; eform?: string | null; eform_default?: boolean; eqs: string[]; N?: number | null; group?: string | null;
  xtset?: string | null;
}

export interface ModelsSpec extends SpecCommon {
  kind: "table.models";
  level: number;
  models: ModelMeta[];
  col_groups?: { key: string; label: Txt }[] | null;
  rows: { key: string; eq: string; term: string; label: Txt; role: "coef" | "cons" | "aux"; fe_of?: string | null;
          est: Record<string, Est | null> }[];
  eq_labels?: Record<string, Txt>;
  indicators: { key: string; label: Txt; values: Record<string, boolean | null>; source: string }[];
  stats: { key: string; stat: string; label: Txt; values: Record<string, number | null>; fmt: "int" | "dec" }[];
  tests?: unknown[];
  rerun_code?: string | null;
  default_stats?: string[];
  eform_available?: boolean;
  eform_default?: boolean;
}

export type TableSpec = GridSpec | MatrixSpec | ModelsSpec;

// -------------------------------------------------------------------------- charts ----
// ChartSpec: built only by the backend from Stata's numbers. A component is a pure
// function (spec, view, lang) -> chart; the view never changes a number.
export type XY = [number, number | null];
export interface RefLine { v: number; role: string; label?: Txt }
export type Layer =
  | { type: "line"; id: string; role: "data" | "fit" | "normal"; style: number; label: Txt; pts: XY[]; markers?: boolean; thin?: boolean; step?: "end" }
  // band: x, lo, hi (null = missing: the band breaks there, never bridged); role data (a band from data columns),
  // fit_ci / ci (an interval), area (a stacked layer, lo = top of the layer below); step = stairstep edges
  | { type: "band"; id: string; role: "fit_ci" | "data" | "ci" | "area"; style: number; label: Txt; pts: [number, number | null, number | null][]; step?: boolean; v?: (number | null)[] }
  | { type: "rect"; id: string; role: "data"; style: number; label: Txt; bars: { mid: number; y: number; x0: number; x1: number }[] }
  | { type: "bar"; id: string; role: "data"; style: number; label: Txt; bars: { cat: string; y: number | null; lo?: number | null; hi?: number | null; n?: number | null }[] }
  | { type: "scatter"; id: string; role: "data"; style: number; label: Txt; pts: XY[]; n?: number | null }
  | { type: "spike"; id: string; role: "data"; style: number; label: Txt; pts: XY[]; base: number };

export interface FitInfo {
  method: "linear" | "quadratic" | "spline" | "lpoly" | "lowess"; label: Txt; n: number | null; level: number | null;
  params: Record<string, unknown>; r2?: number | null; results_id: string; note: Txt;
  turning_point?: { b: number; se: number; ll: number; ul: number; p: number; in_range: boolean; x_range: [number, number] } | null;
  turning_point_error?: string | null;
}
export interface Sampling { shown: number; total: number; method: "random"; seed: number }

export interface XYSpec extends SpecCommon {
  kind: "chart.xy";
  recipe: "line" | "scatter" | "bar" | "histogram" | "density" | "band" | "area" | "spike" | "step";
  source?: "data" | "km";
  level?: number;
  x: { type: "value" | "category"; title: Txt; categories?: { key: string; label: Txt }[] | null; format?: string | null };
  y: { title: Txt };
  layers: Layer[];
  ref: { x: RefLine[]; y: RefLine[] };
  sampling: Sampling | null;
  fit: FitInfo | null;
  facts?: Record<string, unknown>;
}

export interface PointIntervalSpec extends SpecCommon {
  kind: "chart.point_interval";
  recipe: "point_interval";
  source: "data" | "estimates";
  level: number;
  categories: { key: string; label: Txt }[];
  series: { key: string; label: Txt; style: number; pts: { cat: string; b: number | null; lo: number | null; hi: number | null; n?: number | null; se?: number | null; p?: number | null }[] }[];
  value_title: Txt;
  ref: number | null;
  orientation: "h" | "v";
  models?: { key: string; estimates_name: string; cmd: string; cmdline: string; N?: number | null }[];
  rerun_code?: string | null;
}

/** Box plots (B batch): one box per group or variable; every number from Stata (summarize, detail; graph box rules). */
export interface BoxSpec extends SpecCommon {
  kind: "chart.box";
  recipe: "box";
  orientation: "h" | "v";
  value_title: Txt;
  group_title: Txt;
  groups: { key: string; label: Txt; n: number; q1: number; median: number; q3: number; mean: number; lav: number; uav: number; outside: number[] }[];
}

/** Heatmap (B batch): Table Kit's heat scale (warm brown - grey - indigo-violet); colour shows size and sign only. */
export interface HeatmapSpec extends SpecCommon {
  kind: "chart.heatmap";
  recipe: "heatmap";
  source: "correlation" | "table";
  stat: string;
  rows: { key: string; label: Txt }[];
  cols: { key: string; label: Txt }[];
  cells: (number | null)[][];
  ns: number[][] | null;
  scale: { type: "diverging" | "sequential"; domain: [number, number] };
  fmt: "r2" | "int" | "pct" | "num";
  value_title: Txt; row_title: Txt; col_title: Txt;
}

export interface PieSpec extends SpecCommon {
  kind: "chart.pie";
  recipe: "pie";
  slices: { key: string; label: Txt; v: number; n: number; pct: number }[];
  total: number;
  value_title: Txt;
  group_title: Txt;
}

/** Small multiples (B batch): the same A-batch chart per group (shared axes) or a scatter matrix (lower triangle). */
export interface FacetSpec extends SpecCommon {
  kind: "chart.facet";
  recipe: "facet";
  of: "scatter" | "line" | "histogram" | "density" | "matrix";
  by: { var: string; label: Txt } | null;
  layout: "wrap" | "matrix";
  /** note: shown on the panel (e.g. "too few observations; not fitted": that panel is drawn without its curve) */
  panels: { key: string; label: Txt; row?: number | null; col?: number | null; spec: XYSpec; note?: Txt | null }[];
  vars?: { key: string; label: Txt }[] | null;
  cols: number;
  shared: { x: boolean; y: boolean };
  common_bins?: { width: number; start: number; bins: number } | null;
}

/** The 16th chart type, node-and-edge diagrams: mediation / SEM paths (estimates + intervals on the edges, from the
 *  same ResultSet as tables) and networks (degrees by Stata). Positions are a deterministic layout from the backend
 *  (normalised 0..1, y downwards), shared by the panel, the paper SVG and the Stata PDF. */
export interface NodeEdgeSpec extends SpecCommon {
  kind: "chart.node_edge";
  recipe: "mediation" | "path" | "network";
  nodes: { id: string; label: Txt; var?: string; shape: "observed" | "latent" | "error"; role?: string | null; pos: { x: number; y: number };
           group?: string | null; stats?: { degree: number; in: number | null; out: number | null; strength: number } | null; error_var?: Partial<Est> | null }[];
  edges: { id: string; from: string; to: string; kind: "path" | "covariance" | "link"; est?: Partial<Est> | null; label?: Txt | null;
           constrained?: boolean; bend?: boolean; weight?: number; k?: number; error?: boolean;
           /** a measurement loading (latent -> item): the label shows the estimate only */
           measure?: boolean }[];
  layout: "lr" | "tb" | "circle" | "manual" | "force";
  directed: boolean;
  effects: { key: string; label: Txt; est: Partial<Est>; source: string }[];
  level: number | null;
  standardized: boolean;
  weighted?: boolean;
  model?: { cmd: string; cmdline: string; N: number | null; estimates_name?: string } | null;
  results_id?: string;
}

export type ChartSpec = XYSpec | PointIntervalSpec | BoxSpec | HeatmapSpec | PieSpec | FacetSpec | NodeEdgeSpec;

/** Graph Viewer: a graph drawn by Stata itself, shown as is (no numbers, nothing redrawn). */
export interface GraphSpec extends SpecCommon {
  kind: "graph.native";
  name: string | null;       // null: no graph in memory yet
  graphs: string[];
  current: string | null;
}
export type KitSpec = TableSpec | ChartSpec | GraphSpec;

export const isTable = (s: KitSpec): s is TableSpec => s.kind.startsWith("table.");
export const isGraph = (s: KitSpec): s is GraphSpec => s.kind === "graph.native";
export const isChart = (s: KitSpec): s is ChartSpec => s.kind.startsWith("chart.");

/** View options of a chart (no Stata call when they change). */
export interface ChartView {
  orientation: "h" | "v";      // point_interval
  show_ci: boolean;            // bands / intervals
  show_data: boolean;          // data layer under a fitted curve
  size: "single" | "double";   // paper figure width (3.5 in / 7 in)
  step: boolean;               // band from data columns: stairstep edges
  outline: boolean;            // bands: edges only (no fill)
}
export const defaultChartView = (spec?: KitSpec | null, v: Partial<ChartView> = {}): ChartView => ({
  orientation: spec && spec.kind === "chart.point_interval" ? (spec as PointIntervalSpec).orientation : spec && spec.kind === "chart.box" ? "v" : "h",
  show_ci: true, show_data: true, size: "single", step: false, outline: false, ...v,
});

// --------------------------------------------------------------------------- views ----
export interface Stars { on: boolean; thresholds: number[]; symbols: string[] }
export interface TableView {
  mode: "browse" | "paper";
  decimals: number;
  stars: Stars;
  paren: "se" | "t" | "p" | "ci" | "none";
  order: string[] | null;
  rename: Record<string, string>;
  hidden: string[];
  triangle: "lower" | "upper" | "full";
  matrix_view: "table" | "heatmap";
  show_p: boolean;
  show_n: boolean;
  audit_note?: boolean;
  focus_row: string | null;
  table_number: string | null;
  eform: boolean | null;
  stats: string[] | null;
  collapse_fe: boolean;
  show_omitted: boolean;
  col_head: "names" | "numbers";
}

// -------------------------------------------------------------------------- layout ----
export interface XNum { v: number; d: number; pre: string; suf: string }
export interface Cell { t: string; a: "l" | "c" | "r"; span?: number; x?: XNum; h?: number; tip?: string }
export interface BodyRow { key: string; kind: "coef" | "paren" | "group" | "indicator" | "stat" | "data" | "matrix" | "matrix_p" | "matrix_n";
  cells: Cell[]; focus: boolean; sep: boolean }
export interface TableLayout {
  kind: string; title: string | null; subtitle: string | null; caption: string | null; ncols: number;
  align: ("l" | "c" | "r")[]; head: Cell[][]; cmid: { r: number; c0: number; c1: number }[]; body: BodyRow[];
  notes: string[]; warnings: string[]; mode: "browse" | "paper";
}

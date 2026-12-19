// Formatting engine: layout(spec, view, lang) -> TableLayout (pure). Twin of src/stata_apps/kit/layout.py: the
// panel renders with this copy, every export is made by the Python copy from the same spec + view; both run the
// golden cases in tests/golden/kit_layout.json (layout.test.ts / tests/test_kit_layout.py), so they agree to the
// character. Rules: rounding on the shortest decimal representation of the double, half away from zero; a value
// that rounds to zero has no sign; true minus U+2212; stars when p < threshold (strict); integers grouped.
import type { BodyRow, Cell, GridSpec, MatrixSpec, ModelMeta, ModelsSpec, TableLayout, TableSpec, TableView, Txt, XNum } from "./types";

export const MINUS = "−";
export const DASH = "—";
type Lang = "en" | "zh";

export const DEFAULT_VIEW: TableView = {
  mode: "browse", decimals: 3,
  stars: { on: true, thresholds: [0.1, 0.05, 0.01], symbols: ["*", "**", "***"] },
  paren: "se", order: null, rename: {}, hidden: [], triangle: "lower", matrix_view: "table",
  audit_note: false, show_p: false, show_n: false, focus_row: null, table_number: null, eform: null, stats: null,
  collapse_fe: true, show_omitted: false, col_head: "names",
};

const L = {
  en: { variables: "Variables", variable: "Variable", yes: "Yes", no: "No", dep: "Dependent variable",
        se: (d: string) => `${d} in parentheses.`, t: "t statistics in parentheses.", z: "z statistics in parentheses.",
        tz: "t / z statistics in parentheses.", p: "p-values in parentheses.",
        ci: (l: string) => `${l}% confidence intervals in brackets.`, stars: (s: string) => `${s}.`,
        table: (n: string, t: string) => `Table ${n}. ${t}`, col: (i: number, d: string) => `Column (${i}): ${d}`,
        eform: (k: string) => `Exponentiated coefficients (${k}).`, pn: "p-values in parentheses", nn: "N in brackets", and: "; " },
  zh: { variables: "变量", variable: "变量", yes: "是", no: "否", dep: "被解释变量",
        se: (d: string) => `括号内为${d}。`, t: "括号内为 t 统计量。", z: "括号内为 z 统计量。", tz: "括号内为 t / z 统计量。",
        p: "括号内为 p 值。", ci: (l: string) => `方括号内为 ${l}% 置信区间。`, stars: (s: string) => `${s}。`,
        table: (n: string, t: string) => `表 ${n} ${t}`, col: (i: number, d: string) => `第 (${i}) 列：${d}`,
        eform: (k: string) => `系数为指数形式（${k}）。`, pn: "圆括号内为 p 值", nn: "方括号内为观测数", and: "；" },
};

// ------------------------------------------------------------------------- numbers ----
/** Shortest round-trip decimal of v: (digits, point) with v = 0.d1d2... × 10^point. */
function digitsOf(v: number): { digits: string; point: number } {
  let s = String(Math.abs(v)).toLowerCase();
  let exp = 0;
  if (s.includes("e")) {
    const [m, e] = s.split("e");
    s = m;
    exp = parseInt(e, 10);
  }
  const [ip, fp = ""] = s.split(".");
  const all = ip + fp;
  const stripped = all.replace(/^0+/, "");
  if (!stripped) return { digits: "0", point: 1 };
  const lead = all.length - stripped.length;
  return { digits: stripped.replace(/0+$/, "") || "0", point: ip.length - lead + exp };
}

/** |v| rounded to d decimals (half away from zero), as a digit string. */
export function roundStr(v: number, d: number): string {
  const { digits, point } = digitsOf(v);
  if (digits === "0") return "0" + (d > 0 ? "." + "0".repeat(d) : "");
  const keep = point + d;
  let n: bigint;
  if (keep < 0) n = 0n;
  else {
    const head = keep <= digits.length ? digits.slice(0, keep) : digits + "0".repeat(keep - digits.length);
    const nxt = keep < digits.length ? digits[keep] : "0";
    n = BigInt(head || "0") + (nxt >= "5" ? 1n : 0n);
  }
  const s = n.toString().padStart(d + 1, "0");
  return d > 0 ? `${s.slice(0, -d)}.${s.slice(-d)}` : s;
}

export function fmtNum(v: number | null | undefined, d: number, group = false): string {
  if (v == null) return "";
  let s = roundStr(v, d);
  if (group) {
    const [ip, fp] = s.split(".");
    s = ip.replace(/\B(?=(\d{3})+$)/g, ",") + (fp ? "." + fp : "");
  }
  const zero = !/[1-9]/.test(s);
  return v < 0 && !zero ? MINUS + s : s;
}

export function starsOf(p: number | null | undefined, st: TableView["stars"]): string {
  if (p == null || !st.on) return "";
  const th = [...(st.thresholds ?? [])].sort((a, b) => b - a);
  const sy = st.symbols?.length ? st.symbols : ["*", "**", "***"];
  const n = th.filter((t) => p < t).length;
  return n ? sy[Math.min(n, sy.length) - 1] : "";
}

function thr(t: number): string {
  let s = t.toFixed(3).replace(/0+$/, "");
  if (s.endsWith(".") || (s.split(".")[1] ?? "").length < 2) s += "0";
  return s;
}

export function starsNote(st: TableView["stars"], lang: Lang): string | null {
  if (!st.on) return null;
  const th = [...(st.thresholds ?? [])].sort((a, b) => b - a);
  const sy = st.symbols?.length ? st.symbols : ["*", "**", "***"];
  return L[lang].stars(th.map((t, i) => `${sy[Math.min(i, sy.length - 1)]} p < ${thr(t)}`).join(", "));
}

export function pick(o: Txt | null | undefined, lang: Lang): string {
  if (!o) return "";
  return (o as any)[lang] || o.en || o.zh || "";
}

export function mergeView(kind: string, view?: Partial<TableView> | null): TableView {
  const v: TableView = JSON.parse(JSON.stringify(DEFAULT_VIEW));
  if (kind === "table.matrix") v.stars.on = false;
  for (const [k, val] of Object.entries(view ?? {})) {
    if (k === "stars" && val && typeof val === "object") {
      for (const [kk, vv] of Object.entries(val)) if (vv != null) (v.stars as any)[kk] = vv;
    } else if (k in v && val != null) (v as any)[k] = val;
  }
  const d = v.decimals as unknown;
  v.decimals = typeof d === "number" ? Math.max(0, Math.min(6, Math.trunc(d))) : 3;
  return v;
}

function cell(t: string, a: Cell["a"] = "c", kw: Partial<Cell> = {}): Cell {
  const c: Cell = { t, a };
  for (const [k, val] of Object.entries(kw)) if (val != null) (c as any)[k] = val;
  return c;
}
const xnum = (v: number | null | undefined, d: number, pre = "", suf = ""): XNum | undefined =>
  v == null ? undefined : { v, d, pre, suf };

function ordered(keys: string[], view: TableView): string[] {
  const order = view.order ?? [];
  const hidden = new Set(view.hidden ?? []);
  const first = order.filter((k) => keys.includes(k));
  const rest = keys.filter((k) => !first.includes(k));
  return [...first, ...rest].filter((k) => !hidden.has(k));
}

const label = (key: string, lab: Txt | null | undefined, view: TableView, lang: Lang) => view.rename?.[key] || pick(lab, lang);

function caption(spec: TableSpec, view: TableView, lang: Lang): string | null {
  const title = pick(spec.title, lang);
  if (view.mode === "paper" && view.table_number) return L[lang].table(view.table_number, title);
  return title || null;
}

// ---------------------------------------------------------------------------- grid ----
function layoutGrid(spec: GridSpec, view: TableView, lang: Lang): TableLayout {
  const d = view.decimals;
  const cols = spec.columns;
  const groups = spec.col_groups ?? [];
  const head: Cell[][] = [];
  const cmid: TableLayout["cmid"] = [];
  if (groups.length) {
    const row: Cell[] = [cell("", "l")];
    let c = 1;
    for (const g of groups) {
      const n = cols.filter((col) => col.group === g.key).length;
      row.push(cell(pick(g.label, lang), "c", { span: n }));
      cmid.push({ r: 0, c0: c, c1: c + n - 1 });
      c += n;
    }
    head.push(row);
  }
  head.push([cell(L[lang].variable, "l"), ...cols.map((col) => cell(pick(col.label, lang), "r"))]);
  const byKey = new Map(spec.rows.map((r) => [r.key, r]));
  const body: BodyRow[] = [];
  for (const key of ordered(spec.rows.map((r) => r.key), view)) {
    const r = byKey.get(key)!;
    const cells: Cell[] = [cell(label(key, r.label, view, lang), "l")];
    for (const col of cols) {
      const v = r.cells[col.key];
      if (col.fmt === "int") cells.push(cell(v != null ? fmtNum(v, 0, true) : DASH, "r", { x: xnum(v, 0) }));
      else cells.push(cell(v != null ? fmtNum(v, d) : DASH, "r", { x: xnum(v, d) }));
    }
    body.push({ key, kind: "data", cells, focus: key === view.focus_row, sep: false });
  }
  const notes = (spec.notes ?? []).map((n) => pick(n, lang));
  return finish(spec, view, lang, head, cmid, body, notes, ["l", ...cols.map(() => "r" as const)]);
}

// -------------------------------------------------------------------------- matrix ----
function layoutMatrix(spec: MatrixSpec, view: TableView, lang: Lang): TableLayout {
  const d = view.decimals;
  const st = view.stars;
  const keys = ordered(spec.vars.map((v) => v.key), view);
  const idx = new Map(spec.vars.map((v, i) => [v.key, i]));
  const labs = new Map(spec.vars.map((v) => [v.key, v.label]));
  const tri = view.triangle || "lower";
  const head: Cell[][] = view.col_head === "numbers"
    ? [[cell("", "l"), ...keys.map((_, j) => cell(`(${j + 1})`, "c"))]]
    : [[cell("", "l"), ...keys.map((kk) => cell(label(kk, labs.get(kk), view, lang), "c"))]];
  const body: BodyRow[] = [];
  keys.forEach((ki, i) => {
    const row: Cell[] = [cell(`${i + 1}. ${label(ki, labs.get(ki), view, lang)}`, "l")];
    const prow: Cell[] = [cell("", "l")];
    const nrow: Cell[] = [cell("", "l")];
    keys.forEach((kj, j) => {
      const blank = (tri === "lower" && j > i) || (tri === "upper" && j < i);
      const c = spec.cells[idx.get(ki)!][idx.get(kj)!];
      if (blank) {
        row.push(cell("", "c")); prow.push(cell("", "c")); nrow.push(cell("", "c"));
        return;
      }
      const v = c.v ?? null, p = c.p ?? null, n = c.n ?? null;
      const s = i !== j ? starsOf(p, st) : "";
      row.push(cell((v != null ? fmtNum(v, d) : DASH) + s, "c", { x: xnum(v, d, "", s), h: v ?? undefined }));
      prow.push(cell(p != null && i !== j ? `(${fmtNum(p, d)})` : "", "c", { x: p != null && i !== j ? xnum(p, d, "(", ")") : undefined }));
      nrow.push(cell(n != null ? `[${fmtNum(n, 0, true)}]` : "", "c", { x: xnum(n, 0, "[", "]") }));
    });
    body.push({ key: ki, kind: "matrix", cells: row, focus: false, sep: false });
    if (view.show_p) body.push({ key: ki + "#p", kind: "matrix_p", cells: prow, focus: false, sep: false });
    if (view.show_n) body.push({ key: ki + "#n", kind: "matrix_n", cells: nrow, focus: false, sep: false });
  });
  const notes = (spec.notes ?? []).map((n) => pick(n, lang));
  const extra: string[] = [];
  if (view.show_p) extra.push(L[lang].pn);
  if (view.show_n) extra.push(L[lang].nn);
  if (extra.length) notes.push(extra.join(L[lang].and) + (lang === "en" ? "." : "。"));
  const sn = starsNote(st, lang);
  if (sn) notes.push(sn);
  return finish(spec, view, lang, head, [], body, notes, ["l", ...keys.map(() => "c" as const)]);
}

// -------------------------------------------------------------------------- models ----
export function eformOn(m: ModelMeta, view: TableView): boolean {
  if (!m.eform) return false;
  return view.eform == null ? !!m.eform_default : !!view.eform;
}

function firstCoef(spec: ModelsSpec): string | null {
  for (const r of spec.rows) {
    if (r.role === "coef" && !r.fe_of && Object.values(r.est).some((e) => e && !e.omitted)) return r.key;
  }
  return null;
}

function layoutModels(spec: ModelsSpec, view: TableView, lang: Lang): TableLayout {
  const d = view.decimals;
  const st = view.stars;
  const paren = view.paren || "se";
  const models = spec.models;
  const ef = new Map(models.map((m) => [m.key, eformOn(m, view)]));
  const head: Cell[][] = [];
  const cmid: TableLayout["cmid"] = [];
  const groups = spec.col_groups ?? [];
  if (groups.length) {
    const row: Cell[] = [cell("", "l")];
    let c = 1;
    for (const g of groups) {
      const n = models.filter((m) => m.group === g.key).length;
      if (n) {
        row.push(cell(pick(g.label, lang), "c", { span: n }));
        cmid.push({ r: head.length, c0: c, c1: c + n - 1 });
        c += n;
      }
    }
    head.push(row);
  }
  head.push([cell(L[lang].variables, "l"), ...models.map((_, i) => cell(`(${i + 1})`, "c"))]);
  head.push([cell("", "l"), ...models.map((m) => cell(label(m.key, m.label, view, lang), "c"))]);
  if (!spec.subtitle) head.push([cell(L[lang].dep, "l"), ...models.map((m) => cell(pick(m.depvar.label, lang), "c"))]);
  const byKey = new Map(spec.rows.map((r) => [r.key, r]));
  const visible: string[] = [];
  for (const r of spec.rows) {
    const present = models.map((m) => r.est[m.key]).filter((e) => !!e);
    if (!view.show_omitted && present.length && present.every((e) => e!.omitted)) continue;
    if ((view.collapse_fe ?? true) && r.fe_of) continue;
    visible.push(r.key);
  }
  const body: BodyRow[] = [];
  const eqLabels = spec.eq_labels ?? {};
  const focusKey = view.focus_row != null ? view.focus_row : firstCoef(spec);
  let curEq: string | null = null;
  for (const key of ordered(visible, view)) {
    const r = byKey.get(key)!;
    if (r.eq !== curEq && r.eq) {
      body.push({ key: "eq:" + r.eq, kind: "group", cells: [cell(pick(eqLabels[r.eq], lang) || r.eq, "l"), ...models.map(() => cell("", "c"))],
        focus: false, sep: false });
    }
    curEq = r.eq;
    const cells: Cell[] = [cell(label(key, r.label, view, lang), "l")];
    const pcells: Cell[] = [cell("", "l")];
    for (const m of models) {
      const e = r.est[m.key];
      if (!e) { cells.push(cell(DASH, "c")); pcells.push(cell("", "c")); continue; }
      if (e.omitted) { cells.push(cell(DASH, "c", { tip: e.omitted })); pcells.push(cell("", "c")); continue; }
      const on = ef.get(m.key) && e.eb != null;
      const b = on ? e.eb! : e.b, se = on ? e.ese ?? null : e.se, ll = on ? e.ell ?? null : e.ll, ul = on ? e.eul ?? null : e.ul;
      const s = starsOf(e.p, st);
      cells.push(cell(fmtNum(b, d) + s, "c", { x: xnum(b, d, "", s) }));
      if (paren === "se") pcells.push(cell(se != null ? `(${fmtNum(se, d)})` : "", "c", { x: xnum(se, d, "(", ")") }));
      else if (paren === "t") pcells.push(cell(e.stat != null ? `(${fmtNum(e.stat, d)})` : "", "c", { x: xnum(e.stat, d, "(", ")") }));
      else if (paren === "p") pcells.push(cell(e.p != null ? `(${fmtNum(e.p, d)})` : "", "c", { x: xnum(e.p, d, "(", ")") }));
      else if (paren === "ci") pcells.push(cell(ll != null ? `[${fmtNum(ll, d)}, ${fmtNum(ul, d)}]` : "", "c"));
    }
    const focus = key === focusKey;
    body.push({ key, kind: "coef", cells, focus, sep: false });
    if (paren !== "none") body.push({ key: key + "#paren", kind: "paren", cells: pcells, focus, sep: false });
  }
  let first = true;
  const hidden = new Set(view.hidden ?? []);
  for (const ind of spec.indicators ?? []) {
    if (hidden.has(ind.key)) continue;
    if (ind.source === "factor" && !(view.collapse_fe ?? true)) continue;
    const cells: Cell[] = [cell(label(ind.key, ind.label, view, lang), "l")];
    for (const m of models) {
      const v = ind.values[m.key];
      cells.push(cell(v == null ? "" : v ? L[lang].yes : L[lang].no, "c"));
    }
    body.push({ key: ind.key, kind: "indicator", cells, focus: false, sep: first });
    first = false;
  }
  const show = view.stats ?? (spec.default_stats?.length ? spec.default_stats : ["N"]);
  const statsBy = new Map((spec.stats ?? []).map((s) => [s.stat, s]));
  let firstStat = true;
  for (const sk of show) {
    const s = statsBy.get(sk);
    if (!s) continue;
    const cells: Cell[] = [cell(label(s.key, s.label, view, lang), "l")];
    for (const m of models) {
      const v = s.values[m.key];
      cells.push(s.fmt === "int" ? cell(fmtNum(v, 0, true), "c", { x: xnum(v, 0) }) : cell(fmtNum(v, d), "c", { x: xnum(v, d) }));
    }
    body.push({ key: s.key, kind: "stat", cells, focus: false, sep: firstStat });
    firstStat = false;
  }
  const notes = modelNotes(spec, view, lang, paren, ef);
  if (view.audit_note) {
    const n = spec.sample_check?.common ?? "—";
    const counts = models.map(m => m.vce.n_clust ?? "—").join(" / ");
    notes.push(lang === "zh" ? `共同 N = ${n}，各列聚类数 = ${counts}。${spec.sample_check?.audit?.zh ?? "无法核对估计时的数据版本。"}`
      : `Common N = ${n}. Clusters by column = ${counts}. ${spec.sample_check?.audit?.en ?? "Data at estimation time unverified."}`);
  }
  return finish(spec, view, lang, head, cmid, body, notes, ["l", ...models.map(() => "c" as const)]);
}

const g = (x: number) => (Number.isInteger(x) ? String(x) : String(x));

function modelNotes(spec: ModelsSpec, view: TableView, lang: Lang, paren: string, ef: Map<string, boolean>): string[] {
  const models = spec.models;
  const out: string[] = [];
  if (paren === "se") {
    const descs = models.map((m) => pick(m.se_desc, lang));
    if (new Set(descs).size === 1) {
      const d0 = descs[0];
      out.push(L[lang].se(lang === "en" ? d0[0].toUpperCase() + d0.slice(1) : d0));
    } else {
      const parts = descs.map((dd, i) => L[lang].col(i + 1, dd));
      out.push((lang === "en" ? L.en.se("Standard errors") : "括号内为标准误。") + " " + parts.join(lang === "en" ? "; " : "；") + (lang === "en" ? "." : "。"));
    }
  } else if (paren === "t") {
    const dist = new Set(models.map((m) => m.dist));
    out.push(dist.size === 1 && dist.has("t") ? L[lang].t : dist.size === 1 && dist.has("z") ? L[lang].z : L[lang].tz);
  } else if (paren === "p") out.push(L[lang].p);
  else if (paren === "ci") out.push(L[lang].ci(g(spec.level ?? 95)));
  if ([...ef.values()].some(Boolean)) {
    const kinds = [...new Set(models.filter((m) => ef.get(m.key)).map((m) => m.eform!))].sort();
    out.push(L[lang].eform(kinds.join(", ")));
  }
  const sn = starsNote(view.stars, lang);
  if (sn) out.push(sn);
  out.push(...(spec.notes ?? []).map((n) => pick(n, lang)));
  return out;
}

// -------------------------------------------------------------------------- shared ----
function finish(spec: TableSpec, view: TableView, lang: Lang, head: Cell[][], cmid: TableLayout["cmid"], body: BodyRow[],
  notes: string[], align: TableLayout["align"]): TableLayout {
  return { kind: spec.kind, title: pick(spec.title, lang) || null, subtitle: pick(spec.subtitle, lang) || null,
    caption: caption(spec, view, lang), ncols: align.length, align, head, cmid, body, notes,
    warnings: (spec.warnings ?? []).map((w) => pick(w, lang)), mode: view.mode };
}

export function layout(spec: TableSpec, view?: Partial<TableView> | null, lang: string = "en"): TableLayout {
  const l: Lang = lang === "zh" ? "zh" : "en";
  const v = mergeView(spec.kind, view);
  if (spec.kind === "table.grid") return layoutGrid(spec, v, l);
  if (spec.kind === "table.matrix") return layoutMatrix(spec, v, l);
  if (spec.kind === "table.models") return layoutModels(spec, v, l);
  throw new Error(`not a table spec: ${(spec as any).kind}`);
}

/** Tab-separated text of what is shown (copy and paste into Word / Excel). */
export function toTsv(lay: TableLayout): string {
  const lines: string[] = [];
  for (const hr of lay.head) {
    const cells: string[] = [];
    for (const c of hr) { cells.push(c.t); for (let i = 1; i < (c.span ?? 1); i++) cells.push(""); }
    lines.push(cells.join("\t"));
  }
  for (const r of lay.body) lines.push(r.cells.map((c) => c.t).join("\t"));
  return [lay.caption ?? "", ...lines, ...lay.notes].filter((x, i) => i > 0 || x).join("\n").replaceAll(MINUS, "-");
}

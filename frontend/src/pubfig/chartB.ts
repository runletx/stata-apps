// Publication figures of the Chart Kit B batch (black and white): box plots, heatmaps (seven greys by |value| with
// the number printed in every cell), pie charts (grey fills, labels outside), facets (panels side by side) and
// node-and-edge diagrams (boxes / ovals, the estimate and its interval on each edge). Twin of
// src/stata_apps/kit/chart_export_b.py (Stata PDF): the same fills, the same node sizes and edge geometry.
import { edgeGeom, efmt, edgeLabel, heatText, nodeLabel, type LabelOpts } from "../chartkit/chartB";
import type { BoxSpec, ChartView, FacetSpec, HeatmapSpec, NodeEdgeSpec, PieSpec, Txt, XYSpec } from "../kit/types";
import { axisTitles, categoryAxisY, notes as noteLines, svgOpen, type PlotFrame } from "./svg";
import { esc, FIG_FONTS, FIG_SIZES, niceTicks, r2, type FigLang, type FigSize, type Figure } from "./theme";

const pick = (t: Txt | null | undefined, lang: FigLang) => (t ? t[lang] || t.en : "");
const fmt = (v: number, d: number) => v.toFixed(d).replace("-", "−");
/** Stata gsN as a grey (gs0 black ... gs16 white). */
export const gs = (n: number) => { const v = Math.round((255 * n) / 16).toString(16).padStart(2, "0"); return `#${v}${v}${v}`; };
export const HEAT_GS = [15, 13, 11, 9, 7, 5, 3];
export const PIE_FILLS = ["#000000", gs(8), "#ffffff", gs(13), gs(4), gs(11), gs(6), gs(14), gs(2), gs(10), gs(12), gs(5)];
export const heatLevel = (v: number | null, m: number) => (v == null || !m ? 0 : Math.min(6, Math.floor((Math.abs(v) / m) * 7)));

function frame(size: FigSize, o: { ml: number; mb?: number; xmin: number; xspan: number; yMin: number; yMax: number; notes: number }): PlotFrame {
  const z = FIG_SIZES[size];
  const W = z.w * 72, H = z.h * 72, mt = 6, mr = 8;
  const noteH = o.notes * z.note * 1.3;
  const mb = (o.mb ?? 4 + z.tick + 5 + z.title * 1.15 + 5) + noteH;
  const pw = W - o.ml - mr, ph = H - mt - mb;
  return { z, size, W, H, ml: o.ml, mt, pw, ph, noteH, yMin: o.yMin, yMax: o.yMax,
    X: (v) => r2(o.ml + ((v - o.xmin) / (o.xspan || 1)) * pw), Y: (v) => r2(mt + (1 - (v - o.yMin) / (o.yMax - o.yMin || 1)) * ph) };
}
const note = (spec: { provenance: { sample: { n: number | null } } }) => (spec.provenance.sample.n != null ? `N = ${Math.round(spec.provenance.sample.n).toLocaleString("en-US")}` : "");
const axisLine = `stroke="#000" stroke-width="0.5"`;

// ------------------------------------------------------------------------------- box ----
export function boxFigure(spec: BoxSpec, view: ChartView, lang: FigLang, size: FigSize): Figure {
  const z = FIG_SIZES[size];
  const h = view.orientation === "h";
  const k = spec.groups.length;
  const vals = spec.groups.flatMap((g) => [g.lav, g.uav, ...g.outside]);
  const t = niceTicks(Math.min(...vals), Math.max(...vals));
  const vmin = Math.min(t.ticks[0], ...vals), vmax = Math.max(t.ticks[t.ticks.length - 1], ...vals);
  const labs = spec.groups.map((g) => pick(g.label, lang));
  const nt = note(spec);
  const out: string[] = [];
  let f: PlotFrame;
  if (h) {
    const labW = Math.max(...labs.map((l) => l.length)) * z.tick * (lang === "zh" ? 0.95 : 0.52);
    f = frame(size, { ml: Math.min(labW + 10, z.w * 72 * 0.4), xmin: vmin, xspan: vmax - vmin, yMin: 0.5, yMax: k + 0.5, notes: nt ? 1 : 0 });
  } else {
    const tickW = Math.max(...t.ticks.map((x) => fmt(x, t.decimals).length)) * z.tick * 0.56;
    f = frame(size, { ml: z.title * 1.25 + 4 + tickW + 6, xmin: 0.5, xspan: k, yMin: vmin, yMax: vmax, notes: nt ? 1 : 0 });
  }
  out.push(svgOpen(f, FIG_FONTS[lang]));
  const C = (i: number) => (h ? r2(f.mt + ((i - 0.5) / k) * f.ph) : f.X(i));
  const V = (v: number) => (h ? f.X(v) : f.Y(v));
  const half = Math.min(14, (h ? f.ph : f.pw) / k * 0.25);
  const ln = (a: number, b: number, c: number, d: number, role: string) => `<line data-role="${role}" x1="${a}" y1="${b}" x2="${c}" y2="${d}" stroke="#000" stroke-width="${z.lw}"/>`;
  const seg = (ci: number, v0: number, v1: number, role: string) => (h ? ln(V(v0), ci, V(v1), ci, role) : ln(ci, V(v0), ci, V(v1), role));
  const cap = (ci: number, v: number) => (h ? ln(V(v), r2(ci - half / 2), V(v), r2(ci + half / 2), "cap") : ln(r2(ci - half / 2), V(v), r2(ci + half / 2), V(v), "cap"));
  spec.groups.forEach((g, j) => {
    const ci = C(j + 1);
    out.push(seg(ci, g.lav, g.q1, "whisker"), seg(ci, g.q3, g.uav, "whisker"), cap(ci, g.lav), cap(ci, g.uav));
    const [a, b] = [V(g.q1), V(g.q3)];
    out.push(h ? `<rect data-role="box" x="${Math.min(a, b)}" y="${r2(ci - half)}" width="${r2(Math.abs(b - a))}" height="${r2(2 * half)}" fill="#ffffff" stroke="#000" stroke-width="${z.lw}"/>`
      : `<rect data-role="box" x="${r2(ci - half)}" y="${Math.min(a, b)}" width="${r2(2 * half)}" height="${r2(Math.abs(b - a))}" fill="#ffffff" stroke="#000" stroke-width="${z.lw}"/>`);
    out.push(h ? ln(V(g.median), r2(ci - half), V(g.median), r2(ci + half), "median") : ln(r2(ci - half), V(g.median), r2(ci + half), V(g.median), "median"));
    for (const o of g.outside) out.push(`<circle data-role="outside" cx="${h ? V(o) : ci}" cy="${h ? ci : V(o)}" r="${r2(z.ms * 0.3)}" fill="#ffffff" stroke="#000" stroke-width="${z.lw * 0.8}"/>`);
  });
  const vt = pick(spec.value_title, lang);
  if (h) {
    out.push(`<line x1="${r2(f.ml)}" x2="${r2(f.ml)}" y1="${r2(f.mt)}" y2="${r2(f.mt + f.ph)}" ${axisLine}/>`);
    out.push(...categoryAxisY(f, labs.map((l, i) => ({ y: C(i + 1), label: l }))));
    out.push(...xBottom(f, t.ticks.map((x) => ({ x: f.X(x), label: fmt(x, t.decimals) }))), ...axisTitles(f, vt, ""));
  } else {
    out.push(...yLeft(f, t.ticks.map((y) => ({ y: f.Y(y), label: fmt(y, t.decimals) }))), ...xBottom(f, labs.map((l, i) => ({ x: C(i + 1), label: l }))));
    out.push(...axisTitles(f, pick(spec.group_title, lang), vt));
  }
  if (nt) out.push(...noteLines(f, [nt]));
  out.push("</svg>");
  return { svg: out.join("\n"), widthIn: z.w, heightIn: z.h };
}
function yLeft(f: PlotFrame, ticks: { y: number; label: string }[]): string[] {
  const out = [`<line x1="${r2(f.ml)}" x2="${r2(f.ml)}" y1="${r2(f.mt)}" y2="${r2(f.mt + f.ph)}" ${axisLine}/>`];
  for (const t of ticks) out.push(`<line x1="${r2(f.ml - 3)}" x2="${r2(f.ml)}" y1="${t.y}" y2="${t.y}" ${axisLine}/>`,
    `<text x="${r2(f.ml - 4.5)}" y="${t.y}" font-size="${f.z.tick}" text-anchor="end" dominant-baseline="central">${esc(t.label)}</text>`);
  return out;
}
function xBottom(f: PlotFrame, ticks: { x: number; label: string }[]): string[] {
  const y0 = r2(f.mt + f.ph);
  const out = [`<line x1="${r2(f.ml)}" x2="${r2(f.ml + f.pw)}" y1="${y0}" y2="${y0}" ${axisLine}/>`];
  for (const t of ticks) out.push(`<line x1="${t.x}" x2="${t.x}" y1="${y0}" y2="${r2(y0 + 3)}" ${axisLine}/>`,
    `<text x="${t.x}" y="${r2(y0 + 4 + f.z.tick)}" font-size="${f.z.tick}" text-anchor="middle">${esc(t.label)}</text>`);
  return out;
}

// --------------------------------------------------------------------------- heatmap ----
export function heatmapFigure(spec: HeatmapSpec, _view: ChartView, lang: FigLang, size: FigSize): Figure {
  const z = FIG_SIZES[size];
  const R = spec.rows.length, C = spec.cols.length;
  const flat = spec.cells.flat().filter((v): v is number => v != null);
  const m = spec.scale.type === "sequential" ? Math.max(...flat.map(Math.abs), 0) : Math.max(Math.abs(spec.scale.domain[0]), Math.abs(spec.scale.domain[1]));
  const labW = Math.max(...spec.rows.map((r) => pick(r.label, lang).length)) * z.tick * (lang === "zh" ? 0.95 : 0.52);
  const nt = note(spec);
  const f = frame(size, { ml: Math.min(labW + 12 + z.title * 1.3, z.w * 72 * 0.4), xmin: 0.5, xspan: C, yMin: 0.5, yMax: R + 0.5, notes: nt ? 1 : 0 });
  const out = [svgOpen(f, FIG_FONTS[lang])];
  const cw = f.pw / C, ch = f.ph / R;
  const fs = Math.min(z.tick * 0.85, cw / 4.2, ch * 0.6);
  spec.cells.forEach((row, i) => row.forEach((v, j) => {
    if (v == null) return;
    const lv = heatLevel(v, m);
    const x = r2(f.ml + j * cw), y = r2(f.mt + i * ch);
    out.push(`<rect data-role="cell" data-level="${lv}" x="${x}" y="${y}" width="${r2(cw)}" height="${r2(ch)}" fill="${gs(HEAT_GS[lv])}" stroke="#ffffff" stroke-width="0.6"/>`,
      `<text data-role="cell-text" x="${r2(x + cw / 2)}" y="${r2(y + ch / 2)}" font-size="${r2(fs)}" text-anchor="middle" dominant-baseline="central" fill="${lv >= 4 ? "#ffffff" : "#000000"}">${esc(heatText(v, spec.fmt))}</text>`);
  }));
  out.push(...categoryAxisY(f, spec.rows.map((r, i) => ({ y: r2(f.mt + (i + 0.5) * ch), label: pick(r.label, lang) }))));
  const y0 = r2(f.mt + f.ph);
  spec.cols.forEach((c, j) => out.push(`<text x="${r2(f.ml + (j + 0.5) * cw)}" y="${r2(y0 + 4 + z.tick)}" font-size="${z.tick}" text-anchor="middle">${esc(pick(c.label, lang))}</text>`));
  out.push(...axisTitles(f, pick(spec.col_title, lang), pick(spec.row_title, lang)));
  if (nt) out.push(...noteLines(f, [nt]));
  out.push("</svg>");
  return { svg: out.join("\n"), widthIn: z.w, heightIn: z.h };
}

// ------------------------------------------------------------------------------- pie ----
export function pieFigure(spec: PieSpec, _view: ChartView, lang: FigLang, size: FigSize): Figure {
  const z = FIG_SIZES[size];
  const W = z.w * 72, H = z.h * 72;
  const nt = note(spec);
  const r = Math.min(W * 0.22, (H - (nt ? z.note * 2 : 0)) * 0.36);
  const cx = W / 2, cy = (H - (nt ? z.note * 1.6 : 0)) / 2;
  const out = [`<svg xmlns="http://www.w3.org/2000/svg" width="${z.w}in" height="${z.h}in" viewBox="0 0 ${r2(W)} ${r2(H)}" font-family="${esc(FIG_FONTS[lang])}" fill="#000000" data-size="${size}">`,
    `<rect width="100%" height="100%" fill="#ffffff"/>`];
  const tot = spec.slices.reduce((a, s) => a + s.v, 0) || 1;
  let acc = 0;
  spec.slices.forEach((s, i) => {
    const a0 = -Math.PI / 2 + (acc / tot) * 2 * Math.PI;
    acc += s.v;
    const a1 = -Math.PI / 2 + (acc / tot) * 2 * Math.PI;
    const large = a1 - a0 > Math.PI ? 1 : 0;
    const p0 = [cx + r * Math.cos(a0), cy + r * Math.sin(a0)], p1 = [cx + r * Math.cos(a1), cy + r * Math.sin(a1)];
    out.push(spec.slices.length === 1 ? `<circle data-role="slice" cx="${r2(cx)}" cy="${r2(cy)}" r="${r2(r)}" fill="${PIE_FILLS[0]}" stroke="#000" stroke-width="${z.lw}"/>`
      : `<path data-role="slice" d="M${r2(cx)},${r2(cy)} L${r2(p0[0])},${r2(p0[1])} A${r2(r)},${r2(r)} 0 ${large} 1 ${r2(p1[0])},${r2(p1[1])} Z" fill="${PIE_FILLS[i % PIE_FILLS.length]}" stroke="#000" stroke-width="${z.lw}"/>`);
    const mid = (a0 + a1) / 2, right = Math.cos(mid) >= 0;
    const tx = cx + Math.cos(mid) * (r + 10), ty = cy + Math.sin(mid) * (r + 10);
    out.push(`<line x1="${r2(cx + Math.cos(mid) * r)}" y1="${r2(cy + Math.sin(mid) * r)}" x2="${r2(tx)}" y2="${r2(ty)}" stroke="#000" stroke-width="${z.lw * 0.7}"/>`,
      `<text data-role="slice-label" x="${r2(tx + (right ? 2 : -2))}" y="${r2(ty)}" font-size="${z.tick}" text-anchor="${right ? "start" : "end"}" dominant-baseline="central">${esc(`${pick(s.label, lang)} ${s.pct.toFixed(1)}%`)}</text>`);
  });
  if (nt) out.push(`<text data-role="note" x="2" y="${r2(H - z.note * 0.6)}" font-size="${z.note}">${esc(nt)}</text>`);
  out.push("</svg>");
  return { svg: out.join("\n"), widthIn: z.w, heightIn: z.h };
}

// -------------------------------------------------------------- node-and-edge (16th) ----
/** Node box width / height as shares of the figure (twin: chart_export_b.node_geom_size). */
export function nodeWH(label: string, size: FigSize): [number, number] {
  const z = FIG_SIZES[size];
  const cw = (0.56 * z.tick) / 72;
  return [Math.min((label.length * cw + 0.16) / z.w, 0.3), (z.tick * 2.3) / 72 / z.h];
}
export function nodeGeom(spec: NodeEdgeSpec, lang: FigLang, size: FigSize): Record<string, [number, number, boolean]> {
  const z = FIG_SIZES[size];
  const out: Record<string, [number, number, boolean]> = {};
  for (const n of spec.nodes) {
    if (spec.recipe === "network") { out[n.id] = [0.1 / z.w, 0.1 / z.h, true]; continue; }
    const [w, h] = nodeWH(nodeLabel(n, lang), size);
    const lat = n.shape === "latent";
    out[n.id] = [w * (lat ? 1.15 : 1), h * (lat ? 1.2 : 1), lat];
  }
  return out;
}
export function nodePos(spec: NodeEdgeSpec, g: Record<string, [number, number, boolean]>): Record<string, { x: number; y: number }> {
  const out: Record<string, { x: number; y: number }> = {};
  for (const n of spec.nodes) {
    const [w, h] = g[n.id];
    out[n.id] = { x: Math.min(Math.max(n.pos.x, w / 2 + 0.005), 1 - w / 2 - 0.005), y: Math.min(Math.max(n.pos.y, h / 2 + 0.005), 1 - h / 2 - 0.005) };
  }
  return out;
}

/** Label sizes of the paper figure in points, positions scaled by the figure width / plot height (twin:
 *  chart_export_b.edge_layout). */
export function paperLabelOpts(spec: NodeEdgeSpec, view: ChartView, size: FigSize): LabelOpts {
  const z = FIG_SIZES[size];
  const W = z.w * 72, H = z.h * 72;
  const ph = H - (note(spec) ? z.note * 2.2 : 4);
  return { sx: W, sy: ph, W, H: ph, gap: 1.5, size: (e) => {
    const lab = spec.recipe === "network" ? "" : edgeLabel(e, view.show_ci);
    return lab ? [lab.length * z.note * 0.55 + 3, z.note * 1.4] : null;
  } };
}

export function nodeEdgeFigure(spec: NodeEdgeSpec, view: ChartView, lang: FigLang, size: FigSize): Figure {
  const z = FIG_SIZES[size];
  const W = z.w * 72, H = z.h * 72;
  const nt = note(spec);
  const ph = H - (nt ? z.note * 2.2 : 4);
  const g = nodeGeom(spec, lang, size);
  const P = nodePos(spec, g);
  const X = (v: number) => r2(v * W), Y = (v: number) => r2(v * ph);
  const net = spec.recipe === "network";
  const ink = net ? gs(9) : "#000000";
  const out = [`<svg xmlns="http://www.w3.org/2000/svg" width="${z.w}in" height="${z.h}in" viewBox="0 0 ${r2(W)} ${r2(H)}" font-family="${esc(FIG_FONTS[lang])}" fill="#000000" data-size="${size}">`,
    `<rect width="100%" height="100%" fill="#ffffff"/>`,
    `<defs><marker id="ah" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="${net ? 4 : 5}" markerHeight="${net ? 4 : 5}" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="${ink}"/></marker></defs>`];
  // edges in normalised units: the same geometry as the Stata twin (chart_export_b.edge_layout)
  const LO = paperLabelOpts(spec, view, size);
  const geom = edgeGeom(spec, P, g, 1, net ? undefined : LO);
  const arrows = !net || spec.directed;
  const labels: string[] = [];
  for (const q of geom) {
    const st = `stroke="${ink}" stroke-width="${r2(z.lw * (net ? 0.6 : 1))}" fill="none"`;
    const end = arrows ? ` marker-end="url(#ah)"` : "";
    const start = q.e.kind === "covariance" ? ` marker-start="url(#ah)"` : "";
    out.push(q.curve ? `<path data-role="edge" d="M${X(q.x1)},${Y(q.y1)} Q${X(q.cx)},${Y(q.cy)} ${X(q.x2)},${Y(q.y2)}" ${st}${end}${start}/>`
      : `<line data-role="edge" x1="${X(q.x1)}" y1="${Y(q.y1)}" x2="${X(q.x2)}" y2="${Y(q.y2)}" ${st}${end}/>`);
    const sz = net ? null : LO.size(q.e);
    if (sz) {
      const lab = edgeLabel(q.e, view.show_ci).replace(/-/g, "−");
      labels.push(`<rect x="${r2(X(q.lx) - sz[0] / 2)}" y="${r2(Y(q.ly) - sz[1] / 2)}" width="${r2(sz[0])}" height="${r2(sz[1])}" fill="#ffffff"/>`,
        `<text data-role="edge-label" x="${r2(X(q.lx) + (q.la ? -q.la * (sz[0] / 2 - 2) : 0))}" y="${Y(q.ly)}" font-size="${z.note}" text-anchor="${q.la === 1 ? "start" : q.la === -1 ? "end" : "middle"}" dominant-baseline="central">${esc(lab)}</text>`);
    }
  }
  out.push(...labels);
  for (const n of spec.nodes) {
    const [w, h, oval] = g[n.id], p = P[n.id];
    if (net) {
      out.push(`<circle data-role="node" cx="${X(p.x)}" cy="${Y(p.y)}" r="${r2(0.05 * 72)}" fill="#ffffff" stroke="#000" stroke-width="${z.lw}"/>`,
        `<text x="${X(p.x)}" y="${Y(p.y)}" font-size="${r2(z.note * 0.8)}" text-anchor="middle" dominant-baseline="central">${esc(pick(n.label, lang))}</text>`);
      continue;
    }
    out.push(oval ? `<ellipse data-role="node" data-shape="latent" cx="${X(p.x)}" cy="${Y(p.y)}" rx="${r2((w / 2) * W)}" ry="${r2((h / 2) * ph)}" fill="#ffffff" stroke="#000" stroke-width="${z.lw}"/>`
      : `<rect data-role="node" data-shape="observed" x="${X(p.x - w / 2)}" y="${Y(p.y - h / 2)}" width="${r2(w * W)}" height="${r2(h * ph)}" fill="#ffffff" stroke="#000" stroke-width="${z.lw}"/>`,
      `<text x="${X(p.x)}" y="${Y(p.y)}" font-size="${z.tick}" text-anchor="middle" dominant-baseline="central">${esc(nodeLabel(n, lang))}</text>`);
  }
  if (nt) out.push(`<text data-role="note" x="2" y="${r2(H - z.note * 0.6)}" font-size="${z.note}">${esc(nt)}</text>`);
  out.push("</svg>");
  return { svg: out.join("\n"), widthIn: z.w, heightIn: z.h };
}

// ------------------------------------------------------------------------------ facet ----
/** Panels as nested SVGs (each a single-column paper figure scaled into its cell, a label on top). */
export function facetFigure(spec: FacetSpec, view: ChartView, lang: FigLang, size: FigSize, xy: (s: XYSpec, v: ChartView, l: FigLang, z: FigSize) => Figure): Figure {
  const n = spec.panels.length;
  const cols = Math.max(1, Math.min(spec.cols || 3, n));
  const rows = Math.ceil(n / cols);
  const W = 7 * 72;
  const cw = W / cols, ch = (cw * 2.5) / 3.5 + 12;
  const H = rows * ch + 14;
  const z = FIG_SIZES[size];
  const out = [`<svg xmlns="http://www.w3.org/2000/svg" width="7in" height="${r2(H / 72)}in" viewBox="0 0 ${r2(W)} ${r2(H)}" font-family="${esc(FIG_FONTS[lang])}" fill="#000000" data-size="facet">`,
    `<rect width="100%" height="100%" fill="#ffffff"/>`];
  spec.panels.forEach((p, i) => {
    const r = Math.floor(i / cols), c = i % cols;
    const fig = xy({ ...p.spec, title: null }, view, lang, "single");
    const inner = fig.svg.replace(/^<svg[^>]*>/, "").replace(/<\/svg>\s*$/, "");
    out.push(`<text data-role="panel-title" x="${r2(c * cw + cw / 2)}" y="${r2(r * ch + 10)}" font-size="${z.title}" text-anchor="middle">${esc(pick(p.label, lang))}</text>`,
      `<svg data-role="panel" x="${r2(c * cw)}" y="${r2(r * ch + 12)}" width="${r2(cw)}" height="${r2(ch - 12)}" viewBox="0 0 ${3.5 * 72} ${2.5 * 72}">${inner}</svg>`);
    if (p.note) out.push(`<text data-role="panel-note" x="${r2(c * cw + cw - 6)}" y="${r2(r * ch + 24)}" font-size="${z.note}" text-anchor="end" font-style="italic">${esc(pick(p.note, lang))}</text>`);
  });
  const nt = spec.layout === "matrix" ? (lang === "zh" ? "散点矩阵（下三角），成列删除" : "Scatter matrix (lower triangle), listwise") : "";
  if (nt) out.push(`<text data-role="note" x="2" y="${r2(H - 3)}" font-size="${z.note}">${esc(nt)}</text>`);
  out.push("</svg>");
  return { svg: out.join("\n"), widthIn: 7, heightIn: H / 72 };
}

export { efmt };

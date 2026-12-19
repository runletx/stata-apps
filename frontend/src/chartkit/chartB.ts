// Chart Kit B batch: ChartSpec -> ECharts option, pure functions of (spec, view, colours, lang), like chartspec.ts.
// Box plots, heatmaps (Table Kit's heat scale), pie charts, the band / area / spike primitives of chart.xy, and the
// 16th kind, node-and-edge diagrams. Every number comes from the spec (computed by Stata); nothing is smoothed,
// binned or estimated here. Node positions come from the backend's deterministic layout. Colour tells series apart
// (indigo, then neutral greys) or shows size and sign on the heat scale; it never judges a result.
import { CAT_COLORS, categoryColors } from "./categorical";
import type { BoxSpec, ChartView, HeatmapSpec, Layer, NodeEdgeSpec, PieSpec, Txt } from "../kit/types";
import { heatColor, heatStops, inkOn, type HeatTheme } from "./heat";
import { axisBase } from "./series";
import { fmtNum, type BuiltChart, type KitColors } from "./chartspec";

const pick = (t: Txt | null | undefined, lang: "en" | "zh") => (t ? t[lang] || t.en : "");

const parseColor = (s: string): number[] | null => {
  const x = s.trim();
  let m = /^#([0-9a-f]{3})$/i.exec(x);
  if (m) return [...m[1]].map((ch) => parseInt(ch + ch, 16));
  m = /^#([0-9a-f]{6})$/i.exec(x);
  if (m) return [0, 2, 4].map((i) => parseInt(m![1].slice(i, i + 2), 16));
  m = /^rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)/i.exec(x);
  return m ? [1, 2, 3].map((i) => Number(m![i])) : null;
};

/** Colour a mixed with b (t = share of b). Accepts #rgb, #rrggbb and rgb() / rgba() (CSS custom properties come
 *  back with surrounding spaces); anything else is returned as is. */
export function mix(a: string, b: string, t: number): string {
  const x = parseColor(a), y = parseColor(b);
  if (!x || !y) return a.trim();
  return "#" + x.map((v, i) => Math.round(v + (y[i] - v) * t).toString(16).padStart(2, "0")).join("");
}

/** The colour with an alpha (rgba), for translucent bands that stay readable where several overlap. Colours it cannot
 *  parse fall back to a mix with the background (opaque, the previous look). */
export function withAlpha(col: string, alpha: number, bg: string): string {
  const x = parseColor(col);
  return x ? `rgba(${x[0]}, ${x[1]}, ${x[2]}, ${alpha})` : mix(col, bg, 1 - alpha);
}

/** Contiguous runs of a band with both edges present (a missing lo / hi breaks the band: never bridged). */
export function bandRuns(pts: [number, number | null, number | null][], step: boolean): [number, number, number][][] {
  const runs: [number, number, number][][] = [];
  let cur: [number, number, number][] = [];
  pts.forEach((p, i) => {
    if (p[1] == null || p[2] == null) { if (cur.length) runs.push(cur); cur = []; return; }
    cur.push([p[0], p[1], p[2]]);
    const nx = pts[i + 1];
    if (step && nx && nx[1] != null && nx[2] != null) cur.push([nx[0], p[1], p[2]]);   // hold until the next x
  });
  if (cur.length) runs.push(cur);
  return runs;
}

/** A band layer (data / ci / area): filled polygons per run (translucent, so overlaid bands of several groups stay
 *  readable), or edges only when the user switches to outlines. */
export function bandLayerSeries(name: string, L: Extract<Layer, { type: "band" }>, o: { fill: string; stroke: string; outline: boolean; dash: boolean; step: boolean; z?: number }) {
  const runs = bandRuns(L.pts, o.step);
  return {
    type: "custom" as const, name, data: L.pts.map((p) => [p[0], p[1], p[2]]), silent: false, z: o.z ?? 1, clip: true,
    encode: { x: 0, y: [1, 2] },
    renderItem: (params: any, api: any) => {
      if (params.dataIndex !== 0) return null;
      const children: any[] = [];
      for (const run of runs) {
        const up = run.map((p) => api.coord([p[0], p[2]]));
        const lo = run.map((p) => api.coord([p[0], p[1]]));
        if (!o.outline && run.length > 1) children.push({ type: "polygon", shape: { points: [...up, ...lo.slice().reverse()] }, style: { fill: o.fill, stroke: "none" } });
        if (o.outline || L.role === "area") {
          const st = { stroke: o.stroke, fill: "none", lineWidth: L.role === "area" ? 1.25 : 1, opacity: L.role === "area" ? 1 : 0.7, lineDash: o.dash ? [4, 3] : undefined };
          children.push({ type: "polyline", shape: { points: up }, style: st });
          if (L.role !== "area") children.push({ type: "polyline", shape: { points: lo }, style: st });
        }
        if (run.length === 1) children.push({ type: "line", shape: { x1: up[0][0], y1: up[0][1], x2: lo[0][0], y2: lo[0][1] }, style: { stroke: o.stroke, lineWidth: 2 } });
      }
      return { type: "group", children };
    },
  };
}

/** Spikes from the base (Stata twoway spike). */
export function spikeSeries(name: string, pts: [number, number | null][], base: number, color: string) {
  return {
    type: "custom" as const, name, data: pts.filter((p) => p[1] != null), z: 3, clip: true, encode: { x: 0, y: 1 },
    renderItem: (_p: any, api: any) => {
      const a = api.coord([api.value(0), base]), b = api.coord([api.value(0), api.value(1)]);
      return { type: "line", shape: { x1: a[0], y1: a[1], x2: b[0], y2: b[1] }, style: { stroke: color, lineWidth: 2 } };
    },
  };
}

const tipBase = (c: KitColors) => ({
  backgroundColor: c.tooltipBg, borderColor: c.border, padding: [8, 10], textStyle: { color: c.text, fontSize: 12, fontFamily: c.font },
  extraCssText: "box-shadow: 0 6px 20px rgba(0,0,0,.12); border-radius: 10px; font-variant-numeric: tabular-nums;",
});

// ------------------------------------------------------------------------------- box ----
export function boxOption(spec: BoxSpec, view: ChartView, c: KitColors, lang: "en" | "zh"): BuiltChart {
  const h = view.orientation === "h";
  const k = spec.groups.length;
  const col = c.series[0];
  const fill = mix(col, c.bg, 0.82);
  const series: any[] = [{
    type: "custom", name: pick(spec.value_title, lang), z: 2,
    data: spec.groups.map((g, i) => [i, g.lav, g.q1, g.median, g.q3, g.uav]),
    encode: h ? { y: 0, x: [1, 2, 3, 4, 5] } : { x: 0, y: [1, 2, 3, 4, 5] },
    renderItem: (_p: any, api: any) => {
      const i = api.value(0);
      const P = (v: number, d = 0) => (h ? api.coord([v, i + d]) : api.coord([i + d, v]));
      const bw = Math.min(56, (h ? api.size([0, 1])[1] : api.size([1, 0])[0]) * 0.5);
      const half = bw / 2;
      const [lav, q1, md, q3, uav] = [1, 2, 3, 4, 5].map((j) => api.value(j));
      const a = P(q1), b = P(q3), m = P(md), lo = P(lav), hi = P(uav);
      const ink = { stroke: c.text, lineWidth: 1.25 };
      const rect = h ? { x: a[0], y: a[1] - half, width: b[0] - a[0], height: bw } : { x: a[0] - half, y: b[1], width: bw, height: a[1] - b[1] };
      const seg = (p: number[], q: number[]) => ({ type: "line", shape: { x1: p[0], y1: p[1], x2: q[0], y2: q[1] }, style: ink });
      const cap = (p: number[]) => (h ? seg([p[0], p[1] - half / 2], [p[0], p[1] + half / 2]) : seg([p[0] - half / 2, p[1]], [p[0] + half / 2, p[1]]));
      return { type: "group", children: [
        seg(lo, a), seg(b, hi), cap(lo), cap(hi),
        { type: "rect", shape: rect, style: { fill, stroke: col, lineWidth: 1.5 } },
        h ? { type: "line", shape: { x1: m[0], y1: m[1] - half, x2: m[0], y2: m[1] + half }, style: { stroke: col, lineWidth: 2.5 } }
          : { type: "line", shape: { x1: m[0] - half, y1: m[1], x2: m[0] + half, y2: m[1] }, style: { stroke: col, lineWidth: 2.5 } },
      ] };
    },
  }];
  const outs = spec.groups.flatMap((g, i) => g.outside.map((v) => (h ? [v, i] : [i, v])));
  if (outs.length) series.push({ type: "scatter", name: lang === "zh" ? "外点" : "Outside values", data: outs, symbol: "circle", symbolSize: 5,
    itemStyle: { color: c.bg, borderColor: c.series[1], borderWidth: 1.25 }, large: false, emphasis: { disabled: true }, z: 3, animation: false });
  const ab = axisBase(c);
  const catAxis = { type: "value", min: -0.5, max: k - 0.5, inverse: h, ...ab, axisTick: { show: false }, splitLine: { show: false },
    name: pick(spec.group_title, lang), nameLocation: "middle", nameGap: h ? 0 : 30,
    axisLabel: { color: c.text, fontSize: 12, fontFamily: c.font, hideOverlap: true, customValues: spec.groups.map((_, i) => i), formatter: (v: number) => pick(spec.groups[Math.round(v)]?.label, lang) } };
  const valAxis = { type: "value", scale: true, ...ab, name: pick(spec.value_title, lang), nameLocation: "middle", nameGap: h ? 30 : 48,
    axisLabel: { color: c.text, fontSize: 12, fontFamily: c.font, hideOverlap: true, formatter: (v: number) => fmtNum(v) }, splitLine: { lineStyle: { color: c.grid } } };
  const labW = Math.min(180, Math.max(40, ...spec.groups.map((g) => pick(g.label, lang).length * 7)));
  return {
    option: { animation: false, grid: h ? { left: labW + 16, right: 18, top: 14, bottom: 46 } : { left: 64, right: 18, top: 16, bottom: 50 },
      xAxis: h ? valAxis : catAxis, yAxis: h ? catAxis : valAxis, series,
      tooltip: { trigger: "item", ...tipBase(c), formatter: (it: any) => {
        if (it.seriesType === "scatter") return `${pick(spec.groups[Math.round(h ? it.data[1] : it.data[0])]?.label, lang)}: <b>${fmtNum(h ? it.data[0] : it.data[1])}</b>`;
        const g = spec.groups[it.data[0]];
        const L = lang === "zh" ? ["中位数", "四分位", "相邻值", "均值"] : ["Median", "Quartiles", "Adjacent values", "Mean"];
        return `<div style="margin-bottom:4px">${pick(g.label, lang)} · N = ${fmtNum(g.n)}</div><div>${L[0]}: <b>${fmtNum(g.median)}</b></div>` +
          `<div>${L[1]}: ${fmtNum(g.q1)} – ${fmtNum(g.q3)}</div><div>${L[2]}: ${fmtNum(g.lav)} – ${fmtNum(g.uav)}</div><div style="opacity:.75">${L[3]} ${fmtNum(g.mean)}</div>`;
      } } },
    legend: [],
  };
}

// --------------------------------------------------------------------------- heatmap ----
export function heatText(v: number | null, fmt: HeatmapSpec["fmt"]): string {
  if (v == null || !Number.isFinite(v)) return "";
  if (fmt === "int") return Math.round(v).toLocaleString("en-US");
  if (fmt === "pct") return v.toFixed(1);
  if (fmt === "r2") { const s = v.toFixed(2); return (s === "-0.00" ? "0.00" : s).replace("-", "−"); }
  return efmt(v).replace("-", "−");
}

export function heatmapOption(spec: HeatmapSpec, _view: ChartView, c: KitColors, lang: "en" | "zh", theme: HeatTheme): BuiltChart {
  const stops = heatStops(theme);
  const R = spec.rows.length, C = spec.cols.length;
  const data: any[] = [];
  spec.cells.forEach((row, i) => row.forEach((v, j) => data.push([j, i, v])));
  const sc = { type: spec.scale.type, domain: spec.scale.domain };
  const series = [{
    type: "custom", name: pick(spec.value_title, lang), data, z: 2, encode: { x: 0, y: 1, tooltip: 2 },
    renderItem: (_p: any, api: any) => {
      const j = api.value(0), i = api.value(1);
      const v = data[_p.dataIndex][2] as number | null;
      const a = api.coord([j - 0.5, i - 0.5]), b = api.coord([j + 0.5, i + 0.5]);
      const x = Math.min(a[0], b[0]), y = Math.min(a[1], b[1]), w = Math.abs(b[0] - a[0]), hh = Math.abs(b[1] - a[1]);
      const bg = heatColor(v, stops, sc) ?? c.bg;
      const kids: any[] = [{ type: "rect", shape: { x: x + 1, y: y + 1, width: Math.max(w - 2, 1), height: Math.max(hh - 2, 1), r: 2 },
        style: { fill: v == null ? "transparent" : bg, stroke: v == null ? c.grid : "none", lineWidth: 1 } }];
      if (v != null && w >= 30 && hh >= 16) kids.push({ type: "text", style: { text: heatText(v, spec.fmt), x: x + w / 2, y: y + hh / 2, align: "center", verticalAlign: "middle",
        fill: inkOn(bg), font: `${w < 44 ? 10 : 12}px ${c.font}`, fontVariantNumeric: "tabular-nums" } });
      return { type: "group", children: kids };
    },
  }];
  const ab = axisBase(c);
  const labW = Math.min(170, Math.max(36, ...spec.rows.map((r) => pick(r.label, lang).length * 7)));
  const rot = C > 6 ? 40 : 0;
  return {
    option: { animation: false, grid: { left: labW + 14, right: 12, top: 10, bottom: rot ? 74 : 44 },
      xAxis: { type: "value", min: -0.5, max: C - 0.5, ...ab, axisLine: { show: false }, axisTick: { show: false }, splitLine: { show: false },
        name: pick(spec.col_title, lang), nameLocation: "middle", nameGap: rot ? 58 : 28,
        axisLabel: { color: c.text, fontSize: 12, fontFamily: c.font, rotate: rot, hideOverlap: true, customValues: spec.cols.map((_, j) => j), formatter: (v: number) => pick(spec.cols[Math.round(v)]?.label, lang) } },
      yAxis: { type: "value", min: -0.5, max: R - 0.5, inverse: true, ...ab, axisLine: { show: false }, axisTick: { show: false }, splitLine: { show: false },
        axisLabel: { color: c.text, fontSize: 12, fontFamily: c.font, hideOverlap: true, customValues: spec.rows.map((_, i) => i), formatter: (v: number) => pick(spec.rows[Math.round(v)]?.label, lang) } },
      series,
      tooltip: { trigger: "item", ...tipBase(c), formatter: (it: any) => {
        const [j, i, v] = it.data;
        const n = spec.ns ? spec.ns[i][j] : null;
        return `<div style="margin-bottom:4px">${pick(spec.rows[i].label, lang)} × ${pick(spec.cols[j].label, lang)}</div><div>${pick(spec.value_title, lang)}: <b>${v == null ? "—" : spec.fmt === "pct" ? `${v.toFixed(3)}%` : fmtNum(v)}</b></div>` +
          (n != null ? `<div style="opacity:.75">N = ${fmtNum(n)}</div>` : "");
      } } },
    legend: [],
  };
}

// ------------------------------------------------------------------------------- pie ----
/** Slice colours: the categorical palette (indigo first, neighbours distinct for colour-blind readers). */
export function pieColors(c: KitColors, n: number): string[] {
  return categoryColors(c.cat ?? CAT_COLORS.light, n);
}

export function pieOption(spec: PieSpec, _view: ChartView, c: KitColors, lang: "en" | "zh"): BuiltChart {
  const cols = pieColors(c, spec.slices.length);
  const total = spec.slices.reduce((a, s) => a + s.v, 0) || 1;
  let acc = 0;
  const arcs = spec.slices.map((s, i) => { const a0 = acc / total; acc += s.v; return { i, a0, a1: acc / total }; });
  const series = [{
    type: "custom", name: pick(spec.value_title, lang), coordinateSystem: "none", data: arcs.map((a) => [a.i, a.a0, a.a1]),
    renderItem: (p: any, api: any) => {
      const W = api.getWidth(), H = api.getHeight();
      const r = Math.max(30, Math.min(W * 0.26, H * 0.36));
      const cx = W / 2, cy = H / 2;
      const a = arcs[p.dataIndex];
      const st = -Math.PI / 2 + a.a0 * 2 * Math.PI, en = -Math.PI / 2 + a.a1 * 2 * Math.PI;
      const mid = (st + en) / 2;
      const s = spec.slices[a.i];
      const ex = cx + Math.cos(mid) * (r + 8), ey = cy + Math.sin(mid) * (r + 8);
      const tx = cx + Math.cos(mid) * (r + 22), ty = cy + Math.sin(mid) * (r + 22);
      const right = Math.cos(mid) >= 0;
      const txt = `${pick(s.label, lang)} ${s.pct.toFixed(1)}%`;
      return { type: "group", children: [
        { type: "sector", shape: { cx, cy, r0: 0, r, startAngle: st, endAngle: en, clockwise: true }, style: { fill: cols[a.i], stroke: c.bg, lineWidth: 1.5 } },
        { type: "polyline", shape: { points: [[cx + Math.cos(mid) * r, cy + Math.sin(mid) * r], [ex, ey], [tx + (right ? 6 : -6), ty]] }, style: { stroke: c.axis, fill: "none", lineWidth: 1 } },
        { type: "text", style: { text: txt, x: tx + (right ? 9 : -9), y: ty, align: right ? "left" : "right", verticalAlign: "middle", fill: c.text, font: `12px ${c.font}` } },
      ] };
    },
  }];
  return {
    option: { animation: false, series, tooltip: { trigger: "item", ...tipBase(c), formatter: (it: any) => {
      const s = spec.slices[it.data[0]];
      return `<div style="margin-bottom:4px">${pick(s.label, lang)}</div><div>${pick(spec.value_title, lang)}: <b>${fmtNum(s.v)}</b></div><div>${s.pct.toFixed(1)}%</div>`;
    } } },
    legend: spec.slices.map((s, i) => ({ name: `${pick(s.label, lang)}`, color: cols[i], i, kind: "bar" })),
  };
}

// -------------------------------------------------------------- node-and-edge (16th) ----
/** Estimate on an edge: 0 decimals from 100, 2 from 1, else 3 (twin: chart_export_b.efmt). */
export function efmt(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "";
  const a = Math.abs(v);
  const s = v.toFixed(a >= 100 ? 0 : a >= 1 ? 2 : 3);
  return Number(s) === 0 ? "0" : s;
}
export function edgeLabel(e: NodeEdgeSpec["edges"][number], showCi: boolean): string {
  const est = e.est;
  if (!est || est.b == null) return "";
  if (est.se == null) return `${Number(est.b.toPrecision(6))} (fixed)`;
  let s = efmt(est.b);
  // measurement loadings (latent -> item) show the estimate only; their intervals are in the table
  if (showCi && !e.measure && est.ll != null && est.ul != null) s += ` [${efmt(est.ll)}, ${efmt(est.ul)}]`;
  return s;
}
/** Text in a node: measurement items show their variable names, long labels fall back to the name (twin: node_label). */
export function nodeLabel(n: NodeEdgeSpec["nodes"][number], lang: "en" | "zh"): string {
  const t = pick(n.label, lang);
  if (n.role === "item" && n.var) return n.var;
  return t.length <= 16 || !n.var ? t : n.var;
}
/** Where the segment a -> b leaves box / oval a and enters box / oval b (any units; twin: chart_export_b.edge_ends). */
export function edgeEnds(a: { x: number; y: number }, b: { x: number; y: number }, wa: number, wb: number, ha: number, hb: number, la: boolean, lb: boolean): [number, number, number, number] {
  const dx = b.x - a.x, dy = b.y - a.y;
  if (dx === 0 && dy === 0) return [a.x, a.y, b.x, b.y];
  const cut = (w: number, h: number, oval: boolean) => oval ? 1 / Math.sqrt((dx / (w / 2)) ** 2 + (dy / (h / 2)) ** 2)
    : Math.min(dx ? (w / 2) / Math.abs(dx) : Infinity, dy ? (h / 2) / Math.abs(dy) : Infinity);
  const ta = w0(wa, ha) ? 0 : cut(wa, ha, la), tb = w0(wb, hb) ? 0 : cut(wb, hb, lb);
  return [a.x + dx * ta, a.y + dy * ta, b.x - dx * tb, b.y - dy * tb];
}
const w0 = (w: number, h: number) => !w || !h;

export type Box = [number, number, number, number];   // x0, y0, x1, y1
/** Where edge labels go: label sizes and the gap in absolute units (px in the panel, pt on paper); sx / sy
 *  turn the units of the positions into those (1 in the panel, the figure's width / plot height on paper). */
export interface LabelOpts { size: (e: NodeEdgeSpec["edges"][number]) => [number, number] | null; sx: number; sy: number; W: number; H: number; gap: number }
export type EdgeG = { e: NodeEdgeSpec["edges"][number]; x1: number; y1: number; x2: number; y2: number; cx: number; cy: number; lx: number; ly: number; curve: boolean; la?: -1 | 0 | 1 };

/** Edge geometry: cut ends, control point (covariances / bent paths curve), label point. ``scale`` turns the bend
 *  (a share of the drawing) into the units of P: 1 for normalised coordinates (the paper twin), pixels in the panel.
 *  With ``L`` the labels are placed beside their edge, clear of nodes, other labels and other edges (placeLabels;
 *  twin: chart_export_b.edge_layout). */
export function edgeGeom(spec: NodeEdgeSpec, P: Record<string, { x: number; y: number }>, G: Record<string, [number, number, boolean]>, scale = 1, L?: LabelOpts): EdgeG[] {
  const out = spec.edges.map((e) => {
    const a = P[e.from], b = P[e.to];
    const [wa, ha, la] = G[e.from], [wb, hb, lb] = G[e.to];
    const curve = e.kind === "covariance" || !!e.bend;
    let x1: number, y1: number, x2: number, y2: number, cx: number, cy: number, lx: number, ly: number;
    if (curve) {
      const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2, dx = b.x - a.x, dy = b.y - a.y, L = Math.hypot(dx, dy) || 1;
      let nx = -dy / L, ny = dx / L;
      if ((e.bend && ny < 0) || (!e.bend && nx > 0)) { nx = -nx; ny = -ny; }
      const k = (e.bend ? 0.22 : 0.12) * scale;
      cx = mx + nx * k; cy = my + ny * k;
      [x1, y1] = edgeEnds(a, { x: cx, y: cy }, wa, 0, ha, 0, la, false);
      [, , x2, y2] = edgeEnds({ x: cx, y: cy }, b, 0, wb, 0, hb, false, lb);
      lx = (x1 + 2 * cx + x2) / 4; ly = (y1 + 2 * cy + y2) / 4;
    } else {
      [x1, y1, x2, y2] = edgeEnds(a, b, wa, wb, ha, hb, la, lb);
      cx = (x1 + x2) / 2; cy = (y1 + y2) / 2;
      lx = x1 + 0.45 * (x2 - x1); ly = y1 + 0.45 * (y2 - y1);
    }
    return { e, x1, y1, x2, y2, cx, cy, lx, ly, curve };
  });
  if (L) placeLabels(out, P, G, L);
  return out;
}

/** The drawn line of an edge as points (a curve: 12 segments of its quadratic Bézier). */
export function edgePoints(g: EdgeG): [number, number][] {
  if (!g.curve) return [[g.x1, g.y1], [g.x2, g.y2]];
  const pts: [number, number][] = [];
  for (let i = 0; i <= 12; i++) {
    const t = i / 12, u = 1 - t;
    pts.push([u * u * g.x1 + 2 * u * t * g.cx + t * t * g.x2, u * u * g.y1 + 2 * u * t * g.cy + t * t * g.y2]);
  }
  return pts;
}
export const boxOverlap = (a: Box, b: Box) =>
  Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0])) * Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]));
/** Does the segment a–b cross box b (Liang–Barsky clipping)? */
export function segHitsBox(ax: number, ay: number, bx: number, by: number, B: Box): boolean {
  let t0 = 0, t1 = 1;
  const dx = bx - ax, dy = by - ay;
  const p = [-dx, dx, -dy, dy], q = [ax - B[0], B[2] - ax, ay - B[1], B[3] - ay];
  for (let i = 0; i < 4; i++) {
    if (p[i] === 0) { if (q[i] < 0) return false; continue; }
    const r = q[i] / p[i];
    if (p[i] < 0) { if (r > t1) return false; if (r > t0) t0 = r; } else { if (r < t0) return false; if (r < t1) t1 = r; }
  }
  return t0 <= t1;
}
const LABEL_TS = [0.5, 0.38, 0.62, 0.28, 0.72, 0.2, 0.8];
/** Distance from a point to a polyline. */
export function distToPoly(x: number, y: number, pts: [number, number][]): number {
  let d = Infinity;
  for (let i = 0; i + 1 < pts.length; i++) {
    const [ax, ay] = pts[i], [bx, by] = pts[i + 1];
    const dx = bx - ax, dy = by - ay, L2 = dx * dx + dy * dy;
    const t = L2 ? Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / L2)) : 0;
    d = Math.min(d, Math.hypot(x - ax - t * dx, y - ay - t * dy));
  }
  return pts.length === 1 ? Math.hypot(x - pts[0][0], y - pts[0][1]) : d;
}
/** Label positions: for each edge in order, try points along it (middle first) on the outer side, then the inner
 *  side, offset so the label never covers its own line (then one and two label heights farther out, for short
 *  edges between wide boxes); keep the first spot that touches no node, no placed label,
 *  no edge and stays on the page, else the least bad one. Deterministic (twin: chart_export_b._place_labels). */
export function placeLabels(geoms: EdgeG[], P: Record<string, { x: number; y: number }>, G: Record<string, [number, number, boolean]>, o: LabelOpts) {
  const ids = Object.keys(P);
  const nodes: Box[] = ids.map((id) => {
    const [w, h] = G[id], p = P[id];
    return [(p.x - w / 2) * o.sx - o.gap / 2, (p.y - h / 2) * o.sy - o.gap / 2, (p.x + w / 2) * o.sx + o.gap / 2, (p.y + h / 2) * o.sy + o.gap / 2];
  });
  let mx = 0, my = 0;
  for (const id of ids) { mx += P[id].x * o.sx; my += P[id].y * o.sy; }
  mx /= ids.length || 1; my /= ids.length || 1;
  const segs = geoms.map((g) => edgePoints(g).map(([x, y]) => [x * o.sx, y * o.sy] as [number, number]));
  const placed: Box[] = [];
  const cost = (B: Box, tw: number, th: number) => {
    let c = 0;
    for (const n of nodes) c += boxOverlap(B, n);
    for (const q of placed) c += boxOverlap(B, q);
    for (const sg of segs) for (let i = 0; i + 1 < sg.length; i++) if (segHitsBox(sg[i][0], sg[i][1], sg[i + 1][0], sg[i + 1][1], B)) c += 0.25 * tw * th;
    c += tw * th - boxOverlap(B, [0, 0, o.W, o.H]);
    return c;
  };
  // a label must read as its own edge's. Another edge (almost) as near as its own one makes it ambiguous
  // (fans of loadings, Perf -> p1 / p2 / p3): the number of such edges breaks ties between spots that are equally
  // clear of nodes, labels and lines (it never buys an overlap)
  const ambiguity = (B: Box, th: number, gi: number) => {
    const cx = (B[0] + B[2]) / 2, cy = (B[1] + B[3]) / 2, own = distToPoly(cx, cy, segs[gi]);
    let n = 0;
    segs.forEach((sg, j) => { if (j !== gi && distToPoly(cx, cy, sg) < own + th) n++; });
    return n;
  };
  geoms.forEach((g, gi) => {
    const sz = o.size(g.e);
    if (!sz) return;
    const [tw, th] = sz;
    const pts = segs[gi];
    let total = 0;
    const lens = pts.slice(1).map((p, i) => { const d = Math.sqrt((p[0] - pts[i][0]) ** 2 + (p[1] - pts[i][1]) ** 2); total += d; return d; });
    let best: [number, number, -1 | 0 | 1] | null = null, bestCost = Infinity, bestAmb = Infinity;
    search: for (const extra of [0, 1, 2]) for (const t of LABEL_TS) {
      let want = t * total, i = 0;
      while (i < lens.length - 1 && want > lens[i]) { want -= lens[i]; i++; }
      const f = lens[i] ? want / lens[i] : 0;
      const tx = pts[i + 1][0] - pts[i][0], ty = pts[i + 1][1] - pts[i][1];
      const px = pts[i][0] + f * tx, py = pts[i][1] + f * ty;
      const tl = Math.sqrt(tx * tx + ty * ty) || 1;
      const nx = -ty / tl, ny = tx / tl;
      let side: number;
      if (g.curve) {
        const last = pts[pts.length - 1];
        side = nx * (g.cx * o.sx - (pts[0][0] + last[0]) / 2) + ny * (g.cy * o.sy - (pts[0][1] + last[1]) / 2);
      } else side = nx * (px - mx) + ny * (py - my);
      const s0 = Math.abs(side) < 1e-9 ? (ny <= 0 ? 1 : -1) : Math.sign(side);
      for (const sg of [s0, -s0]) {
        const off = (Math.abs(nx) * tw) / 2 + (Math.abs(ny) * th) / 2 + o.gap + extra * th;
        const cx = px + sg * nx * off, cy = py + sg * ny * off;
        const B: Box = [cx - tw / 2, cy - th / 2, cx + tw / 2, cy + th / 2];
        const c = cost(B, tw, th), amb = ambiguity(B, th, gi);
        // beside a steep line the text is aligned towards the line (left-aligned on its right side), so it sits
        // next to the line rather than in the middle of a wide box
        const la: -1 | 0 | 1 = Math.abs(nx) >= 0.7 ? (sg * nx > 0 ? 1 : -1) : 0;
        if (c < bestCost - 1e-9 || (c <= bestCost + 1e-9 && amb < bestAmb)) { bestCost = c; bestAmb = amb; best = [cx, cy, la]; }
        if (c <= 1e-9 && amb === 0) break search;
      }
    }
    const [cx, cy, la] = best!;
    placed.push([cx - tw / 2, cy - th / 2, cx + tw / 2, cy + th / 2]);
    g.lx = cx / o.sx; g.ly = cy / o.sy; g.la = la;
  });
}

/** Overlaps in a drawn diagram (absolute units): node boxes with each other, labels with each other, labels with
 *  nodes, and edges running through a node that is not one of their ends. Empty = clean. */
export function diagramOverlaps(geoms: EdgeG[], P: Record<string, { x: number; y: number }>, G: Record<string, [number, number, boolean]>, o: LabelOpts): string[] {
  const out: string[] = [];
  const ids = Object.keys(P);
  const nb = (id: string): Box => { const [w, h] = G[id], p = P[id]; return [(p.x - w / 2) * o.sx, (p.y - h / 2) * o.sy, (p.x + w / 2) * o.sx, (p.y + h / 2) * o.sy]; };
  const lab = geoms.map((g) => { const sz = o.size(g.e); return sz ? [g.lx * o.sx - sz[0] / 2, g.ly * o.sy - sz[1] / 2, g.lx * o.sx + sz[0] / 2, g.ly * o.sy + sz[1] / 2] as Box : null; });
  const tiny = 0.01;
  for (let i = 0; i < ids.length; i++) for (let j = i + 1; j < ids.length; j++) if (boxOverlap(nb(ids[i]), nb(ids[j])) > tiny) out.push(`node ${ids[i]} / node ${ids[j]}`);
  lab.forEach((a, i) => {
    if (!a) return;
    lab.forEach((b, j) => { if (b && j > i && boxOverlap(a, b) > tiny) out.push(`label ${geoms[i].e.id} / label ${geoms[j].e.id}`); });
    for (const id of ids) if (boxOverlap(a, nb(id)) > tiny) out.push(`label ${geoms[i].e.id} / node ${id}`);
    if (a[0] < -0.5 || a[1] < -0.5 || a[2] > o.W + 0.5 || a[3] > o.H + 0.5) out.push(`label ${geoms[i].e.id} off the page`);
  });
  geoms.forEach((g) => {
    const pts = edgePoints(g).map(([x, y]) => [x * o.sx, y * o.sy]);
    for (const id of ids) {
      if (id === g.e.from || id === g.e.to) continue;
      const B = nb(id);
      for (let i = 0; i + 1 < pts.length; i++) if (segHitsBox(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], B)) { out.push(`edge ${g.e.id} through node ${id}`); break; }
    }
  });
  return out;
}

/** Network node labels : each label sits just outside its node, first on the side facing away from the
 *  middle of the drawing, then the other seven directions; a spot must not cover another node, a placed label or
 *  leave the canvas. Busiest nodes are placed first; a label with no free spot is left out (the degree table under
 *  the diagram lists every node). Deterministic. Returns label centres by node id (null = not shown). */
export function networkLabels(ids: string[], text: (id: string) => string, P: Record<string, { x: number; y: number }>,
  G: Record<string, [number, number, boolean]>, deg: (id: string) => number, W: number, H: number, fs: number) {
  let mx = 0, my = 0;
  for (const id of ids) { mx += P[id].x; my += P[id].y; }
  mx /= ids.length || 1; my /= ids.length || 1;
  const circles: Box[] = ids.map((id) => { const r = G[id][0] / 2, p = P[id]; return [p.x - r - 1, p.y - r - 1, p.x + r + 1, p.y + r + 1]; });
  const placed: Box[] = [];
  const out: Record<string, { x: number; y: number } | null> = {};
  const order = ids.slice().sort((a, b) => deg(b) - deg(a) || (a < b ? -1 : 1));
  for (const id of order) {
    const p = P[id], r = G[id][0] / 2, t = text(id);
    const tw = t.length * fs * 0.6 + 4, th = fs + 2;
    const a0 = Math.atan2(p.y - my, p.x - mx);
    let got: { x: number; y: number } | null = null;
    for (const k of [0, 1, -1, 2, -2, 3, -3, 4]) {
      const a = a0 + (k * Math.PI) / 4, ux = Math.cos(a), uy = Math.sin(a);
      const cx = p.x + ux * (r + 3 + tw / 2), cy = p.y + uy * (r + 3 + th / 2);
      const B: Box = [cx - tw / 2, cy - th / 2, cx + tw / 2, cy + th / 2];
      if (B[0] < 0 || B[1] < 0 || B[2] > W || B[3] > H) continue;
      if (circles.some((c) => boxOverlap(B, c) > 0) || placed.some((q) => boxOverlap(B, q) > 0)) continue;
      got = { x: cx, y: cy };
      placed.push(B);
      break;
    }
    out[id] = got;
  }
  return out;
}

/** The panel's diagram in pixels for a canvas of W x H: node boxes, positions, edges with placed labels. */
export function panelDiagram(spec: NodeEdgeSpec, view: ChartView, W: number, H: number, lang: "en" | "zh") {
  const net = spec.recipe === "network";
  const maxDeg = Math.max(1, ...spec.nodes.map((n) => n.stats?.degree ?? 0));
  const pad = net ? 22 : 10;
  const narrow = W < 520;
  const font = narrow ? 11 : 12;
  const G: Record<string, [number, number, boolean]> = {};
  const P: Record<string, { x: number; y: number }> = {};
  for (const n of spec.nodes) {
    if (net) {
      const r = 5 + 9 * Math.sqrt((n.stats?.degree ?? 0) / maxDeg);
      G[n.id] = [2 * r, 2 * r, true];
    } else {
      const t = nodeLabel(n, lang);
      const w = Math.min(W * 0.3, t.length * font * 0.62 + 18) * (n.shape === "latent" ? 1.15 : 1);
      G[n.id] = [w, (font + 16) * (n.shape === "latent" ? 1.2 : 1), n.shape === "latent"];
    }
    const [w, h] = G[n.id];
    P[n.id] = { x: Math.min(Math.max(pad + n.pos.x * (W - 2 * pad), w / 2 + 2), W - w / 2 - 2), y: Math.min(Math.max(pad + n.pos.y * (H - 2 * pad), h / 2 + 2), H - h / 2 - 2) };
  }
  const opts = (ci: boolean): LabelOpts => ({ sx: 1, sy: 1, W, H, gap: 3, size: (e) => {
    const lab = net ? "" : edgeLabel(e, ci);
    return lab ? [lab.length * (font - 1) * 0.58 + 8, font + 4] : null;
  } });
  let showCi = view.show_ci, L = opts(showCi);
  let geoms = edgeGeom(spec, P, G, Math.min(W, H), net ? undefined : L);
  // too narrow for every "estimate [interval]" label to sit clear (a phone-width card): estimates only on the
  // edges, the intervals stay in the table under the diagram
  if (!net && showCi && diagramOverlaps(geoms, P, G, L).length) {
    showCi = false; L = opts(false);
    geoms = edgeGeom(spec, P, G, Math.min(W, H), L);
  }
  return { P, G, geoms, font, narrow, net, L, showCi };
}

export function nodeEdgeOption(spec: NodeEdgeSpec, view: ChartView, c: KitColors, lang: "en" | "zh"): BuiltChart {
  const maxW = Math.max(1, ...spec.edges.map((e) => e.weight ?? 1));
  const series = [{
    type: "custom", name: "diagram", coordinateSystem: "none", data: [0],
    renderItem: (_p: any, api: any) => {
      const { P, G, geoms, font, narrow, net, L, showCi } = panelDiagram(spec, view, api.getWidth(), api.getHeight(), lang);
      const kids: any[] = [];
      const labels: any[] = [];
      for (const g of geoms) {
        const e = g.e;
        const ink = net ? c.series[1] : c.axis;
        const lw = net ? 0.6 + 2.2 * ((e.weight ?? 1) / maxW) : 1.4;
        const st = { stroke: ink, fill: "none", lineWidth: lw, opacity: net ? 0.3 : 1 };   // lighter ties
        kids.push(g.curve ? { type: "bezierCurve", shape: { x1: g.x1, y1: g.y1, cpx1: g.cx, cpy1: g.cy, x2: g.x2, y2: g.y2 }, style: st }
          : { type: "line", shape: { x1: g.x1, y1: g.y1, x2: g.x2, y2: g.y2 }, style: st });
        const head = (fx: number, fy: number, tx: number, ty: number) => {
          const Ln = Math.hypot(tx - fx, ty - fy) || 1, ux = (tx - fx) / Ln, uy = (ty - fy) / Ln, s = net ? 6 : 8;
          kids.push({ type: "polygon", shape: { points: [[tx, ty], [tx - ux * s - uy * s * 0.45, ty - uy * s + ux * s * 0.45], [tx - ux * s + uy * s * 0.45, ty - uy * s - ux * s * 0.45]] }, style: { fill: ink, opacity: net ? 0.45 : 1 } });
        };
        if (!net || spec.directed) head(g.curve ? g.cx : g.x1, g.curve ? g.cy : g.y1, g.x2, g.y2);
        if (e.kind === "covariance") head(g.cx, g.cy, g.x1, g.y1);
        const sz = net ? null : L.size(e);
        if (sz) {
          const lab = edgeLabel(e, showCi).replace(/-/g, "−");
          // beside the line (placeLabels), so the line stays visible; drawn after every edge, over any crossing line
          labels.push({ type: "rect", shape: { x: g.lx - sz[0] / 2, y: g.ly - sz[1] / 2, width: sz[0], height: sz[1], r: 4 }, style: { fill: c.bg, stroke: "none", opacity: 0.92 } },
            { type: "text", style: { text: lab, x: g.lx + (g.la ? -g.la * (sz[0] / 2 - 4) : 0), y: g.ly,
              align: g.la === 1 ? "left" : g.la === -1 ? "right" : "center", verticalAlign: "middle", fill: c.text, font: `${font - 1}px ${c.font}` } });
        }
      }
      kids.push(...labels);
      const nfs = narrow ? 10 : 11;
      const nl = net ? networkLabels(spec.nodes.map((n) => n.id), (id) => pick(spec.nodes.find((n) => n.id === id)!.label, lang), P, G,
        (id) => spec.nodes.find((n) => n.id === id)!.stats?.degree ?? 0, api.getWidth(), api.getHeight(), nfs) : {};
      const nodeLabels: any[] = [];
      for (const n of spec.nodes) {
        const [w, h, oval] = G[n.id], p = P[n.id];
        if (net) {
          kids.push({ type: "circle", shape: { cx: p.x, cy: p.y, r: w / 2 }, style: { fill: c.series[0], stroke: c.bg, lineWidth: 1.5 } });
          const at = nl[n.id];
          if (at) nodeLabels.push({ type: "text", style: { text: pick(n.label, lang), x: at.x, y: at.y, align: "center", verticalAlign: "middle",
            fill: c.text, stroke: c.bg, lineWidth: 3, font: `${nfs}px ${c.font}` } });
          continue;
        }
        kids.push(oval ? { type: "ellipse", shape: { cx: p.x, cy: p.y, rx: w / 2, ry: h / 2 }, style: { fill: c.bg, stroke: c.text, lineWidth: 1.5 } }
          : { type: "rect", shape: { x: p.x - w / 2, y: p.y - h / 2, width: w, height: h, r: 3 }, style: { fill: c.bg, stroke: c.text, lineWidth: 1.5 } },
          { type: "text", style: { text: nodeLabel(n, lang), x: p.x, y: p.y, align: "center", verticalAlign: "middle", fill: c.text, font: `${font}px ${c.font}` } });
      }
      kids.push(...nodeLabels);   // over every node and tie
      return { type: "group", children: kids };
    },
  }];
  return { option: { animation: false, series, tooltip: { show: false } }, legend: [] };
}

/** Plain-text rows of a diagram (also the accessible description): every edge with its estimate and interval. */
export function nodeEdgeRows(spec: NodeEdgeSpec, lang: "en" | "zh"): { label: string; b: string; ci: string; p: string; extra?: string }[] {
  const name = (id: string) => pick(spec.nodes.find((n) => n.id === id)?.label, lang) || id;
  if (spec.recipe === "network") {
    return spec.nodes.slice(0, 12).map((n) => ({ label: pick(n.label, lang), b: fmtNum(n.stats?.degree ?? null), ci: spec.directed ? `${fmtNum(n.stats?.in ?? null)} / ${fmtNum(n.stats?.out ?? null)}` : "",
      p: spec.weighted ? fmtNum(n.stats?.strength ?? null) : "" }));
  }
  return spec.edges.map((e) => ({ label: `${name(e.from)} ${e.kind === "covariance" ? "↔" : "→"} ${name(e.to)}`, b: e.est?.b != null ? efmt(e.est.b).replace("-", "−") : "—",
    ci: e.est?.se == null ? (lang === "zh" ? "固定" : "fixed") : `${efmt(e.est?.ll).replace("-", "−")}, ${efmt(e.est?.ul).replace("-", "−")}`,
    p: e.est?.p == null ? "" : e.est.p < 0.001 ? "< 0.001" : e.est.p.toFixed(3) }));
}

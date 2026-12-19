// Publication figure of a ChartSpec (Chart Kit): black on white, column sizes, grayscale series told apart by line
// pattern and marker shape, gs13 bands, four bar fills (gs8, black, white with black edge, gs13). A pure function of
// (spec, view, lang, size); the Stata twin is src/stata_apps/kit/chart_export.py (figure_code), same look.
import type { ChartSpec, ChartView, Layer, PointIntervalSpec, Txt, XYSpec } from "../kit/types";
import { bandRuns } from "../chartkit/chartB";
import { boxFigure, facetFigure, heatmapFigure, nodeEdgeFigure, pieFigure } from "./chartB";
import { axisTitles, errorBar, errorBarH, gappedLine, legend, marker, notes as noteLines, svgOpen, vRef, hRef, categoryAxisY, type PlotFrame } from "./svg";
import { esc, FIG_FONTS, FIG_SIZES, figStyle, niceTicks, r2, type FigLang, type FigSize, type Figure } from "./theme";

/** Bar fills of series 0..3 (Stata: gs8, black, white, gs13). */
export const BAR_FILLS = ["#808080", "#000000", "#ffffff", "#d0d0d0"];
export const BAND_FILL = "#d0d0d0";
/** Overlaid data / CI bands of groups 0..3 in the paper figure: greys with a fill opacity, so overlaps stay visible. */
export const BAND_GREYS = ["#a0a0a0", "#c8c8c8", "#b0b0b0", "#dadada"];
export const BAND_OPACITY = 0.3;

const pick = (t: Txt | null | undefined, lang: FigLang) => (t ? t[lang] || t.en : "");
const fmt = (v: number, d: number) => v.toFixed(d).replace("-", "−");

function frame(size: FigSize, o: { ml: number; xmin: number; xspan: number; yMin: number; yMax: number; notes: number; legendRows?: number }): PlotFrame {
  const z = FIG_SIZES[size];
  const W = z.w * 72, H = z.h * 72;
  const mt = 6, mr = 8;
  const noteH = o.notes * z.note * 1.3;
  const mb = 4 + z.tick + 5 + z.title * 1.15 + 5 + noteH + (o.legendRows ? o.legendRows * z.tick * 1.45 + 2 : 0);
  const pw = W - o.ml - mr, ph = H - mt - mb;
  return { z, size, W, H, ml: o.ml, mt, pw, ph, noteH, yMin: o.yMin, yMax: o.yMax,
    X: (v) => r2(o.ml + ((v - o.xmin) / (o.xspan || 1)) * pw),
    Y: (v) => r2(mt + (1 - (v - o.yMin) / (o.yMax - o.yMin || 1)) * ph) };
}

function yAxisLeft(f: PlotFrame, ticks: number[], d: number): string[] {
  const axis = `stroke="#000" stroke-width="0.5"`;
  const out = [`<line x1="${r2(f.ml)}" x2="${r2(f.ml)}" y1="${r2(f.mt)}" y2="${r2(f.mt + f.ph)}" ${axis}/>`];
  for (const t of ticks) {
    if (t < f.yMin - 1e-12 || t > f.yMax + 1e-12) continue;
    out.push(`<line x1="${r2(f.ml - 3)}" x2="${r2(f.ml)}" y1="${f.Y(t)}" y2="${f.Y(t)}" ${axis}/>`,
      `<text x="${r2(f.ml - 4.5)}" y="${f.Y(t)}" font-size="${f.z.tick}" text-anchor="end" dominant-baseline="central">${fmt(t, d)}</text>`);
  }
  return out;
}
function xAxisBottom(f: PlotFrame, ticks: { x: number; label: string }[]): string[] {
  const axis = `stroke="#000" stroke-width="0.5"`;
  const y0 = r2(f.mt + f.ph);
  const out = [`<line x1="${r2(f.ml)}" x2="${r2(f.ml + f.pw)}" y1="${y0}" y2="${y0}" ${axis}/>`];
  for (const t of ticks) {
    out.push(`<line x1="${f.X(t.x)}" x2="${f.X(t.x)}" y1="${y0}" y2="${r2(y0 + 3)}" ${axis}/>`,
      `<text x="${f.X(t.x)}" y="${r2(y0 + 4 + f.z.tick)}" font-size="${f.z.tick}" text-anchor="middle">${esc(t.label)}</text>`);
  }
  return out;
}

function figureNote(spec: XYSpec | PointIntervalSpec, lang: FigLang): string {
  const parts: string[] = [];
  const sm = spec.kind === "chart.xy" ? spec.sampling : null;
  if (sm) parts.push(lang === "zh" ? `显示 ${sm.shown.toLocaleString("en-US")} / ${sm.total.toLocaleString("en-US")} 个点（随机抽样）`
    : `Showing ${sm.shown.toLocaleString("en-US")} of ${sm.total.toLocaleString("en-US")} points (random sample)`);
  const fit = spec.kind === "chart.xy" ? spec.fit : null;
  if (fit) parts.push(`${pick(fit.label, lang)}${lang === "zh" ? "，" : ", "}N = ${fit.n != null ? Math.round(fit.n).toLocaleString("en-US") : "?"}`);
  else if (spec.provenance.sample.n != null) parts.push(`N = ${Math.round(spec.provenance.sample.n).toLocaleString("en-US")}`);
  return parts.join(lang === "zh" ? "；" : "; ");
}

function range(vals: number[], zero: boolean): [number, number] {
  const v = vals.filter((x) => Number.isFinite(x));
  let lo = Math.min(...v), hi = Math.max(...v);
  if (zero) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
  if (!(hi > lo)) { lo -= 1; hi += 1; }
  return [lo, hi];
}

export type LegendCorner = "tl" | "tr" | "bl" | "br" | "below";
/** the corner of the plot where the legend covers the fewest drawn data points (top-left on a tie, the
 *  previous fixed place). Points of every drawn line / scatter / spike and both edges of every band, in data
 *  coordinates normalised to their own extent; the legend box is estimated from the number and length of the
 *  labels. When even the best corner covers more than 2% of the points (and more than two), the legend goes below
 *  the plot instead. Categorical x keeps top-left. Twin: chart_export.legend_corner (the Stata PDF uses the same). */
export function legendCorner(spec: XYSpec, view: ChartView, lang: FigLang): LegendCorner {
  if (spec.x.type === "category") return "tl";
  const layers = spec.layers.filter((L) => !(L.type === "band" && (L.role === "fit_ci" || L.role === "ci") && !view.show_ci) && !((L.type === "scatter" || (L.type === "line" && L.role === "data")) && spec.fit && !view.show_data));
  const pts: [number, number][] = [];
  const labels: string[] = [];
  for (const L of layers) {
    const lab = pick(L.label, lang);
    if (L.type === "band") { if (lab) labels.push(lab); L.pts.forEach((p) => { if (p[1] != null) pts.push([p[0], p[1]]); if (p[2] != null) pts.push([p[0], p[2]]); }); }
    else if (L.type === "line" || L.type === "scatter" || L.type === "spike") { if (lab) labels.push(lab); L.pts.forEach((p) => { if (p[1] != null) pts.push([p[0], p[1]]); }); }
  }
  if (labels.length < 2 || !pts.length) return "tl";
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const w = Math.min(0.55, 0.1 + 0.03 * Math.max(...labels.map((l) => l.length))), h = Math.min(0.6, 0.09 * labels.length);
  const nx = pts.map(([x, y]) => [x1 > x0 ? (x - x0) / (x1 - x0) : 0.5, y1 > y0 ? (y - y0) / (y1 - y0) : 0.5]);
  const inside = (c: LegendCorner) => nx.filter(([x, y]) => (c[1] === "l" ? x <= w : x >= 1 - w) && (c[0] === "t" ? y >= 1 - h : y <= h)).length;
  let best: LegendCorner = "tl", n = inside("tl");
  for (const c of ["tr", "bl", "br"] as LegendCorner[]) { const k = inside(c); if (k < n) { best = c; n = k; } }
  return n > Math.max(2, 0.02 * pts.length) ? "below" : best;
}

/** A line chart's raw observations (no mean / sum / median per x) drawn under a fitted curve (twin: chart_export). */
export const rawUnderFit = (spec: XYSpec, L: Layer) =>
  L.type === "line" && L.role === "data" && !!spec.fit && spec.recipe === "line" && ((spec.args?.stat as string | undefined) ?? "none") === "none";

/** Paper figure of an XY chart. */
export function xyFigure(spec: XYSpec, view: ChartView, lang: FigLang, size: FigSize): Figure {
  const z = FIG_SIZES[size];
  const cats = spec.x.type === "category" ? spec.x.categories ?? [] : [];
  const catPos = new Map(cats.map((c, i) => [c.key, i + 1]));
  const layers = spec.layers.filter((L) => !(L.type === "band" && (L.role === "fit_ci" || L.role === "ci") && !view.show_ci) && !((L.type === "scatter" || (L.type === "line" && L.role === "data")) && spec.fit && !view.show_data));
  const ys: number[] = [], xs: number[] = [];
  for (const L of layers) {
    if (L.type === "band") L.pts.forEach((p) => { xs.push(p[0]); if (p[1] != null) ys.push(p[1]); if (p[2] != null) ys.push(p[2]); });
    else if (L.type === "spike") L.pts.forEach((p) => { xs.push(p[0]); ys.push(L.base); if (p[1] != null) ys.push(p[1]); });
    else if (L.type === "rect") L.bars.forEach((b) => { xs.push(b.x0, b.x1); ys.push(b.y); });
    else if (L.type === "bar") L.bars.forEach((b) => { if (b.y != null) ys.push(b.y); if (view.show_ci && b.lo != null) ys.push(b.lo, b.hi!); });
    else L.pts.forEach((p) => { xs.push(p[0]); if (p[1] != null) ys.push(p[1]); });
  }
  const zero = spec.recipe === "histogram" || spec.recipe === "bar" || spec.recipe === "density" || spec.recipe === "area" || spec.recipe === "spike";
  const [ylo, yhi] = range(ys, zero);
  const yt = niceTicks(ylo, yhi);
  const yMin = Math.min(ylo, yt.ticks[0]), yMax = Math.max(yhi, yt.ticks[yt.ticks.length - 1]);
  let xmin: number, xspan: number, xticks: { x: number; label: string }[];
  if (cats.length) { xmin = 0.5; xspan = cats.length; xticks = cats.map((c, i) => ({ x: i + 1, label: pick(c.label, lang) })); }
  else {
    const [a, b] = range(xs, false);
    const t = niceTicks(a, b);
    xmin = Math.min(a, t.ticks[0]); xspan = Math.max(b, t.ticks[t.ticks.length - 1]) - xmin;
    xticks = t.ticks.map((x) => ({ x, label: fmt(x, t.decimals) }));
  }
  const note = figureNote(spec, lang);
  const tickW = Math.max(...yt.ticks.map((t) => fmt(t, yt.decimals).length)) * z.tick * 0.56;
  const corner = legendCorner(spec, view, lang);
  const legendCols = 3;
  const f = frame(size, { ml: z.title * 1.25 + 4 + tickW + 6, xmin, xspan, yMin, yMax, notes: note ? 1 : 0,
    legendRows: corner === "below" ? Math.ceil(layers.filter((L) => pick(L.label, lang)).length / legendCols) : 0 });
  const out = [svgOpen(f, FIG_FONTS[lang])];
  const bars = layers.filter((L) => L.type === "bar");
  const order = layers.slice().sort((a, b) => rank(a) - rank(b));
  const keyed: { label: string; style: ReturnType<typeof figStyle>; band?: { fill: string; opacity: number }; point?: boolean }[] = [];
  let bandI = 0;
  for (const L of order) {
    const st = figStyle(L.style);
    if (L.type === "band" && L.role !== "fit_ci") {
      const runs = bandRuns(L.pts, !!L.step || (view.step && L.role === "data"));
      const area = L.role === "area";
      // overlaid bands (several groups) are translucent grey fills, darker for the first group; the curves keep
      // their line patterns and markers, so black-and-white print still tells the groups apart
      const outline = !area && view.outline;
      for (const run of runs) {
        const up = run.map((p) => `${f.X(p[0])},${f.Y(p[2])}`), lo = run.map((p) => `${f.X(p[0])},${f.Y(p[1])}`);
        if (!outline) out.push(`<polygon data-role="${area ? "area" : "band"}" points="${[...up, ...lo.slice().reverse()].join(" ")}" fill="${area ? BAR_FILLS[Math.min(L.style, 3)] : BAND_GREYS[Math.min(bandI, 3)]}"${area ? "" : ` fill-opacity="${BAND_OPACITY}"`} stroke="${area ? "#000000" : "none"}" stroke-width="${area ? z.lw : 0}"/>`);
        else {
          const dash = bandI > 0 ? ` stroke-dasharray="3.2 2"` : "";
          out.push(`<polyline data-role="band-edge" points="${up.join(" ")}" fill="none" stroke="${st.color}" stroke-width="${r2(z.lw * 0.8)}"${dash}/>`,
            `<polyline data-role="band-edge" points="${lo.join(" ")}" fill="none" stroke="${st.color}" stroke-width="${r2(z.lw * 0.8)}"${dash}/>`);
        }
      }
      keyed.push({ label: pick(L.label, lang), style: area ? { ...st, color: BAR_FILLS[Math.min(L.style, 3)] } : st,
        band: area || outline ? undefined : { fill: BAND_GREYS[Math.min(bandI, 3)], opacity: BAND_OPACITY } });
      if (!area) bandI++;
      continue;
    }
    if (L.type === "spike") {
      for (const p of L.pts) if (p[1] != null) out.push(`<line data-role="spike" x1="${f.X(p[0])}" x2="${f.X(p[0])}" y1="${f.Y(L.base)}" y2="${f.Y(p[1])}" stroke="#000000" stroke-width="${z.lw}"/>`);
      continue;
    }
    if (L.type === "band") {
      const up = L.pts.map((p) => `${f.X(p[0])},${f.Y(p[2] as number)}`), lo = L.pts.slice().reverse().map((p) => `${f.X(p[0])},${f.Y(p[1] as number)}`);
      out.push(`<polygon data-role="band" points="${[...up, ...lo].join(" ")}" fill="${BAND_FILL}" stroke="none"/>`);
    } else if (L.type === "rect") {
      for (const b of L.bars) out.push(`<rect data-role="bin" x="${f.X(b.x0)}" y="${f.Y(Math.max(b.y, 0))}" width="${r2(f.X(b.x1) - f.X(b.x0))}" height="${r2(Math.abs(f.Y(0) - f.Y(b.y)))}" fill="#ffffff" stroke="#000000" stroke-width="${z.lw}"/>`);
    } else if (L.type === "bar") {
      const j = bars.indexOf(L), n = bars.length, bw = 0.8 / n;
      const fill = BAR_FILLS[Math.min(L.style, 3)];
      for (const b of L.bars) {
        const p = catPos.get(b.cat);
        if (p == null || b.y == null) continue;
        const cx = p + (j - (n - 1) / 2) * bw;
        const x0 = f.X(cx - bw * 0.46), x1 = f.X(cx + bw * 0.46);
        out.push(`<rect data-role="bar" x="${x0}" y="${f.Y(Math.max(b.y, 0))}" width="${r2(x1 - x0)}" height="${r2(Math.abs(f.Y(0) - f.Y(b.y)))}" fill="${fill}" stroke="#000000" stroke-width="${z.lw}"/>`);
        if (view.show_ci && b.lo != null && b.hi != null) out.push(errorBar(f, f.X(cx), b.lo, b.hi, { color: "#000000", dash: "", marker: "circle" }, 'data-role="ci"'));
      }
      if (n > 1) keyed.push({ label: pick(L.label, lang), style: { ...st, color: fill } });
    } else if (L.type === "scatter" || rawUnderFit(spec, L)) {
      // raw observations under a fitted curve are points, as in the panel (a line through them is a zigzag)
      for (const p of L.pts) if (p[1] != null) out.push(marker(f, "circle", f.X(p[0]), f.Y(p[1]), "#ffffff", st.color, 'data-role="pt"').replace(/r="[\d.]+"/, `r="${r2(z.ms * 0.32)}"`));
      keyed.push({ label: pick(L.label, lang), style: st, point: true });
    } else {
      const s = L.role === "normal" ? { ...figStyle(1), dash: "3.2 2" } : st;
      const pts = L.step ? L.pts.flatMap((p, i) => (i + 1 < L.pts.length && p[1] != null ? [p, [L.pts[i + 1][0], p[1]] as typeof p] : [p])) : L.pts;
      out.push(...gappedLine(f, pts.map((p) => (p[1] == null ? null : [f.X(p[0]), f.Y(p[1])] as [number, number])), s).map((x) => x.replace("<polyline", `<polyline data-role="${L.role}"`)));
      keyed.push({ label: pick(L.label, lang), style: s });
    }
  }
  for (const r of spec.ref.y) out.push(...hRef(f, r.v, "ref-y"));
  for (const r of spec.ref.x) out.push(vRef(f, r.v, "ref-x"));
  out.push(...yAxisLeft(f, yt.ticks, yt.decimals), ...xAxisBottom(f, xticks), ...axisTitles(f, pick(spec.x.title, lang), pick(spec.y.title, lang)));
  if (keyed.length > 1) out.push(...legend(f, keyed, corner, legendCols));
  if (note) out.push(...noteLines(f, [note]));
  out.push("</svg>");
  return { svg: out.join("\n"), widthIn: z.w, heightIn: z.h };
}
const rank = (L: Layer) => (L.type === "band" ? 0 : L.type === "rect" || L.type === "bar" || L.type === "spike" ? 1 : L.type === "scatter" ? 2 : 3);

/** Paper figure of a point-and-interval chart (horizontal: categories on the left, top to bottom). */
export function pointIntervalFigure(spec: PointIntervalSpec, view: ChartView, lang: FigLang, size: FigSize): Figure {
  const z = FIG_SIZES[size];
  const k = spec.categories.length, n = spec.series.length;
  const step = n > 1 ? Math.min(0.22, 0.6 / (n - 1)) : 0;
  const vals: number[] = [];
  spec.series.forEach((s) => s.pts.forEach((p) => { if (p.b != null) vals.push(p.b); if (view.show_ci && p.lo != null) vals.push(p.lo, p.hi!); }));
  if (spec.ref != null) vals.push(spec.ref);
  const [lo, hi] = range(vals, false);
  const t = niceTicks(lo, hi);
  const vmin = Math.min(lo, t.ticks[0]), vmax = Math.max(hi, t.ticks[t.ticks.length - 1]);
  const note = figureNote(spec, lang);
  const h = view.orientation === "h";
  const labs = spec.categories.map((c) => pick(c.label, lang));
  let f: PlotFrame;
  const out: string[] = [];
  if (h) {
    const labW = Math.max(...labs.map((l) => l.length)) * z.tick * (lang === "zh" ? 0.95 : 0.52);
    f = frame(size, { ml: Math.min(labW + 10, z.w * 72 * 0.45), xmin: vmin, xspan: vmax - vmin, yMin: 0.5, yMax: k + 0.5, notes: note ? 1 : 0 });
    const Yc = (pos: number) => r2(f.mt + ((pos - 0.5) / k) * f.ph);
    out.push(svgOpen(f, FIG_FONTS[lang]));
    if (spec.ref != null) out.push(vRef(f, spec.ref, "ref").replace('stroke-dasharray="3 2"', 'stroke="#a0a0a0"'));
    spec.series.forEach((s, j) => {
      const st = figStyle(j);
      const off = (j - (n - 1) / 2) * step;
      s.pts.forEach((p, i) => {
        if (p.b == null) return;
        const y = Yc(i + 1 + off);
        if (view.show_ci && p.lo != null && p.hi != null) out.push(errorBarH(f, y, p.lo, p.hi, st, 'data-role="ci"'));
        out.push(marker(f, st.marker, f.X(p.b), y, st.color, st.color, 'data-role="est"'));
      });
    });
    const axis = `stroke="#000" stroke-width="0.5"`;
    out.push(`<line x1="${r2(f.ml)}" x2="${r2(f.ml)}" y1="${r2(f.mt)}" y2="${r2(f.mt + f.ph)}" ${axis}/>`);
    out.push(...categoryAxisY(f, labs.map((l, i) => ({ y: Yc(i + 1), label: l }))));
    out.push(...xAxisBottom(f, t.ticks.map((x) => ({ x, label: fmt(x, t.decimals) }))));
    out.push(...axisTitles(f, pick(spec.value_title, lang), ""));
  } else {
    const tickW = Math.max(...t.ticks.map((x) => fmt(x, t.decimals).length)) * z.tick * 0.56;
    f = frame(size, { ml: z.title * 1.25 + 4 + tickW + 6, xmin: 0.5, xspan: k, yMin: vmin, yMax: vmax, notes: note ? 1 : 0 });
    out.push(svgOpen(f, FIG_FONTS[lang]));
    if (spec.ref != null) out.push(...hRef(f, spec.ref, "ref"));
    spec.series.forEach((s, j) => {
      const st = figStyle(j);
      const off = (j - (n - 1) / 2) * step;
      s.pts.forEach((p, i) => {
        if (p.b == null) return;
        const x = f.X(i + 1 + off);
        if (view.show_ci && p.lo != null && p.hi != null) out.push(errorBar(f, x, p.lo, p.hi, st, 'data-role="ci"'));
        out.push(marker(f, st.marker, x, f.Y(p.b), st.color, st.color, 'data-role="est"'));
      });
    });
    out.push(...yAxisLeft(f, t.ticks, t.decimals), ...xAxisBottom(f, labs.map((l, i) => ({ x: i + 1, label: l }))));
    out.push(...axisTitles(f, "", pick(spec.value_title, lang)));
  }
  if (n > 1) out.push(...legend(f, spec.series.map((s, j) => ({ label: pick(s.label, lang), style: figStyle(j) }))));
  if (note) out.push(...noteLines(f, [note]));
  out.push("</svg>");
  return { svg: out.join("\n"), widthIn: z.w, heightIn: z.h };
}

export function chartFigure(spec: ChartSpec, view: ChartView, lang: FigLang, size: FigSize): Figure {
  switch (spec.kind) {
    case "chart.xy": return xyFigure(spec, view, lang, size);
    case "chart.point_interval": return pointIntervalFigure(spec, view, lang, size);
    case "chart.box": return boxFigure(spec, view, lang, size);
    case "chart.heatmap": return heatmapFigure(spec, view, lang, size);
    case "chart.pie": return pieFigure(spec, view, lang, size);
    case "chart.node_edge": return nodeEdgeFigure(spec, view, lang, size);
    case "chart.facet": return facetFigure(spec, view, lang, size, xyFigure);
  }
}

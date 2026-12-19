// Publication figure of an event study: a hand-written SVG, separate from the
// interactive panel chart. Generic look (sizes, axes, grayscale overlays, PNG dpi) comes from ./pubfig; this
// module only knows event-study things. Same rules as the Stata code in src/stata_apps/figure.py:
//  white background, no title (the paper's caption carries it), axis titles, base period as a hollow marker
//  and named in the note as normalised to 0, omitted / not estimable periods NOT drawn (never 0) and listed in
//  the note, binned endpoints labelled ≤−k / ≥k, dashed line at treatment onset, zero line, capped error bars,
//  an overlaid baseline told apart by line pattern AND marker shape (readable in grayscale), font sizes for a
//  single (3.5 in) or double (7 in) column. Units inside the SVG are points (1/72 in).
import type { PlotPoint } from "./Chart";
import {
  axes, axisTitles, errorBar, FIG_FONTS, figStyle, gappedLine, hRef, legend, marker, minus, niceTicks, notes as noteLines,
  plotFrame, svgOpen, titleText, vRef, type FigLang, type FigSize, type Figure,
} from "./pubfig";

// generic parts, re-exported for existing callers (FigureExport, tests)
export { FIG_SIZES, niceTicks, pngInfo, pngWithDpi, renderPng, toBase64 } from "./pubfig";
export type { FigLang, FigSize, Figure } from "./pubfig";

const TEXT = {
  en: {
    x: "Periods relative to treatment",
    y: (l: number) => `Coefficient and ${l}% CI`,
    base: (b: string, n: number) => `Hollow marker${n > 1 ? "s" : ""}: base period (t = ${b}), normalized to 0.`,
    omitted: (ks: string) => `Not estimable, not plotted: t = ${ks}.`,
    title: "Figure 1. Dynamic treatment effects (event-study estimates)",
  },
  zh: {
    x: "相对处理时间",
    y: (l: number) => `系数与 ${l}% 置信区间`,
    base: (b: string, _n?: number) => `空心标记：基期（t = ${b}），归一化为 0。`,
    omitted: (ks: string) => `不可估计、未画出：t = ${ks}。`,
    title: "图 1　动态处理效应（事件研究估计）",
  },
};

export interface FigureSeries {
  label: string;
  points: PlotPoint[];
}

export interface FigureOptions {
  size: FigSize;
  lang: FigLang;
  level: number;
  range: [number, number];
  /** Export option: a "Figure 1. …" title above the plot. Off by default (the caption carries it). */
  title?: boolean;
}

/** Text of the tick at k: binned endpoints as ≤−k / ≥k (only when binned), true minus signs. */
function tickText(k: number, s: FigureSeries[]): string {
  const p = s[0]?.points.find((q) => q.rel_time === k);
  return p?.binnedLabel ?? minus(k);
}

export function buildFigureSvg(series: FigureSeries[], o: FigureOptions): Figure {
  const T = TEXT[o.lang];
  const [x0, x1] = o.range;
  const inRange = (p: PlotPoint) => p.rel_time >= x0 && p.rel_time <= x1;
  const n = series.length;
  const offset = (j: number) => (n === 1 ? 0 : j === 0 ? -0.1 : 0.1);

  // y extent from what is drawn (+ 0)
  let lo = 0;
  let hi = 0;
  for (const s of series) {
    for (const p of s.points.filter(inRange)) {
      for (const v of [p.coef, p.lo, p.hi]) {
        if (v != null && Number.isFinite(v)) {
          lo = Math.min(lo, v);
          hi = Math.max(hi, v);
        }
      }
    }
  }
  const { ticks, decimals } = niceTicks(lo, hi);
  const yMin = Math.min(ticks[0], lo);
  const yMax = Math.max(ticks[ticks.length - 1], hi);

  // notes
  const base = series[0]?.points.find((p) => p.isBase);
  const omitted = series[0]?.points.filter((p) => inRange(p) && p.omitted).map((p) => minus(p.rel_time)) ?? [];
  const notes = [T.base(minus(base?.rel_time ?? -1), n)];
  if (omitted.length) notes.push(T.omitted(omitted.join(", ")));

  const f = plotFrame({ size: o.size, x: { min: x0 - 0.6, span: x1 - x0 + 1.2 }, yMin, yMax, yTicks: ticks, decimals, notes: notes.length, title: !!o.title });
  const { X, Y } = f;
  const out: string[] = [svgOpen(f, FIG_FONTS[o.lang])];
  // reference lines first (under the data): zero, treatment onset between −1 and 0
  if (o.title) out.push(titleText(f, T.title));
  out.push(...hRef(f, 0, "zero"));
  if (x0 <= -1 && x1 >= 0) out.push(vRef(f, -0.5, "onset"));
  const xTicks = [] as { x: number; label: string; attrs: string }[];
  for (let k = x0; k <= x1; k++) xTicks.push({ x: k, label: tickText(k, series), attrs: `data-tick="${k}"` });
  out.push(...axes(f, ticks, decimals, xTicks));
  out.push(...axisTitles(f, T.x, T.y(o.level)));

  // data: per series error bars, connecting line (broken at omitted periods), markers
  series.forEach((s, j) => {
    const st = figStyle(j);
    const pts = s.points.filter(inRange).sort((a, b) => a.rel_time - b.rel_time);
    const g: string[] = [`<g data-series="${j + 1}">`];
    for (const p of pts) {
      if (p.isBase || p.omitted || p.coef == null || p.lo == null || p.hi == null) continue;
      g.push(errorBar(f, X(p.rel_time + offset(j)), p.lo, p.hi, st, `data-ci="${p.rel_time}"`));
    }
    g.push(...gappedLine(f, pts.map((p) => (p.coef == null ? null : [X(p.rel_time + offset(j)), Y(p.coef)] as [number, number])), st));
    for (const p of pts) {
      if (p.coef == null) continue; // omitted: no marker at all
      const attrs = `data-k="${p.rel_time}" data-base="${p.isBase ? 1 : 0}"`;
      g.push(marker(f, st.marker, X(p.rel_time + offset(j)), Y(p.coef), p.isBase ? "#ffffff" : st.color, st.color, attrs));
    }
    g.push("</g>");
    out.push(...g);
  });

  // legend (only with an overlay): top-left inside the plot
  if (n > 1) out.push(...legend(f, series.map((s, j) => ({ label: s.label, style: figStyle(j) }))));
  out.push(...noteLines(f, notes));
  out.push(`</svg>`);
  return { svg: out.join("\n"), widthIn: f.z.w, heightIn: f.z.h };
}

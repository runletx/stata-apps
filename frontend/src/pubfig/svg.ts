// SVG building blocks of a publication figure (generic): the plot frame (margins, scales), left + bottom axes
// with outward ticks, axis titles, reference lines, capped error bars, connected estimates broken at gaps,
// markers, an in-plot legend and notes. An app's figure module (e.g. ../figure.ts for event studies) decides
// what to draw; these functions decide how it looks.
import { esc, FIG_SIZES, r2, type FigDims, type FigSeriesStyle, type FigSize, type MarkerKind } from "./theme";

export interface PlotFrame {
  z: FigDims;
  size: FigSize;
  W: number; H: number;
  ml: number; mt: number; pw: number; ph: number; noteH: number;
  X: (v: number) => number;
  Y: (v: number) => number;
  yMin: number; yMax: number;
}

/** Margins and scales. x: data units [min, min + span]; y: [yMin, yMax]; room for `notes` note lines. */
export function plotFrame(o: { size: FigSize; x: { min: number; span: number }; yMin: number; yMax: number;
  yTicks: number[]; decimals: number; notes: number; title?: boolean }): PlotFrame {
  const z = FIG_SIZES[o.size];
  const W = z.w * 72;
  const H = z.h * 72;
  const tickW = Math.max(...o.yTicks.map((t) => t.toFixed(o.decimals).length)) * z.tick * 0.56;
  const ml = z.title * 1.25 + 4 + tickW + 6;
  const mr = 6;
  const mt = o.title ? 6 + z.title * 1.25 * 1.6 : 6;
  const noteH = o.notes * z.note * 1.3;
  const mb = 4 + z.tick + 5 + z.title * 1.15 + 5 + noteH;
  const pw = W - ml - mr;
  const ph = H - mt - mb;
  const { yMin, yMax } = o;
  return {
    z, size: o.size, W, H, ml, mt, pw, ph, noteH, yMin, yMax,
    X: (v) => r2(ml + ((v - o.x.min) / o.x.span) * pw),
    Y: (v) => r2(mt + (1 - (v - yMin) / (yMax - yMin || 1)) * ph),
  };
}

export const svgOpen = (f: PlotFrame, font: string) =>
  `<svg xmlns="http://www.w3.org/2000/svg" width="${f.z.w}in" height="${f.z.h}in" viewBox="0 0 ${r2(f.W)} ${r2(f.H)}" ` +
  `font-family="${esc(font)}" fill="#000000" data-size="${f.size}">\n<rect width="100%" height="100%" fill="#ffffff"/>`;

/** Horizontal reference line at y (zero line), only when y is inside the drawn range. */
export function hRef(f: PlotFrame, y: number, role: string): string[] {
  if (!(f.yMin <= y && f.yMax >= y)) return [];
  return [`<line data-role="${role}" x1="${r2(f.ml)}" x2="${r2(f.ml + f.pw)}" y1="${f.Y(y)}" y2="${f.Y(y)}" stroke="#a0a0a0" stroke-width="${f.z.lw * 0.8}"/>`];
}

/** Dashed vertical reference line at x (e.g. treatment onset). */
export const vRef = (f: PlotFrame, x: number, role: string) =>
  `<line data-role="${role}" x1="${f.X(x)}" x2="${f.X(x)}" y1="${r2(f.mt)}" y2="${r2(f.mt + f.ph)}" stroke="#555" stroke-width="${f.z.lw * 0.8}" stroke-dasharray="3 2"/>`;

/** Left + bottom axes, y ticks (true minus signs, fixed decimals) and x ticks with given labels. */
export function axes(f: PlotFrame, yTicks: number[], decimals: number, xTicks: { x: number; label: string; attrs?: string }[]): string[] {
  const out: string[] = [];
  const axis = `stroke="#000" stroke-width="0.5"`;
  out.push(`<line x1="${r2(f.ml)}" x2="${r2(f.ml)}" y1="${r2(f.mt)}" y2="${r2(f.mt + f.ph)}" ${axis}/>`);
  out.push(`<line x1="${r2(f.ml)}" x2="${r2(f.ml + f.pw)}" y1="${r2(f.mt + f.ph)}" y2="${r2(f.mt + f.ph)}" ${axis}/>`);
  for (const t of yTicks) {
    if (t < f.yMin - 1e-12 || t > f.yMax + 1e-12) continue;
    out.push(`<line x1="${r2(f.ml - 3)}" x2="${r2(f.ml)}" y1="${f.Y(t)}" y2="${f.Y(t)}" ${axis}/>`);
    out.push(`<text x="${r2(f.ml - 4.5)}" y="${f.Y(t)}" font-size="${f.z.tick}" fill="#000000" text-anchor="end" dominant-baseline="central">${t.toFixed(decimals).replace("-", "−")}</text>`);
  }
  for (const t of xTicks) {
    out.push(`<line x1="${f.X(t.x)}" x2="${f.X(t.x)}" y1="${r2(f.mt + f.ph)}" y2="${r2(f.mt + f.ph + 3)}" ${axis}/>`);
    out.push(`<text ${t.attrs ? t.attrs + " " : ""}x="${f.X(t.x)}" y="${r2(f.mt + f.ph + 4 + f.z.tick)}" font-size="${f.z.tick}" text-anchor="middle">${esc(t.label)}</text>`);
  }
  return out;
}

export function axisTitles(f: PlotFrame, xTitle: string, yTitle: string): string[] {
  const xTitleY = r2(f.mt + f.ph + 4 + f.z.tick + 5 + f.z.title * 0.9);
  return [`<text x="${r2(f.ml + f.pw / 2)}" y="${xTitleY}" font-size="${f.z.title}" text-anchor="middle">${esc(xTitle)}</text>`,
    `<text transform="translate(${r2(f.z.title + 1)} ${r2(f.mt + f.ph / 2)}) rotate(-90)" font-size="${f.z.title}" text-anchor="middle">${esc(yTitle)}</text>`];
}

/** Marker (diameter z.ms): filled, or hollow with fill="#ffffff". */
export function marker(f: PlotFrame, kind: MarkerKind, cx: number, cy: number, fill: string, stroke: string, attrs: string): string {
  const ms = f.z.ms;
  if (kind === "diamond") {
    const h = r2(ms * 0.62);
    return `<path ${attrs} d="M${cx} ${r2(cy - h)} L${r2(cx + h)} ${cy} L${cx} ${r2(cy + h)} L${r2(cx - h)} ${cy} Z" fill="${fill}" stroke="${stroke}" stroke-width="${f.z.lw}"/>`;
  }
  if (kind === "square") {
    const h = r2(ms * 0.45);
    return `<rect ${attrs} x="${r2(cx - h)}" y="${r2(cy - h)}" width="${r2(2 * h)}" height="${r2(2 * h)}" fill="${fill}" stroke="${stroke}" stroke-width="${f.z.lw}"/>`;
  }
  return kind === "circle"
    ? `<circle ${attrs} cx="${cx}" cy="${cy}" r="${r2(ms / 2)}" fill="${fill}" stroke="${stroke}" stroke-width="${f.z.lw}"/>`
    : `<path ${attrs} d="M${cx} ${r2(cy - ms * 0.6)} L${r2(cx + ms * 0.55)} ${r2(cy + ms * 0.4)} L${r2(cx - ms * 0.55)} ${r2(cy + ms * 0.4)} Z" fill="${fill}" stroke="${stroke}" stroke-width="${f.z.lw}"/>`;
}

/** Capped error bar from lo to hi at x (screen x, data y). */
export function errorBar(f: PlotFrame, x: number, lo: number, hi: number, st: FigSeriesStyle, attrs: string): string {
  const c = 1.8;
  return `<path ${attrs} d="M${x} ${f.Y(lo)} V${f.Y(hi)} M${r2(x - c)} ${f.Y(lo)} H${r2(x + c)} M${r2(x - c)} ${f.Y(hi)} H${r2(x + c)}" stroke="${st.color}" stroke-width="${f.z.lw}" fill="none"/>`;
}

/** Horizontal capped interval from lo to hi (data x) at screen y (coefficient plots, names on the y axis). */
export function errorBarH(f: PlotFrame, y: number, lo: number, hi: number, st: FigSeriesStyle, attrs: string): string {
  const c = 1.8;
  return `<path ${attrs} d="M${f.X(lo)} ${y} H${f.X(hi)} M${f.X(lo)} ${r2(y - c)} V${r2(y + c)} M${f.X(hi)} ${r2(y - c)} V${r2(y + c)}" stroke="${st.color}" stroke-width="${f.z.lw}" fill="none"/>`;
}

/** Category labels on the left axis (variable names), one per screen y, with outward ticks. */
export function categoryAxisY(f: PlotFrame, items: { y: number; label: string }[]): string[] {
  const axis = `stroke="#000" stroke-width="0.5"`;
  return items.flatMap((it) => [
    `<line x1="${r2(f.ml - 3)}" x2="${r2(f.ml)}" y1="${it.y}" y2="${it.y}" ${axis}/>`,
    `<text data-role="category" x="${r2(f.ml - 4.5)}" y="${it.y}" font-size="${f.z.tick}" text-anchor="end" dominant-baseline="central">${esc(it.label)}</text>`,
  ]);
}

/** Connected estimates; null breaks the line (a missing estimate is never bridged, never drawn as 0). */
export function gappedLine(f: PlotFrame, pts: ([number, number] | null)[], st: FigSeriesStyle): string[] {
  const out: string[] = [];
  let seg: string[] = [];
  const flush = () => {
    if (seg.length > 1) out.push(`<polyline points="${seg.join(" ")}" fill="none" stroke="${st.color}" stroke-width="${f.z.lw}"${st.dash ? ` stroke-dasharray="${st.dash}"` : ""}/>`);
    seg = [];
  };
  for (const p of pts) {
    if (p == null) {
      flush();
      continue;
    }
    seg.push(`${p[0]},${p[1]}`);
  }
  flush();
  return out;
}

/** In-plot legend, top left (only meaningful with an overlay). */
export function legend(f: PlotFrame, items: { label: string; style: FigSeriesStyle; band?: { fill: string; opacity: number }; point?: boolean }[],
  corner: "tl" | "tr" | "bl" | "br" | "below" = "tl", cols = 3): string[] {
  const out: string[] = [];
  // the legend goes to the corner chosen by legendCorner (fewest data points under it), or below the plot
  // (under the x-axis title, `cols` per row) when every corner is crowded
  const wide = 20 + Math.max(...items.map((i) => i.label.length)) * f.z.tick * 0.56;
  const below = corner === "below";
  const x0 = below || corner[1] === "l" ? f.ml + 6 : f.ml + f.pw - 6 - wide;
  const rows = below ? Math.ceil(items.length / cols) : items.length;
  const y0 = below ? f.mt + f.ph + 4 + f.z.tick + 5 + f.z.title * 1.15 + 5 + f.z.tick * 0.6
    : corner[0] === "t" ? f.mt + 4 + f.z.tick * 0.6 : f.mt + f.ph - 4 - f.z.tick * 0.6 - (rows - 1) * f.z.tick * 1.45;
  if (corner !== "tl") out.push(`<g data-role="legend" data-corner="${corner}"/>`);
  items.forEach(({ label, style: st, band, point }, j) => {
    const ly = r2(y0 + (below ? Math.floor(j / cols) : j) * f.z.tick * 1.45);
    const lx = r2(below ? x0 + (j % cols) * ((f.pw - 6) / cols) : x0);
    if (point) {  // points (scatter, raw data under a fit) are keyed by the point alone, as Stata's scatter legend
      out.push(marker(f, "circle", r2(lx + 8), ly, "#ffffff", st.color, 'data-legend="point"'));
      out.push(`<text x="${r2(lx + 20)}" y="${ly}" font-size="${f.z.tick}" dominant-baseline="central">${esc(label)}</text>`);
      return;
    }
    if (band) {   // a band is keyed by a filled swatch, not by the line and marker of its curve
      const h = r2(f.z.tick * 0.8);
      out.push(`<rect data-legend="band" x="${lx}" y="${r2(ly - h / 2)}" width="16" height="${h}" fill="${band.fill}" fill-opacity="${band.opacity}" stroke="none"/>`);
      out.push(`<text x="${r2(lx + 20)}" y="${ly}" font-size="${f.z.tick}" dominant-baseline="central">${esc(label)}</text>`);
      return;
    }
    out.push(`<line x1="${lx}" x2="${r2(lx + 16)}" y1="${ly}" y2="${ly}" stroke="${st.color}" stroke-width="${f.z.lw}"${st.dash ? ` stroke-dasharray="${st.dash}"` : ""}/>`);
    out.push(marker(f, st.marker, r2(lx + 8), ly, st.color, st.color, 'data-legend="1"'));
    out.push(`<text x="${r2(lx + 20)}" y="${ly}" font-size="${f.z.tick}" dominant-baseline="central">${esc(label)}</text>`);
  });
  return out;
}

/** Optional figure title above the plot (off by default: the paper's caption usually carries it). */
export const titleText = (f: PlotFrame, text: string) =>
  `<text data-role="title" x="${r2(f.W / 2)}" y="${r2(f.z.title * 1.25 + 4)}" font-size="${r2(f.z.title * 1.25)}" font-weight="bold" text-anchor="middle">${esc(text)}</text>`;

/** Notes under the plot (the paper's caption can repeat or replace them). */
export const notes = (f: PlotFrame, texts: string[]) =>
  texts.map((t, i) => `<text data-role="note" fill="#000000" x="2" y="${r2(f.H - f.noteH + f.z.note * (i + 0.95) * 1.3 - 2)}" font-size="${f.z.note}">${esc(t)}</text>`);

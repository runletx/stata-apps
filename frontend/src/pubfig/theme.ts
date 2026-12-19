// Publication figure theme (generic, any coefficient-style paper figure). Black on white, no title, column
// sizes and point sizes, grayscale overlay styles told apart by line pattern AND marker shape. The Stata twin
// is src/stata_apps/pubfig.py (same sizes and styles). See DESIGN_SYSTEM.md, "Publication Export".

export type FigSize = "single" | "double";
export type FigLang = "en" | "zh";

/** Width / height (in), axis-title / tick / note font sizes (pt), marker diameter and line width (pt). */
export const FIG_SIZES = {
  single: { w: 3.5, h: 2.5, title: 8, tick: 7, note: 6, ms: 3.2, lw: 0.6 },
  double: { w: 7.0, h: 3.6, title: 9, tick: 8, note: 7, ms: 3.8, lw: 0.7 },
} as const;
export type FigDims = (typeof FIG_SIZES)[FigSize];

export type MarkerKind = "circle" | "triangle" | "diamond" | "square";
export interface FigSeriesStyle { color: string; dash: string; marker: MarkerKind }
/** Overlay order (readable in grayscale): 1 solid black + circle, 2 dashed grey + triangle, 3 dotted black +
 *  diamond, 4 dash-dot grey + square. Up to four models in one figure. */
export const FIG_STYLES: FigSeriesStyle[] = [
  { color: "#000000", dash: "", marker: "circle" },
  { color: "#6e6e6e", dash: "3.2 2", marker: "triangle" },
  { color: "#000000", dash: "0.8 1.4", marker: "diamond" },
  { color: "#6e6e6e", dash: "4 1.5 1 1.5", marker: "square" },
];
export const figStyle = (j: number) => FIG_STYLES[Math.min(j, FIG_STYLES.length - 1)];

export const FIG_FONTS: Record<FigLang, string> = {
  en: "Helvetica, Arial, 'Liberation Sans', sans-serif",
  zh: "'Microsoft YaHei', 'PingFang SC', 'Noto Sans CJK SC', 'Source Han Sans SC', sans-serif",
};

/** The finished figure: SVG text in points (1 unit = 1/72 in) and its physical size. */
export interface Figure {
  svg: string;
  widthIn: number;
  heightIn: number;
}

/** True minus sign for negative numbers. */
export const minus = (v: number) => (v < 0 ? `−${-v}` : `${v}`);
export const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
export const r2 = (v: number) => Math.round(v * 100) / 100;

/** ~5 "nice" ticks covering [lo, hi]. */
export function niceTicks(lo: number, hi: number): { ticks: number[]; decimals: number } {
  if (!(hi > lo)) {
    const d = Math.abs(lo) || 1;
    lo -= d / 2;
    hi += d / 2;
  }
  const raw = (hi - lo) / 5;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? 10 * mag;
  const i0 = Math.floor(lo / step + 1e-9);
  const i1 = Math.ceil(hi / step - 1e-9);
  const ticks: number[] = [];
  for (let i = i0; i <= i1; i++) ticks.push(i * step);
  const decimals = Math.max(0, Math.min(4, -Math.floor(Math.log10(step) + 1e-9) + (Math.abs(step / mag - 2.5) < 1e-9 ? 1 : 0)));
  return { ticks, decimals };
}

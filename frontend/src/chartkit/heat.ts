// Heat cells (Chart Kit primitive, first used by Table Kit's correlation heatmap): one colour scale
// for a MatrixSpec, shared by the table's heatmap view and Chart Kit's heatmap kind.
// Diverging scale (reference tk-4): negative = warm brown, zero = neutral grey, positive = indigo-violet,
// three steps each side, a light and a dark set (tokens --heat-n3 … --heat-p3 in design/tokens.css). Sequential
// scale: neutral -> indigo. The ink of a cell (number text) is black or white, whichever contrasts more.
// Colour shows magnitude and sign only; significance is told by stars / p-values in text, never by colour.

export type HeatTheme = "light" | "dark";
export const HEAT_KEYS = ["--heat-n3", "--heat-n2", "--heat-n1", "--heat-0", "--heat-p1", "--heat-p2", "--heat-p3"] as const;

/** Fallbacks = the values in tokens.css (used in tests and when the CSS is not loaded). */
export const HEAT_STOPS: Record<HeatTheme, string[]> = {
  light: ["#b4785c", "#d8ad97", "#efdcd2", "#ececf1", "#d9d8fa", "#aeabf2", "#6763e3"],
  dark: ["#c08a6f", "#7d5442", "#3b2d27", "#26262e", "#2f2d5a", "#4a46a8", "#7f7bf2"],
};
// pure black, so that every colour of a continuous ramp keeps 4.5:1 with one of the two inks (the crossover is √21 ≈ 4.58)
export const INK = { dark: "#000000", light: "#ffffff" };

/** The seven stops of the live theme (tokens), falling back to the constants above. */
const token = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

export function heatStops(theme: HeatTheme): string[] {
  try {
    const live = HEAT_KEYS.map((k) => token(k));
    if (live.every((c) => /^#[0-9a-f]{6}$/i.test(c))) return live;
  } catch { /* no DOM (tests) */ }
  return HEAT_STOPS[theme];
}

function rgb(hex: string): [number, number, number] {
  const h = hex.replace("#", "");
  return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
}
const hex = (c: number[]) => "#" + c.map((x) => Math.round(Math.max(0, Math.min(255, x))).toString(16).padStart(2, "0")).join("");

/** Colour of value v on the scale (domain [lo, hi]); diverging scales are centred on 0. null = no colour. */
export function heatColor(v: number | null | undefined, stops: string[], o: { type?: "diverging" | "sequential"; domain?: [number, number] } = {}): string | null {
  if (v == null || !Number.isFinite(v)) return null;
  const [lo, hi] = o.domain ?? [-1, 1];
  let t: number; // 0..1 along the stops
  if ((o.type ?? "diverging") === "diverging") {
    const m = Math.max(Math.abs(lo), Math.abs(hi)) || 1;
    t = (Math.max(-m, Math.min(m, v)) / m + 1) / 2;
  } else {
    t = hi > lo ? (Math.max(lo, Math.min(hi, v)) - lo) / (hi - lo) : 0;
    t = 0.5 + t / 2; // neutral -> strongest positive
  }
  const x = t * (stops.length - 1);
  const i = Math.min(stops.length - 2, Math.floor(x));
  const f = x - i;
  const a = rgb(stops[i]), b = rgb(stops[i + 1]);
  return hex(a.map((c, k) => c + (b[k] - c) * f));
}

function lum(hexc: string): number {
  const [r, g, b] = rgb(hexc).map((c) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
export function contrast(a: string, b: string): number {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}
/** Black or white ink on a cell colour, whichever reads better. */
export function inkOn(bg: string): string {
  return contrast(bg, INK.dark) >= contrast(bg, INK.light) ? INK.dark : INK.light;
}

/** The legend's swatches (−1 … +1 for a diverging scale). */
export function legendStops(stops: string[], n = 5, o: { type?: "diverging" | "sequential"; domain?: [number, number] } = {}): string[] {
  const [lo, hi] = o.domain ?? [-1, 1];
  return Array.from({ length: n }, (_, i) => heatColor(lo + ((hi - lo) * i) / (n - 1), stops, o)!);
}

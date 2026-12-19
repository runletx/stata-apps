// Categorical colours: pie slices and any chart that needs more than four
// category colours. The four series colours (indigo + three greys) are for overlaid series; eight pie slices in
// indigo and greys could not be told apart. This palette keeps the C3 look (indigo first, muted hues) and alternates
// light and dark hues, so two neighbouring colours differ in lightness *and* hue for normal vision and the three
// colour-vision deficiencies (simulated, OKLab distance >= CAT_MIN_DISTANCE, checked in kit.test.ts). No red / green
// pair, and no hue means anything: colour only tells categories apart (labels name every slice).
// Tokens: --cat-1 … --cat-12 in design/tokens.css (light and dark); the constants below are the same values.

export const CAT_KEYS = Array.from({ length: 12 }, (_, i) => `--cat-${i + 1}`);

export const CAT_COLORS: Record<"light" | "dark", string[]> = {
  light: ["#5b57e6", "#f0b54a", "#157f7a", "#f2a7c3", "#7a4a2a", "#8fcbea", "#3f4350", "#d9cc9e", "#9b3d84", "#b3b7c2", "#8a6a1e", "#c9b8f0"],
  dark: ["#8e8bff", "#f0c060", "#2a9d96", "#f5b8cf", "#b07a4f", "#a6dcf5", "#6c7080", "#e6dcb4", "#c25aa6", "#d0d2da", "#a8862a", "#d4c8ff"],
};

/** Minimum OKLab distance between neighbouring categories (also the last and the first, for pies of 5–12 slices). */
export const CAT_MIN_DISTANCE = 0.12;

const token = (name: string) => {
  try { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); } catch { return ""; }
};

/** The palette of the live theme (tokens), falling back to the constants. */
export function catColors(theme: "light" | "dark" = "light"): string[] {
  const live = CAT_KEYS.map(token);
  return live.every((c) => /^#[0-9a-f]{6}$/i.test(c)) ? live : CAT_COLORS[theme];
}

/** n category colours: the palette in order; beyond 12 the palette repeats (the chart limits stop well before). */
export function categoryColors(palette: string[], n: number): string[] {
  return Array.from({ length: n }, (_, i) => palette[i % palette.length]);
}

// ---------------------------------------------------------------- colour science (tests) ----
const lin = (c: number) => { const v = c / 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
const hexRgb = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));

/** Machado, Oliveira & Fernandes (2009) simulation matrices, severity 1.0, applied to linear RGB. */
export const CVD: Record<"normal" | "deutan" | "protan" | "tritan", number[][] | null> = {
  normal: null,
  deutan: [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.01182, 0.04294, 0.968881]],
  protan: [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
  tritan: [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.3039]],
};

export function oklab(hex: string, cvd: keyof typeof CVD = "normal"): [number, number, number] {
  let l = hexRgb(hex).map(lin);
  const m = CVD[cvd];
  if (m) l = m.map((row) => Math.min(1, Math.max(0, row[0] * l[0] + row[1] * l[1] + row[2] * l[2])));
  const [r, g, b] = l;
  const L = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const M = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const S = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  return [0.2104542553 * L + 0.793617785 * M - 0.0040720468 * S, 1.9779984951 * L - 2.428592205 * M + 0.4505937099 * S,
    0.0259040371 * L + 0.7827717662 * M - 0.808675766 * S];
}

/** Smallest OKLab distance between two colours over normal vision and the three simulated deficiencies. */
export function catDistance(a: string, b: string): number {
  return Math.min(...(Object.keys(CVD) as (keyof typeof CVD)[]).map((k) => {
    const p = oklab(a, k), q = oklab(b, k);
    return Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]);
  }));
}

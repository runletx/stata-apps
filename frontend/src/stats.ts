// Student-t critical values for display-only confidence-level changes.
// CI = b ± invttail(df, (1 - level/100) / 2) · se — the same rule the backend uses (never 1.96).

/** log Γ(x), Lanczos approximation (g = 7, n = 9), |rel. error| < 1e-15 for x > 0. */
export function lnGamma(x: number): number {
  const c = [
    0.99999999999980993, 676.5203681218851, -1259.1392167224028, 771.32342877765313, -176.61502916214059,
    12.507343278686905, -0.13857109526572012, 9.9843695780195716e-6, 1.5056327351493116e-7,
  ];
  if (x < 0.5) return Math.log(Math.PI / Math.sin(Math.PI * x)) - lnGamma(1 - x);
  x -= 1;
  let a = c[0];
  const t = x + 7.5;
  for (let i = 1; i < 9; i++) a += c[i] / (x + i);
  return 0.5 * Math.log(2 * Math.PI) + (x + 0.5) * Math.log(t) - t + Math.log(a);
}

/** Continued fraction for the incomplete beta function (modified Lentz). */
function betaCF(a: number, b: number, x: number): number {
  const TINY = 1e-300;
  let c = 1;
  let d = 1 - ((a + b) * x) / (a + 1);
  if (Math.abs(d) < TINY) d = TINY;
  d = 1 / d;
  let h = d;
  for (let m = 1; m <= 1000; m++) {
    const m2 = 2 * m;
    let aa = (m * (b - m) * x) / ((a + m2 - 1) * (a + m2));
    d = 1 + aa * d;
    if (Math.abs(d) < TINY) d = TINY;
    c = 1 + aa / c;
    if (Math.abs(c) < TINY) c = TINY;
    d = 1 / d;
    h *= d * c;
    aa = (-(a + m) * (a + b + m) * x) / ((a + m2) * (a + m2 + 1));
    d = 1 + aa * d;
    if (Math.abs(d) < TINY) d = TINY;
    c = 1 + aa / c;
    if (Math.abs(c) < TINY) c = TINY;
    d = 1 / d;
    const del = d * c;
    h *= del;
    if (Math.abs(del - 1) < 1e-16) break;
  }
  return h;
}

/** Regularized incomplete beta I_x(a, b). */
export function incBeta(x: number, a: number, b: number): number {
  if (x <= 0) return 0;
  if (x >= 1) return 1;
  const lbt = lnGamma(a + b) - lnGamma(a) - lnGamma(b) + a * Math.log(x) + b * Math.log(1 - x);
  const bt = Math.exp(lbt);
  if (x < (a + 1) / (a + b + 2)) return (bt * betaCF(a, b, x)) / a;
  return 1 - (bt * betaCF(b, a, 1 - x)) / b;
}

/** Upper tail P(T > t) of Student's t with df degrees of freedom (Stata's ttail). */
export function ttail(df: number, t: number): number {
  const x = df / (df + t * t);
  const half = 0.5 * incBeta(x, df / 2, 0.5);
  return t >= 0 ? half : 1 - half;
}

/** Inverse upper tail (Stata's invttail): t such that P(T > t) = p. */
export function invttail(df: number, p: number): number {
  if (!(df > 0) || !(p > 0 && p < 1)) return NaN;
  if (p === 0.5) return 0;
  if (p > 0.5) return -invttail(df, 1 - p);
  // bracket, then bisection to machine precision (monotone, cheap enough for a UI)
  let lo = 0;
  let hi = 1;
  while (ttail(df, hi) > p) {
    hi *= 2;
    if (hi > 1e12) return Infinity;
  }
  for (let i = 0; i < 200; i++) {
    const mid = 0.5 * (lo + hi);
    if (mid === lo || mid === hi) break;
    if (ttail(df, mid) > p) lo = mid;
    else hi = mid;
  }
  return 0.5 * (lo + hi);
}

/** t critical value for a two-sided CI at `level` percent. */
export function tCrit(df: number, level: number): number {
  return invttail(df, (1 - level / 100) / 2);
}

export interface CiPoint {
  rel_time: number;
  coef: number | null;
  lo: number | null;
  hi: number | null;
}

/**
 * Recompute confidence intervals for a new display level from the backend's se and df_r.
 * Returns null when the inference information is insufficient (caller then asks the backend).
 */
export function recomputeCI(
  coefs: { rel_time: number; coef: number | null; se: number | null }[],
  inference: { dist: string; df_r: number | null } | null | undefined,
  level: number,
): { t: number; points: CiPoint[] } | null {
  if (!inference || inference.dist !== "t" || !(typeof inference.df_r === "number" && inference.df_r > 0)) return null;
  const t = tCrit(inference.df_r, level);
  if (!Number.isFinite(t)) return null;
  return { t, points: ciWith(coefs, t) };
}

export function ciWith(coefs: { rel_time: number; coef: number | null; se: number | null }[], t: number): CiPoint[] {
  return coefs.map((c) =>
    c.coef == null || c.se == null
      ? { rel_time: c.rel_time, coef: null, lo: null, hi: null }
      : { rel_time: c.rel_time, coef: c.coef, lo: c.coef - t * c.se, hi: c.coef + t * c.se },
  );
}

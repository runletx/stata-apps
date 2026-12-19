// Turning backend results into what the panel shows (pure functions, unit-tested).
import type { PlotPoint } from "./Chart";
import type { CiPoint } from "./stats";
import type { FitResult, Roles, Spec, Warning } from "./types";
import { pick, STRINGS, type Lang } from "./i18n";

const minus = (v: number) => (v < 0 ? `−${-v}` : `${v}`);

export const OMIT_REASON_ZH: Record<string, string> = {
  no_obs: "估计样本里没有这一期的观测",
  collinear: "和固定效应共线，被 reghdfe 删除",
};
export const OMIT_REASON_EN: Record<string, string> = {
  no_obs: "no observations of this period in the estimation sample",
  collinear: "collinear with the fixed effects, dropped by reghdfe",
};
export const omitReason = (code: string | undefined, lang: Lang) =>
  (lang === "zh" ? OMIT_REASON_ZH : OMIT_REASON_EN)[code ?? ""] ?? STRINGS[lang].notEstimable;

/** Plot points incl. the base period (0, normalised) and omitted periods (null, never 0). */
export function plotPoints(fit: FitResult, ci: CiPoint[], lang: Lang = "zh"): PlotPoint[] {
  const s = fit.spec;
  const byK = new Map(ci.map((c) => [c.rel_time, c]));
  const out: PlotPoint[] = [];
  for (let k = s.lead_min; k <= s.lag_max; k++) {
    if (k === s.base) {
      out.push({ rel_time: k, coef: 0, lo: null, hi: null, isBase: true, omitted: false });
      continue;
    }
    const c = fit.coefficients.find((x) => x.rel_time === k);
    const binnedLabel = c?.binned ? (k === s.lead_min ? `≤${minus(k)}` : `≥${minus(k)}`) : undefined;
    if (!c || c.omitted || c.coef == null) {
      out.push({ rel_time: k, coef: null, lo: null, hi: null, isBase: false, omitted: true, binnedLabel,
                 omittedReason: omitReason(c?.omitted_reason, lang) });
      continue;
    }
    const p = byK.get(k);
    out.push({ rel_time: k, coef: c.coef, lo: p?.lo ?? null, hi: p?.hi ?? null, isBase: false, omitted: false, binnedLabel });
  }
  return out;
}

/**
 * x range of the plot for the result on screen. The display range is set against the *current* spec, but the
 * result on screen can still be an older one (not recorded / error / pending) with another window. An edge of
 * the display range that sits at the window edge means "the whole window": it follows the result's own window,
 * so its binned endpoints (≤−5 / ≥5) are never cut off. A narrower range the user chose is kept.
 */
export function chartRange(fitSpec: { lead_min: number; lag_max: number }, spec: { lead_min: number; lag_max: number },
                           d: { rangeMin: number; rangeMax: number }): [number, number] {
  const lo = d.rangeMin <= spec.lead_min ? fitSpec.lead_min : Math.max(d.rangeMin, fitSpec.lead_min);
  const hi = d.rangeMax >= spec.lag_max ? fitSpec.lag_max : Math.min(d.rangeMax, fitSpec.lag_max);
  return lo <= hi ? [lo, hi] : [fitSpec.lead_min, fitSpec.lag_max];
}

export type PretrendView = { state: "significant" | "not_significant" | "unavailable"; text: string; stat?: string;
  F?: number | null; p?: number | null };

/** Rule: three states, short text next to the result; never "passed". Uses the display level.
 *  The wording is fixed in both languages; zh is the default (tests). */
export function pretrendView(fit: FitResult, level: number, lang: Lang = "zh"): PretrendView {
  const T = STRINGS[lang];
  const pt = fit.pretrend_test;
  if (!pt || pt.p == null) {
    const why = pick(fit.pretrend_unavailable_reason, lang) || (fit.withheld ? T.ptWhyUnder : T.ptWhyNA);
    return { state: "unavailable", text: lang === "zh" ? `前期趋势检验：${T.ptNA(why)}` : `Pre-trend test: ${T.ptNA(why)}` };
  }
  const alpha = 1 - level / 100;
  const stat = lang === "zh"
    ? `F = ${fmt(pt.F, 3)}，p = ${fmt(pt.p, 3)}（前期 ${pt.rel_times.map(minus).join("、")}）`
    : `F = ${fmt(pt.F, 3)}, p = ${fmt(pt.p, 3)} (leads ${pt.rel_times.map(minus).join(", ")})`;
  return pt.p < alpha
    ? { state: "significant", text: T.ptSig, stat, F: pt.F, p: pt.p }
    : { state: "not_significant", text: T.ptNotSig, stat, F: pt.F, p: pt.p };
}

const SEV_ORDER = { error: 0, caution: 1, info: 2 } as const;
/** Codes shown elsewhere (pre-trend line) are not repeated in the warning list. */
const SHOWN_ELSEWHERE = new Set(["PRETREND_NOT_PROOF", "PRETREND_SIGNIFICANT", "PRETREND_UNAVAILABLE"]);

export function warningList(ws: Warning[]): Warning[] {
  const seen = new Set<string>();
  return ws
    .filter((w) => !SHOWN_ELSEWHERE.has(w.code))
    .filter((w) => (seen.has(w.code) ? false : (seen.add(w.code), true)))
    .sort((a, b) => SEV_ORDER[a.severity] - SEV_ORDER[b.severity]);
}

export function fmt(x: number | null | undefined, d = 4): string {
  if (x == null || !Number.isFinite(x)) return "—";
  if (Math.abs(x) > 0 && Math.abs(x) < 10 ** -d) return x.toExponential(2);
  return x.toFixed(d);
}

export function specText(spec: Spec | FitResult["spec"], roles: Roles, lang: Lang = "zh"): string {
  if (lang === "en") {
    return `${roles.outcome}; window ${minus(spec.lead_min)}..${spec.lag_max}, base ${minus(spec.base)}, ${spec.endpoints === "bin" ? "binned" : "trimmed"} endpoints; ` +
      `covariates ${spec.controls.join(" ") || "none"}; FE ${spec.absorb.join("+") || "none"}; cluster ${spec.cluster.join("+")}`;
  }
  const ctl = spec.controls.length ? spec.controls.join(" ") : "无";
  const ep = spec.endpoints === "bin" ? "端点合并(bin)" : "端点截断(trim)";
  return `${roles.outcome}；窗口 ${spec.lead_min}..${spec.lag_max}，基期 ${spec.base}，${ep}；控制变量 ${ctl}；固定效应 ${spec.absorb.join("+") || "无"}；聚类 ${spec.cluster.join("+")}`;
}

/** Key differences of the baseline from the current specification, as short "field value" items in the
 *  baseline's values (C3.1: the baseline line shows only these; the full text sits behind a disclosure). */
export function specDiff(base: Spec | FitResult["spec"], cur: Spec | FitResult["spec"], lang: Lang = "zh"): string[] {
  const zh = lang === "zh";
  const m = (v: number) => (zh ? String(v) : minus(v));
  // read as "Baseline uses no covariates" / "基准与当前不同：无控制变量" (was "differs in covariates none")
  const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
  const out: string[] = [];
  if (!same([...base.controls].sort(), [...cur.controls].sort()))
    out.push(base.controls.length ? `${zh ? "控制变量 " : "covariates "}${base.controls.join(zh ? "、" : ", ")}` : zh ? "无控制变量" : "no covariates");
  if (!same([...base.absorb].sort(), [...cur.absorb].sort()))
    out.push(base.absorb.length ? `${zh ? "固定效应 " : "FE "}${base.absorb.join(" + ")}` : zh ? "无固定效应" : "no fixed effects");
  if (!same(base.cluster, cur.cluster))
    out.push(base.cluster.length ? `${zh ? "聚类 " : "clusters by "}${base.cluster.join(" + ")}` : zh ? "不聚类" : "no clustering");
  if (base.lead_min !== cur.lead_min || base.lag_max !== cur.lag_max) out.push(`${zh ? "窗口" : "window"} ${m(base.lead_min)}..${base.lag_max}`);
  if (base.base !== cur.base) out.push(`${zh ? "基期" : "base"} ${m(base.base)}`);
  if (base.endpoints !== cur.endpoints) out.push(zh ? (base.endpoints === "bin" ? "端点合并" : "端点截断") : (base.endpoints === "bin" ? "binned endpoints" : "trimmed endpoints"));
  return out;
}

/** Short summary pushed into the model's context (updateModelContext) after each confirmed spec. */
export function modelSummary(args: {
  fit: FitResult; roles: Roles; spec: Spec; level: number; t: number | null; ci: CiPoint[];
  sessionId: string; epoch: number; frame?: string; baseline?: FitResult | null; fixedText?: string | null;
}): string {
  const { fit, roles, spec, level, ci } = args;
  const lines = [
    "[Stata Event Study Lab — the specification the user currently has on screen in the panel]",
    `data: frame ${args.frame ?? "?"}, session ${args.sessionId}, data epoch ${args.epoch}`,
    `spec: outcome ${roles.outcome}; unit ${roles.id}, time ${roles.time}, first treatment ${roles.first_treat}` +
      `${roles.treat ? `, treat ${roles.treat}` : " (no treat indicator: absorbing treatment assumed)"}; window ` +
      `${spec.lead_min}..${spec.lag_max} (endpoints ${spec.endpoints}), base ${spec.base}; controls: ` +
      `${spec.controls.join(", ") || "none"}; FE: ${spec.absorb.join(" + ") || "none"}; cluster: ${spec.cluster.join(" + ")}; ` +
      `sample: ${spec.sampleMode}`,
    `estimation: N=${fit.N}, clusters=${fit.N_clust ?? "?"}, df_r=${fit.df_r ?? "?"}, identification ${fit.identification.status}` +
      (fit.withheld ? " (estimates withheld: under-identified; not plotted)" : fit.exploratory ? " (exploratory raw output only)" : ""),
  ];
  if (!fit.withheld) {
    const pv = pretrendView(fit, level);
    lines.push(`pre-trend joint test: ${pv.stat ?? "N/A"} -> ${pv.state.replace("_", " ")} at ${level}% ` +
      (pv.state === "not_significant" ? "(does not establish parallel trends)" : ""));
    const pts = ci.filter((c) => c.coef != null).map((c) => `${c.rel_time}: ${fmt(c.coef, 3)} [${fmt(c.lo, 3)}, ${fmt(c.hi, 3)}]`);
    lines.push(`coefficients (${level}% CI, t-based, base ${spec.base} = 0): ${pts.join("; ")}`);
    if (fit.omitted_periods.length) lines.push(`omitted periods (not estimable, not zero): ${fit.omitted_periods.join(", ")}`);
  }
  if (args.fixedText) lines.push(args.fixedText);
  if (args.baseline) lines.push(`pinned baseline: controls ${args.baseline.spec.controls.join(", ") || "none"}, N=${args.baseline.N}`);
  const ws = warningList(fit.warnings).map((w) => w.code);
  if (ws.length) lines.push(`warnings: ${ws.join(", ")}`);
  lines.push("This is panel state, not a user message. Results can change when the user adjusts the panel.");
  return lines.join("\n");
}

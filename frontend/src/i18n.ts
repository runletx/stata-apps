// Interface copy, in one place, English and Chinese.
// Language = the user's manual choice (Auto / English / 简体中文) when it is not Auto; Auto follows the host
// (MCP Apps host context `locale`) and otherwise the browser (navigator.language): Chinese for zh-*, English
// for anything else. The manual choice is stored by the backend (es_prefs, a local file, because the MCP Apps
// sandbox may give the iframe a fresh origin each time) and mirrored in localStorage as a fallback.
// Switching only re-renders: backend warnings already carry `en` and `zh` (pick()). Never re-runs Stata.
// Both dictionaries must have the same keys (i18n.test.ts).
import { useEffect, useState } from "react";

export type Lang = "en" | "zh";
export type LangPref = "auto" | Lang;

export function langOf(locale: string | null | undefined): Lang {
  return /^zh(?![a-z])/i.test(locale ?? "") ? "zh" : "en";
}

const LS_KEY = "stata-apps.ui_lang";
const browserLocale = () => (typeof navigator !== "undefined" ? navigator.language : "en");
let hostLocale: string | null = null;
let pref: LangPref = readLocalPref() ?? "auto";
let current: Lang = resolve();
if (typeof document !== "undefined") document.documentElement.lang = current === "zh" ? "zh-CN" : "en";
const subs = new Set<(l: Lang) => void>();
const prefSubs = new Set<(p: LangPref) => void>();

function readLocalPref(): LangPref | null {
  try {
    const v = typeof localStorage !== "undefined" ? localStorage.getItem(LS_KEY) : null;
    return v === "auto" || v === "en" || v === "zh" ? v : null;
  } catch {
    return null;
  }
}
function writeLocalPref(p: LangPref) {
  try { localStorage.setItem(LS_KEY, p); } catch { /* sandboxed: the backend file is the source of truth */ }
}

/** The language in effect for a preference, a host locale and a browser locale (pure; unit-tested). */
export function resolveLang(p: LangPref, host: string | null | undefined, browser: string | null | undefined): Lang {
  if (p !== "auto") return p;
  return langOf(host || browser);
}
function resolve(): Lang {
  return resolveLang(pref, hostLocale, browserLocale());
}
function update() {
  const l = resolve();
  if (l === current) return;
  current = l;
  if (typeof document !== "undefined") document.documentElement.lang = l === "zh" ? "zh-CN" : "en";
  subs.forEach((f) => f(l));
}

/** Host context locale (MCP Apps). Used only in Auto mode; null keeps the browser language. */
export function setLocale(locale: string | null | undefined): void {
  if (!locale) return;
  hostLocale = locale;
  update();
}
/** Where Auto's answer comes from (session details / diagnostics). */
export const langSource = () => ({ pref, hostLocale, browserLocale: browserLocale(), lang: current });

/** Manual choice (Auto / English / 简体中文). `persist` = remember it locally (the caller saves it to the backend). */
export function setLangPref(p: LangPref, persist = true): void {
  if (persist) writeLocalPref(p);
  if (p === pref) return;
  pref = p;
  prefSubs.forEach((f) => f(p));
  update();
}
export const langPref = () => pref;
export const lang = () => current;

export function useLang(): Lang {
  const [l, setL] = useState<Lang>(current);
  useEffect(() => {
    subs.add(setL);
    setL(current);
    return () => void subs.delete(setL);
  }, []);
  return l;
}

export function useLangPref(): LangPref {
  const [p, setP] = useState<LangPref>(pref);
  useEffect(() => {
    prefSubs.add(setP);
    setP(pref);
    return () => void prefSubs.delete(setP);
  }, []);
  return p;
}

/** The text of a bilingual backend object ({ en, zh }) in the current language (falls back to the other). */
export function pick(o: { en?: string; zh?: string } | null | undefined, l: Lang = current): string {
  if (!o) return "";
  return (l === "zh" ? o.zh || o.en : o.en || o.zh) ?? "";
}

/** Number with thousands separators (display only). */
export const group = (n: number) => n.toLocaleString("en-US");

const en = {
  app: "Event Study Lab",
  title: "Event study",
  subtitle: "Dynamic treatment effects",
  method: "Two-way fixed effects (TWFE)",
  methodShort: "TWFE",
  // header
  themeLight: "Switch to light", themeDark: "Switch to dark", more: "More actions",
  language: "Language", langAuto: "Auto", langAutoHint: (l: string) => `follows the host · ${l}`,
  sdLang: "Language", sdLangVal: (pref: string, host: string, browser: string) => `${pref} · host ${host} · browser ${browser}`,
  baselineFull: "Full baseline specification", baselineDiff: "uses", baselineSame: "same specification",
  openWorkbench: "Open workbench", backToCard: "Card view", cardView: "Chat card view",
  // pills
  y: "Y", covariates: "Covariates", fe: "FE", window: "Window", modelSettings: "Model settings", none: "none",
  to: "to", windowText: (a: string, b: string) => `${a} to ${b}`,
  // settings groups
  reestimates: "Re-estimates", reestimatesHint: "changes re-run Stata",
  displayOnly: "Display only", displayOnlyHint: "no Stata run",
  fControls: "Covariates", fFe: "Fixed effects", fCluster: "Cluster", fWindow: "Window", fBase: "Base period",
  fEndpoints: "Endpoints", fEndpointsHint: "treated observations outside the window",
  epBin: "Bin at endpoints", epTrim: "Drop",
  fSample: "Sample", smDynamic: "Dynamic", smFixed: "Fixed",
  smDynamicTitle: "each specification uses its own estimation sample", smFixedTitle: "same observations as the baseline",
  smDynamicHint: "Each specification uses its own estimation sample.",
  smFixedHint: "Same observations as the baseline (by unit + time).",
  smNeedsBaseline: " A fixed sample needs a pinned baseline first.",
  notUnique: (id: string, t: string) => `Note: ${id} + ${t} is not unique, a fixed sample will be refused.`,
  advanced: "Advanced",
  allowUnder: "Also return raw results when under-identified (shown only as an exploratory table, never plotted)",
  fLevel: "Confidence level", fRange: "Display range", fPalette: "Series colour", fBaseline: "Baseline",
  palIndigo: "Indigo", palGreen: "Green", palMono: "Mono", overlayBaseline: "Overlay baseline",
  rangeFrom: "Display range start", rangeTo: "Display range end", leadMin: "Earliest period", lagMax: "Latest period",
  unitFe: "Unit", timeFe: "Time", firstTreat: "First treated", noCandidates: "no candidates",
  mockGrid: "Demo mode recorded only some specifications; other options are disabled.",
  done: "Done",
  // metrics
  observations: "Observations", clusters: "Clusters", pretrendP: "Pre-trend p", df: "Degrees of freedom",
  singletons: "Singletons", trimmed: "Trimmed", baselineSmall: "Baseline",
  // chart
  current: "Current specification", baseline: "Baseline", baselineFixed: "Baseline (fixed sample)", ci: (l: number) => `${l}% CI`,
  pre: "PRE-TREATMENT", post: "POST-TREATMENT", xTitle: "Periods relative to treatment", yTitle: "Coefficient",
  basePeriod: "base", omittedTick: "(omitted)", baseTip: "0 (base period, normalised)", notEstimable: "not estimable",
  relPeriod: "Period", chartAria: (names: string, l: number) => `Event-study chart: ${names}, ${l}% confidence intervals`,
  chartNote: "Hollow marker = base period (normalised to 0) · a break = period not estimable (not 0)",
  // pre-trend
  pretrendTitle: "Pre-trend joint test",
  ptNotSig: "The null that the pre-period coefficients are jointly zero is not rejected, but this does not mean parallel trends hold.",
  ptSig: "There are significant pre-period differences; interpret causal effects with caution.",
  ptNA: (why: string) => `N/A (${why})`, ptWhyUnder: "model under-identified", ptWhyNA: "cannot be computed",
  ptTitle: { significant: "Joint zero rejected at the chosen level", not_significant: "Joint zero not rejected", unavailable: "Cannot be computed" },
  // notices
  sampleChanged: "Sample changed", sampleSame: (who: string) => `Same sample as the ${who}`,
  sampleDiff: (who: string, more: number, fewer: number) => `vs the ${who}: ${fewer} fewer, ${more} more observations (by unit + time)`,
  whoBaseline: "baseline", whoPrev: "previous run",
  methodNotes: "Methodological notes", notes: "Notes",
  sev: { error: "Error", caution: "Caution", info: "Note" },
  // status
  estimating: "Estimating…", previousShown: "previous result shown", synced: "Results match the settings",
  outOfSync: "Results do not match the settings yet", fixedNeedsBaseline: "Fixed sample: pin a baseline first",
  engineStata: "Stata", engineMock: "Mock replay",
  // banners
  resetTitle: "Session reset, please reopen.",
  resetBody: "The Stata session changed (worker restarted or session reset); the results and data of this panel may be gone. Ask Claude to reload the data and call stata_event_study again.",
  otherProcessTitle: "This panel cannot reach your Stata session.",
  otherProcessBody: "Its requests went to a stata-apps process that has no Stata data (the app may run two copies of the server, or the server was restarted). Your data in Stata is still there. Ask Claude to open the Event Study Lab with mode='browser' and continue in the browser.",
  staleTitle: "Results are stale:", staleBody: (a: number, b: number) => `commands ran in Stata, data equality is unconfirmed (epoch ${a} → ${b}); this request did not run.`,
  staleAction: "Re-estimate on the latest data", errorPrefix: "Error: ",
  notRecorded: "Not recorded in demo mode.", toRecorded: "Back to the nearest recorded specification",
  restored: (n: number) => `Restored this panel's last specification (history #${n}).`,
  mockDataset: "Preset data (Mock)",
  connecting: "Connecting…", waitingHttp: "Connected to the local server, waiting for the AI to call stata_event_study…",
  waitingHost: (h: string) => `Connected to ${h}, waiting for the stata_event_study result…`,
  cannotConnectHttp: "Cannot connect to the local server", cannotConnectHost: "Cannot connect to the host",
  noModelContext: "The host does not support updateModelContext: Claude will not see the panel's specification automatically.",
  // baseline
  baselineTag: "Baseline", unpin: "Unpin", baselineMeta: (n: number, at: string) => `(N = ${n}, ${at})`, baselineOld: (e: number) => `Baseline is from older data (epoch ${e}); not overlaid, pin again.`,
  // under-identified
  underTitle: "Under-identified · no event-study chart",
  underPeriods: "Periods normalised away (dropped):", underRemedies: "How to fix it",
  underAdvanced: "Advanced settings can show the raw results, only as an exploratory table and never as a chart.",
  exploratoryTitle: "Exploratory output: the model is under-identified.",
  exploratoryBody: (ks: string) => `The numbers below are for diagnosis only, not event-study results, so nothing is plotted. Extra normalised periods: ${ks}.`,
  fixedOk: "Fixed sample achieved", fixedBad: "Fixed sample NOT achieved (do not read as a fixed-sample comparison)",
  fixedDetail: (n: number, c: number, it: number, dyn: string) => `: common sample N = ${n} (candidates ${c}, ${it} iterations; dynamic N: ${dyn})`,
  fixedCur: "current",
  // actions
  pin: "Pin baseline", pinTitle: "Make this result the baseline: later specifications are overlaid and their samples compared",
  exportFigure: "Export figure", exportFigureTitle: "Paper figure (SVG · PNG · PDF)", noFigure: "Under-identified or no chart: no paper figure",
  exportDo: "Export .do", exportDoTitle: "Save the do-file (path confirmed first, never overwrites)",
  copyCode: "Copy Stata code", copyTitle: "Copy the Stata code that reproduces this result",
  coefTable: "Coefficient table", history: "Specification history", sessionDetails: "Session details",
  figureTray: "Paper figure export", closeTray: "Close",
  // workbench
  wbData: "data", comparison: (n: number | string) => `Compared with baseline #${n}`, cmpSame: "same window, same clustering",
  cmpCurrent: "Current", cmpBase: "Baseline", cmpControls: "Covariates",
  historyCount: (n: number) => `this session · ${n}`, restore: "Restore", fixedTag: "[fixed sample] ", oldData: (e: number) => ` (old data, epoch ${e})`,
  baseMark: " ← baseline", underShort: "under-identified",
  historyRow: (c: string, fe: string, cl: string, w: string, ep: string, n: string, pt: string) =>
    `controls ${c}; FE ${fe}; cluster ${cl}; window ${w} (${ep}); N ${n}; ${pt}`,
  // coefficient table
  coefRel: "Period", coefCoef: "Coefficient", coefCI: (l: number) => `${l}% CI`, coefN: "Obs. in sample", coefNote: "Note",
  coefBase: "base period (normalised to 0)", coefBinned: "binned endpoint", coefOmitted: "omitted", exploratoryTable: "Exploratory raw results (under-identified)",
  notEstimableCell: "not estimable",
  // session details
  sdEngine: "Engine", sdEngineMock: "Mock (recorded snapshots, not live Stata)", sdFrame: "frame", sdSession: "Session ID",
  sdEpoch: "Data epoch", sdShown: "Result shown", sdPending: "Request in flight", sdHost: "Host", sdPanel: "Panel", sdHeight: "Panel height (last measured)",
  sdHint: "frame · session · epoch · request",
  noUpdateCtx: " (no updateModelContext)",
};

type Dict = typeof en;

const zh: Dict = {
  app: "Event Study Lab",
  title: "事件研究",
  subtitle: "动态处理效应",
  method: "双向固定效应（TWFE）",
  methodShort: "TWFE",
  themeLight: "切换到浅色", themeDark: "切换到深色", more: "更多操作",
  language: "语言", langAuto: "自动", langAutoHint: (l) => `跟随宿主 · ${l}`,
  sdLang: "语言", sdLangVal: (pref, host, browser) => `${pref} · 宿主 ${host} · 浏览器 ${browser}`,
  baselineFull: "基准的完整规格", baselineDiff: "与当前不同：", baselineSame: "规格相同",
  openWorkbench: "打开工作台", backToCard: "卡片视图", cardView: "聊天卡片视图",
  y: "Y", covariates: "控制变量", fe: "固定效应", window: "窗口", modelSettings: "模型设置", none: "无",
  to: "至", windowText: (a, b) => `${a} 至 ${b}`,
  reestimates: "会重新估计", reestimatesHint: "改动会重跑 Stata",
  displayOnly: "只改显示", displayOnlyHint: "不重跑 Stata",
  fControls: "控制变量", fFe: "固定效应", fCluster: "聚类", fWindow: "窗口", fBase: "基期",
  fEndpoints: "窗口外", fEndpointsHint: "窗口外的处理组观测",
  epBin: "合并到端点", epTrim: "剔除",
  fSample: "样本", smDynamic: "动态", smFixed: "固定",
  smDynamicTitle: "每个规格用自己的估计样本", smFixedTitle: "和基准用同一批观测",
  smDynamicHint: "每个规格用自己的估计样本。",
  smFixedHint: "和基准用同一批观测（按 个体+时间）。",
  smNeedsBaseline: " 固定样本需要先把一个结果 Pin 为基准。",
  notUnique: (id, t) => `注意：${id} + ${t} 不唯一，固定样本会被拒绝。`,
  advanced: "高级",
  allowUnder: "识别不足时也返回原始结果（只显示为「探索性」表格，不出图）",
  fLevel: "置信水平", fRange: "显示范围", fPalette: "序列颜色", fBaseline: "基准",
  palIndigo: "靛蓝", palGreen: "绿", palMono: "黑白", overlayBaseline: "叠加基准",
  rangeFrom: "显示范围起点", rangeTo: "显示范围终点", leadMin: "最早期", lagMax: "最晚期",
  unitFe: "个体", timeFe: "时间", firstTreat: "首次处理", noCandidates: "无候选",
  mockGrid: "演示模式只录制了部分规格，其余选项不可选。",
  done: "完成",
  observations: "观测数", clusters: "聚类数", pretrendP: "前期检验 p", df: "自由度",
  singletons: "singleton 剔除", trimmed: "trim 剔除", baselineSmall: "基准",
  current: "当前规格", baseline: "基准", baselineFixed: "基准（固定样本）", ci: (l) => `${l}% 置信区间`,
  pre: "处理前", post: "处理后", xTitle: "相对处理时间", yTitle: "系数",
  basePeriod: "基期", omittedTick: "(省略)", baseTip: "0（基期，归一化）", notEstimable: "不可估计",
  relPeriod: "相对期", chartAria: (names, l) => `事件研究图：${names}，${l}% 置信区间`,
  chartNote: "空心点 = 基期（归一化为 0）· 断开 = 该期不可估计（不是 0）",
  pretrendTitle: "前期趋势联合检验",
  ptNotSig: "未拒绝前期系数联合为零的原假设，但这不等于平行趋势成立。",
  ptSig: "存在显著的前期差异，解释因果效应时需谨慎。",
  ptNA: (why) => `N/A（${why}）`, ptWhyUnder: "模型识别不足", ptWhyNA: "无法计算",
  ptTitle: { significant: "在所选水平下拒绝前期系数联合为零", not_significant: "未拒绝前期系数联合为零", unavailable: "无法计算" },
  sampleChanged: "样本变化", sampleSame: (who) => `和${who}的样本完全相同`,
  sampleDiff: (who, more, fewer) => `和${who}相比样本变了：多 ${more} 个、少 ${fewer} 个观测（按 个体+时间 比较）`,
  whoBaseline: "基准", whoPrev: "上一次",
  methodNotes: "方法说明", notes: "说明",
  sev: { error: "错误", caution: "注意", info: "说明" },
  estimating: "估计中…", previousShown: "下面仍是上一次的结果", synced: "结果对应当前设置",
  outOfSync: "结果和当前设置不一致，等待新的结果", fixedNeedsBaseline: "固定样本模式：请先 Pin 一个基准",
  engineStata: "Stata", engineMock: "Mock 回放",
  resetTitle: "会话已重置，请重新打开。",
  resetBody: "Stata 会话已经换了（worker 重启或会话被重置），面板里的结果和数据可能已不存在。请让 Claude 重新加载数据后再次调用 stata_event_study。",
  otherProcessTitle: "面板连不到你的 Stata 会话。",
  otherProcessBody: "面板的请求到了一个没有 Stata 数据的 stata-apps 进程（客户端可能为同一个服务器开了两个进程，或者服务器刚被重启）。你在 Stata 里的数据还在。请让 Claude 用 mode='browser' 打开 Event Study Lab，在浏览器里继续。",
  staleTitle: "结果已过期：", staleBody: (a, b) => `期间执行过命令，未确认数据相同（epoch ${a} → ${b}），这次请求没有运行。`,
  staleAction: "用最新数据重新估计", errorPrefix: "出错：",
  notRecorded: "演示模式没有录制这个组合 / Not recorded in demo mode.", toRecorded: "恢复到最近一个已录制的规格",
  restored: (n) => `已恢复这个面板上次的规格（历史 #${n}）。`,
  mockDataset: "预置数据（Mock）",
  connecting: "连接中…", waitingHttp: "已连接本地服务器，等待 AI 调用 stata_event_study…",
  waitingHost: (h) => `已连接 ${h}，等待 stata_event_study 的结果…`,
  cannotConnectHttp: "无法连接本地服务器", cannotConnectHost: "无法连接宿主",
  noModelContext: "宿主不支持 updateModelContext：Claude 不会自动知道面板里的规格。",
  baselineTag: "基准", unpin: "取消基准", baselineMeta: (n, at) => `（N = ${n}，${at}）`, baselineOld: (e) => `基准来自旧数据（epoch ${e}），不再叠加，请重新 Pin。`,
  underTitle: "识别不足 · 不出事件研究图",
  underPeriods: "被额外归一化（删除）的事件期：", underRemedies: "可以这样改",
  underAdvanced: "高级选项里可以查看原始结果，但只会作为「探索性」表格显示，不会出图。",
  exploratoryTitle: "探索性输出：模型识别不足。",
  exploratoryBody: (ks) => `下面的数字只供诊断，不能当作事件研究结果解读，因此不出图。被额外归一化的期：${ks}。`,
  fixedOk: "固定样本已实现", fixedBad: "固定样本未实现（结果不能当作固定样本比较）",
  fixedDetail: (n, c, it, dyn) => `：共同样本 N = ${n}（候选 ${c}，迭代 ${it} 轮；动态样本 N：${dyn}）`,
  fixedCur: "当前",
  pin: "Pin 为基准", pinTitle: "把当前结果设为基准：之后的规格会和它叠加、比较样本",
  exportFigure: "导出论文图", exportFigureTitle: "论文图（SVG · PNG · PDF）", noFigure: "识别不足或没有图：不提供论文图",
  exportDo: "导出 .do", exportDoTitle: "保存 do-file（先确认路径，不覆盖已有文件）",
  copyCode: "复制 Stata 代码", copyTitle: "复制可复现这次结果的 Stata 代码",
  coefTable: "系数表", history: "规格历史", sessionDetails: "会话详情",
  figureTray: "论文图导出", closeTray: "收起",
  wbData: "数据", comparison: (n) => `与基准 #${n} 对比`, cmpSame: "同一窗口、同一聚类",
  cmpCurrent: "当前", cmpBase: "基准", cmpControls: "控制变量",
  historyCount: (n) => `本会话 · ${n} 条`, restore: "恢复", fixedTag: "[固定样本] ", oldData: (e) => `（旧数据 epoch ${e}）`,
  baseMark: " ← 基准", underShort: "识别不足",
  historyRow: (c, fe, cl, w, ep, n, pt) => `控制 ${c}；FE ${fe}；聚类 ${cl}；窗口 ${w}（${ep}）；N ${n}；${pt}`,
  coefRel: "相对期", coefCoef: "系数", coefCI: (l) => `${l}% 置信区间`, coefN: "样本中观测数", coefNote: "说明",
  coefBase: "基期（归一化为 0）", coefBinned: "端点合并", coefOmitted: "被省略", exploratoryTable: "探索性原始结果（识别不足）",
  notEstimableCell: "不可估计",
  sdEngine: "引擎", sdEngineMock: "Mock（事先录制的快照，不是实时 Stata）", sdFrame: "frame", sdSession: "会话 ID",
  sdEpoch: "数据版本 epoch", sdShown: "显示的结果", sdPending: "进行中的请求", sdHost: "宿主", sdPanel: "面板", sdHeight: "面板高度（最近一次测量）",
  sdHint: "frame · 会话 · epoch · 请求编号",
  noUpdateCtx: "（不支持 updateModelContext）",
};

export const STRINGS: Record<Lang, Dict> = { en, zh };
export type Strings = Dict;

/** Strings of the current language (re-renders on a language change). */
export function useT(): Dict {
  return STRINGS[useLang()];
}

/** Short names of the backend notices, for one-line rows and the folded method-notes line. */
export const NOTICE_SHORT: Record<string, { en: string; zh: string }> = {
  ABSORBING_ASSUMED: { en: "Absorbing treatment assumed", zh: "默认吸收型处理" },
  STAGGERED_ADOPTION: { en: "Staggered treatment", zh: "交错处理" },
  NO_NEVER_TREATED: { en: "No never-treated units", zh: "没有从未处理组" },
  IDENTIFIED_BY_BINNING: { en: "Identified by endpoint binning", zh: "靠端点合并识别" },
  FIXED_SAMPLE_NOT_ACHIEVED: { en: "Fixed sample not achieved", zh: "固定样本未实现" },
  UNDERIDENTIFIED: { en: "Under-identified", zh: "识别不足" },
  FEW_CLUSTERS: { en: "Few clusters", zh: "聚类数少" },
  OMITTED_PERIODS: { en: "Omitted periods", zh: "有被省略的期" },
  BASE_PERIOD_EMPTY: { en: "Empty base period", zh: "基期没有观测" },
  PANEL_NOT_UNIQUE: { en: "Unit × time not unique", zh: "个体 × 时间不唯一" },
  PRETREND_TEST_FAILED: { en: "Pre-trend test failed", zh: "前期检验无法计算" },
  SINGLETONS_DROPPED: { en: "Singletons", zh: "singleton" },
  TRIMMED: { en: "Trimmed", zh: "trim" },
  MISSING_ID_TIME: { en: "Missing unit or time", zh: "缺失的个体或时间" },
  FIXED_SAMPLE_ITERATED: { en: "Fixed-sample iterations", zh: "固定样本迭代" },
};

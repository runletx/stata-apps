// Event Study Lab.
// One state machine, two layouts:
//  - A "chat card" (MCP Apps inline): brand row, big title, specification pills, three key numbers, the chart as
//    the visual centre, pre-trend box, one-line notices, Pin / Export figure / Export .do. Every other control
//    opens inside the card ("Model settings"); no native dropdowns (hosts can clip their popups).
//  - B "workbench" (companion browser, or MCP Apps fullscreen): top toolbar, left settings (re-estimates /
//    display only) + specification history, right title, metrics, large chart, pre-trend, notices, baseline
//    comparison, coefficient table, session details.
// Estimation logic, Latest-Wins controller, baseline / history / restore and exports are unchanged from C2.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { EventStudyChart, paletteColors, type Series } from "./Chart";
import { FigureExport } from "./FigureExport";
import {
  AppHeader, BrandLockup, ChoiceMenu, ChoicePills, Field, GroupedInt, Icon, IconButton, Menu, Metric, Pill, Segmented, StatusIcon, Switch,
  ToolButton, Toolbar, ToolSep, applyTheme, currentTheme, useTheme,
} from "./design";
import { EstimateController, NO_SESSION_HERE, specKey, type Outcome, type Snapshot } from "./controller";
import { chartRange, fmt, modelSummary, omitReason, plotPoints, pretrendView, specDiff, specText, warningList, type PretrendView } from "./present";
import { normalizeSpec, Recorded } from "./recorded";
import { ciWith, recomputeCI, type CiPoint } from "./stats";
import { baselineFor, initialSpec, restoreSpec, sameOpen } from "./restore";
import type { DisplayMode, EngineTransport, HostInfo, Prefs } from "./transport";
import { DoExportPanel, useDoExport } from "./Export";
import { useEsExport, type FigOpts } from "./EsExport";
import { NOTICE_SHORT, langSource, pick, setLangPref, useLang, useLangPref, useT, type Lang, type LangPref, type Strings } from "./i18n";
import type { Baseline, Display, FitResult, FixedResult, HistoryEntry, HistoryResponse, JobStatus, OpenConfig, RecSpec, Spec, Warning } from "./types";

const LEVELS = [90, 95, 99];

interface Shown {
  version: number;
  job: JobStatus;
  fit: FitResult;
  fixed: FixedResult | null;
  key: string;
}

type Banner =
  | { kind: "reset"; detail: string }
  | { kind: "stale"; epoch: number }
  | { kind: "error"; text: string }
  | { kind: "not_recorded"; text: string }
  | null;

type Layout = "chat" | "workbench";

declare global {
  interface Window {
    __esLab?: any;
  }
}

function newPanelId() {
  return "p-" + Math.random().toString(36).slice(2, 10);
}

const minus = (v: number) => (v < 0 ? `−${-v}` : `${v}`);
const plus = (v: number) => (v > 0 ? `+${v}` : minus(v));

/** Always-visible notice for the Mock engine (recorded snapshots, no Stata). Bilingual on purpose. */
function MockBanner({ cfg }: { cfg: OpenConfig | null }) {
  const m = cfg?.mock;
  return (
    <div className="mock-banner" role="alert" data-testid="mock-banner">
      <span className="mock-tag">MOCK</span>
      <b>模拟数据 / Mock，不是真实 Stata 结果</b>
      <span className="mock-detail">
        {m
          ? `数值是事先用 ${m.recorded_with.stata_version} 在 ${m.csv} 上录制的真实输出（${m.recorded_at}），不是对你的数据的实时估计；只录制了部分规格。`
          : "没有运行 Stata；数值来自事先录制的快照。"}
      </span>
    </div>
  );
}

export function Lab({ transport, engineHint }: { transport: EngineTransport; engineHint?: string | null }) {
  const panelId = useMemo(newPanelId, []);
  const [host, setHost] = useState<HostInfo | null>(null);
  const [connErr, setConnErr] = useState<string | null>(null);
  const [cfg, setCfg] = useState<OpenConfig | null>(null);
  const [conn, setConn] = useState<{ session_id: string; epoch: number } | null>(null);
  const [spec, setSpec] = useState<Spec | null>(null);
  const [display, setDisplay] = useState<Display>({ level: 95, rangeMin: -5, rangeMax: 5, palette: "blue", showBaseline: true });
  const [shown, setShown] = useState<Shown | null>(null);
  const [pending, setPending] = useState<number | null>(null);
  const [banner, setBanner] = useState<Banner>(null);
  const [inputErr, setInputErr] = useState<string | null>(null);
  const [baseline, setBaseline] = useState<Baseline | null>(null);
  const [history, setHistory] = useState<HistoryEntry[]>([]);
  const [tFallback, setTFallback] = useState<Record<string, number>>({});
  const [ctxSynced, setCtxSynced] = useState<string | null>(null);
  const [restored, setRestored] = useState<HistoryEntry | null>(null);
  const [figOpen, setFigOpen] = useState(false);
  // diagnostics: height of the page as the host sees it (session details; the card must shrink back)
  const rootRef = useRef<HTMLDivElement | null>(null);
  const [panelH, setPanelH] = useState<number | null>(null);
  useEffect(() => {
    const el = rootRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => setPanelH(Math.round(document.documentElement.getBoundingClientRect().height)));
    ro.observe(el);
    return () => ro.disconnect();
  });
  const [displayMode, setDisplayMode] = useState<DisplayMode>("inline");
  const [layoutPref, setLayoutPref] = useState<Layout | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [extra, setExtra] = useState<{ coefs: boolean; history: boolean; details: boolean }>({ coefs: false, history: false, details: false });
  const theme = useTheme();
  const lang = useLang();
  const langPref = useLangPref();
  const T = useT();
  const [figLang, setFigLang] = useState<Prefs["figure_lang"]>("en");

  // refs read by the controller (always the state *now*)
  const specRef = useRef<Spec | null>(null);
  const connRef = useRef<typeof conn>(null);
  const cfgRef = useRef<OpenConfig | null>(null);
  specRef.current = spec;
  connRef.current = conn;
  cfgRef.current = cfg;

  const debug = useRef({ accepted: [] as any[], outcomes: [] as any[], ctx: [] as string[] });

  const snapshot = useCallback((): Snapshot | null => {
    const c = cfgRef.current, s = specRef.current, k = connRef.current;
    if (!c || !s || !k) return null;
    return { roles: c.roles, spec: s, panel_id: panelId, session_id: k.session_id, epoch: k.epoch, open_id: c.open_id ?? null };
  }, [panelId]);

  const refreshHistory = useCallback(async () => {
    try {
      const h = await transport.history();
      setHistory(h.history);
      setBaseline(cfgRef.current ? baselineFor(cfgRef.current, h.baseline) : h.baseline);
    } catch {
      /* non-fatal */
    }
  }, [transport]);

  const onOutcome = useCallback((o: Outcome) => {
    debug.current.outcomes.push({ type: o.type, version: o.version, reason: (o as any).reason, detail: (o as any).detail });
    if (o.type === "dropped") return;
    setPending(null);
    if (o.type === "accepted") {
      const s = specRef.current!;
      setShown({ version: o.version, job: o.job, fit: o.fit, fixed: o.fixed, key: specKey(s) });
      setBanner(null);
      setInputErr(null);
      debug.current.accepted.push({ version: o.version, job_id: o.job.job_id, controls: o.fit.spec.controls, N: o.fit.N });
      void refreshHistory();
    } else if (o.type === "stale") {
      setBanner({ kind: "stale", epoch: o.job.epoch });
    } else if (o.type === "session_reset") {
      ctl.current?.cancelAll();
      setBanner({ kind: "reset", detail: o.detail });
    } else if (o.type === "error") {
      if (o.invalid) setInputErr(o.message);
      else if (o.kind === "MockNotRecorded") setBanner({ kind: "not_recorded", text: o.message });
      else setBanner({ kind: "error", text: o.message });
    }
  }, [refreshHistory]);

  const ctl = useRef<EstimateController | null>(null);
  const onOutcomeRef = useRef(onOutcome);
  onOutcomeRef.current = onOutcome;
  if (!ctl.current) {
    ctl.current = new EstimateController(transport, snapshot, {
      onPending: (v) => setPending(v),
      onOutcome: (o) => onOutcomeRef.current(o),
    });
  }

  // ---------------------------------------------------------------- connect ----
  const applying = useRef<OpenConfig | null>(null);
  const applyConfig = useCallback(async (c: OpenConfig) => {
    const prev = cfgRef.current;
    if (prev && sameOpen(prev, c)) return;
    if (applying.current && sameOpen(applying.current, c)) return;
    applying.current = c;
    // re-mounted panel of the same opened lab: continue from its last spec instead of the defaults
    let h: HistoryResponse | null = null;
    try {
      h = await transport.history();
    } catch { /* start from the defaults */ }
    if (applying.current !== c) return; // a newer config arrived meanwhile
    applying.current = null;
    const r = h ? restoreSpec(c, h) : null;
    const s = r?.spec ?? initialSpec(c);
    cfgRef.current = c;
    setCfg(c);
    const k = { session_id: c.session_id!, epoch: c.epoch };
    connRef.current = k;
    setConn(k);
    specRef.current = s;
    setSpec(s);
    setRestored(r?.entry ?? null);
    setDisplay((d) => ({ ...d, level: c.defaults.level ?? 95, rangeMin: s.lead_min, rangeMax: s.lag_max }));
    setBanner(null);
    setShown(null);
    setInputErr(null);
    if (h) {
      setHistory(h.history);
      setBaseline(baselineFor(c, h.baseline));
    }
    void ctl.current!.fire();
  }, [transport]);

  const switchDataset = async (name: string) => {
    if (!transport.mockOpen) return;
    try {
      const c = await transport.mockOpen(name);
      ctl.current!.cancelAll();
      setPending(null);
      await applyConfig(c);
    } catch (e: any) {
      setBanner({ kind: "error", text: String(e?.message ?? e) });
    }
  };

  useEffect(() => {
    let alive = true;
    transport
      .connect({
        onOpenConfig: (c) => { if (alive) void applyConfig(c); },
        onDisplayMode: (m) => { if (alive) setDisplayMode(m); },
      })
      .then(async (h) => {
        if (!alive) return;
        setHost(h);
        if (h.displayMode === "fullscreen") setDisplayMode("fullscreen");
        // user preferences (backend file; survives a new iframe origin and a Claude Desktop restart)
        transport.prefs().then((p) => {
          if (!alive) return;
          setLangPref(p.ui_lang);
          setFigLang(p.figure_lang);
        }).catch(() => { /* older server or no file access: keep the local choice */ });
        // fallback: panel re-mounted without a tool result -> last open config from the server
        setTimeout(async () => {
          if (cfgRef.current) return;
          try {
            const r = await transport.history();
            if (r.open_config && !cfgRef.current) void applyConfig(r.open_config);
          } catch { /* ignore */ }
        }, 1500);
      })
      .catch((e) => setConnErr(String(e?.message ?? e)));
    return () => {
      alive = false;
      (transport as any).close?.();
    };
  }, [transport, applyConfig]);

  const isMock = cfg?.engine === "mock" || engineHint === "mock";
  useEffect(() => {
    document.title = isMock ? "[Mock] Event Study Lab" : "Event Study Lab";
  }, [isMock]);
  // demo mode: only recorded specifications are offered (live Stata: rec = null, everything allowed)
  const rec = useMemo(() => (isMock && cfg?.mock?.recorded ? new Recorded(cfg.mock.recorded) : null), [isMock, cfg]);

  // ----------------------------------------------------------------- layout ----
  // browser (companion page): workbench by default; MCP Apps: chat card, workbench when the host is fullscreen
  const canFullscreen = transport.kind === "mcp-apps" && !!host?.displayModes?.includes("fullscreen") && !!transport.requestDisplayMode;
  const layout: Layout = layoutPref ?? (transport.kind === "http" || displayMode === "fullscreen" ? "workbench" : "chat");
  // fill the viewport only where the page owns it (companion browser, fullscreen); never in the inline card
  const fill = transport.kind === "http" || displayMode === "fullscreen" ? "fill" : "";
  const openWorkbench = async () => {
    if (transport.kind === "mcp-apps" && canFullscreen) {
      const m = await transport.requestDisplayMode!("fullscreen");
      setDisplayMode(m);
      setLayoutPref(m === "fullscreen" ? null : layoutPref);
    } else {
      setLayoutPref("workbench");
    }
  };
  const backToCard = async () => {
    if (transport.kind === "mcp-apps" && displayMode === "fullscreen" && transport.requestDisplayMode) {
      setDisplayMode(await transport.requestDisplayMode("inline"));
      setLayoutPref(null);
    } else {
      setLayoutPref("chat");
    }
  };
  const toggleTheme = () => applyTheme(currentTheme() === "dark" ? "light" : "dark");
  // manual language: re-renders only (no Stata call); saved to the backend and locally
  const chooseLang = (p: LangPref) => {
    setLangPref(p);
    void transport.prefs({ ui_lang: p }).catch(() => {});
  };
  const chooseFigLang = (l: Prefs["figure_lang"]) => {
    setFigLang(l);
    void transport.prefs({ figure_lang: l }).catch(() => {});
  };

  // ------------------------------------------------------------ spec edits ----
  const editSpec = (patch: Partial<Spec>) => {
    if (!specRef.current || banner?.kind === "reset") return;
    const s = normalizeSpec({ ...specRef.current, ...patch });
    specRef.current = s;
    setSpec(s);
    setDisplay((d) => ({ ...d,
      rangeMin: patch.lead_min !== undefined ? s.lead_min : Math.max(d.rangeMin, s.lead_min),
      rangeMax: patch.lag_max !== undefined ? s.lag_max : Math.min(d.rangeMax, s.lag_max) }));
    ctl.current!.schedule();
  };
  const toggleIn = (list: string[], v: string) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);

  // --------------------------------------------------- display-only (no Stata) ----
  const fit = shown?.fit ?? null;
  const baselineSpec: RecSpec | null = baseline ? (baseline.result.spec as RecSpec) : null;
  const can = (patch: Partial<Spec>) => !rec || !spec || rec.allows(spec, patch, baselineSpec);
  const toNearestRecorded = () => {
    const p = rec && specRef.current ? rec.nearest(specRef.current, baselineSpec) : null;
    if (p) editSpec(p);
  };
  const mainCI = useMemo((): { t: number | null; points: CiPoint[] } | null => {
    if (!fit || fit.withheld) return null;
    const r = recomputeCI(fit.coefficients, fit.inference, display.level);
    if (r) return r;
    const key = `${fit.df_r}|${display.level}`;
    if (display.level === fit.inference?.level) return { t: fit.t_crit, points: ciWith(fit.coefficients, fit.t_crit) };
    if (tFallback[key] != null) return { t: tFallback[key], points: ciWith(fit.coefficients, tFallback[key]) };
    return null;
  }, [fit, display.level, tFallback]);

  // backend fallback for the t critical value, only when local information is insufficient
  useEffect(() => {
    if (!fit || fit.withheld || mainCI || fit.df_r == null) return;
    const key = `${fit.df_r}|${display.level}`;
    transport.criticalValue(fit.df_r, display.level).then((t) => setTFallback((m) => ({ ...m, [key]: t }))).catch(() => {});
  }, [fit, mainCI, display.level, transport]);

  const baseFit: FitResult | null = useMemo(() => {
    if (shown?.fixed) return shown.fixed.specs.find((s) => s.label === "baseline") ?? null;
    // a baseline estimated on older data (other epoch) is not overlaid
    if (baseline && shown && baseline.job_id !== shown.job.job_id && baseline.epoch === conn?.epoch) return baseline.result;
    return null;
  }, [shown, baseline, conn?.epoch]);

  const series: Series[] = useMemo(() => {
    if (!fit || !mainCI || !fit.plot_allowed) return [];
    const pal = paletteColors(display.palette);
    const out: Series[] = [{ name: T.current, color: pal.main, band: pal.band, points: plotPoints(fit, mainCI.points, lang), offset: 0 }];
    if (baseFit && display.showBaseline && !baseFit.withheld) {
      const bci = recomputeCI(baseFit.coefficients, baseFit.inference, display.level)?.points ?? ciWith(baseFit.coefficients, baseFit.t_crit);
      out.push({ name: shown?.fixed ? T.baselineFixed : T.baseline, color: pal.base, points: plotPoints(baseFit, bci, lang), offset: 0.14 });
    }
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fit, mainCI, baseFit, display.palette, display.showBaseline, display.level, shown, theme, lang]);

  // --------------------------------------------------- model context sync ----
  useEffect(() => {
    if (!shown || !cfg || !conn || !spec) return;
    const text = modelSummary({
      fit: shown.fit, roles: cfg.roles, spec, level: display.level, t: mainCI?.t ?? null, ci: mainCI?.points ?? [],
      sessionId: conn.session_id, epoch: conn.epoch, frame: cfg.frame, baseline: baseFit,
      fixedText: shown.fixed ? `fixed sample: ${shown.fixed.achieved ? "achieved" : "NOT achieved"}, common N=${shown.fixed.final_common_N}` : null,
    });
    // only on a newly confirmed spec (new accepted result) or a baseline change, not on every render
    const sig = `${shown.version}|${baseline?.job_id ?? ""}`;
    if (sig === ctxSynced) return;
    setCtxSynced(sig);
    debug.current.ctx.push(text);
    void transport.syncModelContext(text);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shown, baseline?.job_id]);

  // ---------------------------------------------------------- baseline ----
  const pin = async () => {
    if (!shown || shown.fixed || shown.fit.withheld || shown.fit.exploratory) return;
    try {
      const r = await transport.pinBaseline(shown.job.job_id);
      setBaseline(r.baseline);
      void refreshHistory();
    } catch (e: any) {
      setBanner({ kind: "error", text: String(e?.message ?? e) });
    }
  };
  const unpin = async () => {
    try {
      await transport.pinBaseline(null);
      setBaseline(null);
      if (specRef.current?.sampleMode === "fixed") editSpec({ sampleMode: "dynamic" });
    } catch { /* ignore */ }
  };

  const restore = (h: HistoryEntry) => {
    const sp = h.spec as any;
    editSpec({ controls: sp.controls ?? [], absorb: sp.absorb ?? [], cluster: sp.cluster ?? [], lead_min: sp.lead_min,
               lag_max: sp.lag_max, base: sp.base, endpoints: sp.endpoints, sampleMode: h.kind === "fixed" ? "fixed" : "dynamic" });
  };

  const refreshEpoch = (epoch: number) => {
    if (!connRef.current) return;
    const k = { ...connRef.current, epoch };
    connRef.current = k;
    setConn(k);
    setBanner(null);
    void ctl.current!.fire();
  };

  const dox = useDoExport(transport, shown?.job.job_id ?? null);
  // shared export dialog (.do + paper figure); the figure options live here so the dialog draws the same figure
  const [figOpts, setFigOpts] = useState<FigOpts>({ size: "single", withTitle: false });
  const esx = useEsExport({
    transport, jobId: shown?.job.job_id ?? null, isMock, canDownload: !!host?.download,
    figure: {
      series: series.map((s, i) => ({ label: i === 0 ? "Current specification" : "Baseline", points: s.points })),
      level: display.level,
      range: fit && spec ? chartRange(fit.spec, spec, display) : [display.rangeMin, display.rangeMax],
      baselineJobId: !shown?.fixed && series.length > 1 && baseline ? baseline.job_id : null,
      lang: figLang, opts: figOpts,
    },
    figureOK: !!fit && !fit.withheld && !fit.exploratory && series.length > 0,
  });

  // debug hook for e2e tests (read-only)
  window.__esLab = {
    get accepted() { return debug.current.accepted; },
    get outcomes() { return debug.current.outcomes; },
    get ctx() { return debug.current.ctx; },
    get calls() { return (transport as any).calls ?? {}; },
    get stats() { return ctl.current?.stats; },
    get shown() { return shown ? { version: shown.version, job_id: shown.job.job_id, spec: shown.fit.spec, N: shown.fit.N } : null; },
    get points() { return mainCI?.points ?? null; },
    get pending() { return pending; },
    get restored() { return restored ? { seq: restored.seq, job_id: restored.job_id } : null; },
    get spec() { return specRef.current; },
    get layout() { return layout; },
    get panelHeight() { return panelH; },
    get lang() { return { ...langSource() }; },
    get figLang() { return figLang; },
    get cfg() { return cfgRef.current ? { open_id: cfgRef.current.open_id, engine: cfgRef.current.engine, N: cfgRef.current.N, roles: cfgRef.current.roles, session_id: cfgRef.current.session_id,
      n_recorded: cfgRef.current.mock?.recorded?.specs.length ?? null } : null; },
  };

  // ------------------------------------------------------------------ render ----
  const mockBanner = isMock ? <MockBanner cfg={cfg} /> : null;
  if (connErr || !cfg || !spec || !conn) {
    return (
      <div ref={rootRef} className={`app lab ${fill} ${layout === "chat" ? "chat-mode" : "wb-mode"}`}>
        {mockBanner}
        <AppHeader title={T.app} />
        <div className="pad">
          {connErr
            ? <div className="notice-row error" role="alert"><StatusIcon sev="error" /><span>{transport.kind === "http" ? T.cannotConnectHttp : T.cannotConnectHost}: {connErr}</span></div>
            : <p className="hint" role="status">{host ? (transport.kind === "http" ? T.waitingHttp : T.waitingHost(host.name)) : T.connecting}</p>}
          {!connErr && <Skeleton />}
        </div>
      </div>
    );
  }
  const reset = banner?.kind === "reset";
  const roles = cfg.roles;
  const isCurrentShown = !!shown && shown.key === specKey(spec);
  const fixedNeedsBaseline = spec.sampleMode === "fixed" && !baseline;
  const pv = fit ? pretrendView(fit, display.level, lang) : null;
  const ws = fit ? warningList([...(shown?.fixed?.warnings ?? []), ...fit.warnings]) : [];
  const cmpBase = fit?.sample?.compare && baseline ? fit.sample.compare[baseline.job_id] : undefined;
  const prevEntry = history.filter((h) => h.job_id !== shown?.job.job_id && h.job_id !== baseline?.job_id).slice(-1)[0];
  const cmpPrev = fit?.sample?.compare && prevEntry ? fit.sample.compare[prevEntry.job_id] : undefined;
  const busy = pending != null && !!ctl.current?.isLatest(pending) && !reset;
  const range = fit ? chartRange(fit.spec, spec, display) : ([spec.lead_min, spec.lag_max] as [number, number]);
  const figSeries = series.map((s, i) => ({ label: i === 0 ? "Current specification" : "Baseline", points: s.points }));
  const overlayJob = !shown?.fixed && series.length > 1 && baseline ? baseline.job_id : null;
  const plotOK = !!fit && !fit.withheld && !fit.exploratory && series.length > 0;
  const jobId = shown?.job.job_id ?? null;
  const actDisabled = reset || !isCurrentShown;
  const pinDisabled = reset || !isCurrentShown || !!shown?.fixed || !!fit?.withheld || !!fit?.exploratory;
  const chat = layout === "chat";

  const statusEl = (
    <div className="status" data-testid="status" role="status" aria-live="polite">
      {busy
        ? <span className="busy"><i className="dot" />{T.estimating}{shown ? <span className="hint">{T.previousShown}</span> : null}</span>
        : fixedNeedsBaseline ? <span className="hint">{T.fixedNeedsBaseline}</span>
        : shown && !isCurrentShown ? <span className="pending"><i className="dot idle" />{T.outOfSync}</span>
        : shown && !chat ? <span className="synced"><i className="dot synced" />{T.synced}<span className="hint">{isMock ? T.engineMock : T.engineStata}</span></span> : null}
    </div>
  );

  const alerts = (
    <div className="alerts">
      {reset && (
        <div className="notice-row error banner" data-testid="banner-reset" role="alert">
          <StatusIcon sev="error" />
          {banner.detail === NO_SESSION_HERE
            ? <span data-testid="banner-other-process"><b>{T.otherProcessTitle}</b> {T.otherProcessBody}</span>
            : <span><b>{T.resetTitle}</b> {T.resetBody}<span className="hint">（{banner.detail}）</span></span>}
        </div>
      )}
      {banner?.kind === "stale" && (
        <div className="notice-row caution banner" data-testid="banner-stale" role="status">
          <StatusIcon sev="caution" />
          <span><b>{T.staleTitle}</b>{T.staleBody(conn.epoch, banner.epoch)}</span>
          <button className="primary" onClick={() => refreshEpoch(banner.epoch)}>{T.staleAction}</button>
        </div>
      )}
      {banner?.kind === "error" && <div className="notice-row error banner" data-testid="banner-error" role="alert"><StatusIcon sev="error" /><span>{T.errorPrefix}{banner.text}</span></div>}
      {banner?.kind === "not_recorded" && (
        <div className="notice-row info banner" data-testid="banner-not-recorded" title={banner.text} role="status">
          <StatusIcon sev="info" />
          <span>{T.notRecorded}</span>
          {rec && <button data-testid="to-recorded" onClick={toNearestRecorded}>{T.toRecorded}</button>}
        </div>
      )}
      {isMock && cfg.mock && transport.mockOpen && (
        <div className="mock-datasets">
          <label>{T.mockDataset}<select data-testid="mock-dataset" value={cfg.mock.dataset} onChange={(e) => void switchDataset(e.target.value)}>
            {cfg.mock.datasets.map((d) => <option key={d.name} value={d.name}>{lang === "zh" ? d.title_zh : d.title_en || d.title_zh}</option>)}
          </select></label>
          <span className="hint">{pick({ zh: cfg.mock.datasets.find((d) => d.name === cfg.mock!.dataset)?.description_zh,
            en: (cfg.mock.datasets.find((d) => d.name === cfg.mock!.dataset) as any)?.description_en })}</span>
        </div>
      )}
      {restored && <div className="hint restored" data-testid="restored">{T.restored(restored.seq)}</div>}
    </div>
  );

  const settings = (
    <Settings variant={chat ? "chat" : "workbench"} T={T} cfg={cfg} spec={spec} display={display} setDisplay={setDisplay}
      editSpec={editSpec} can={can} rec={rec} baseline={baseline} reset={reset} inputErr={inputErr} toggleIn={toggleIn} />
  );

  const figTray = figOpen && plotOK && (
    <section className="tray" id="fig-tray" aria-label={T.figureTray}>
      <div className="tray-head">
        <span className="tray-title">{T.figureTray}</span>
        <IconButton icon="close" label={T.closeTray} onClick={() => setFigOpen(false)} />
      </div>
      <FigureExport transport={transport} canDownload={!!host?.download} jobId={jobId}
        series={figSeries} level={display.level} range={range} baselineJobId={overlayJob} isMock={isMock}
        disabled={actDisabled} figLang={figLang} onFigLang={chooseFigLang} opts={figOpts} onOpts={setFigOpts}
        onSave={(fmt) => void esx.start(fmt)} />
    </section>
  );

  // C3.1: one short line (tag · key differences · N); the full specification behind a disclosure and in the tooltip
  const baselineFull = baseline ? `${specText(baseline.result.spec, roles, lang)} ${T.baselineMeta(baseline.result.N, baseline.pinned_at)}` : "";
  const baseDiff = baseline ? specDiff(baseline.result.spec, spec, lang) : [];
  const baselineRow = fit && baseline && (
    <details className="baseline-row" data-testid="baseline-info">
      <summary title={baselineFull}>
        <Icon name="pin" size={14} />
        <span className="tag">{T.baselineTag}</span>
        <span className="baseline-short">{baseDiff.length ? <>{T.baselineDiff}{lang === "zh" ? "" : " "}{baseDiff.join(" · ")}</> : T.baselineSame}</span>
        <span className="baseline-n num">N = <GroupedInt n={baseline.result.N} /></span>
      </summary>
      <div className="baseline-full">
        <span className="baseline-text"><span className="hint">{T.baselineFull}: </span>{baselineFull}</span>
        <button className="link" onClick={unpin} disabled={reset} data-testid="unpin">{T.unpin}</button>
      </div>
      {baseline.epoch !== conn.epoch && <b className="warn-text">{T.baselineOld(baseline.epoch ?? 0)}</b>}
    </details>
  );

  const fixedInfo = shown?.fixed && (
    <div className={`notice-row ${shown.fixed.achieved ? "neutral" : "error"}`} data-testid="fixed-info">
      {shown.fixed.achieved ? <Icon name="info" size={16} /> : <StatusIcon sev="error" />}
      <span>{shown.fixed.achieved ? T.fixedOk : T.fixedBad}{T.fixedDetail(shown.fixed.final_common_N, shown.fixed.candidate_N, shown.fixed.iterations.length,
        Object.entries(shown.fixed.sample_differences.dynamic_N).map(([k, v]) => `${k === "baseline" ? T.baselineTag : T.fixedCur} ${v}`).join(lang === "zh" ? "，" : ", "))}</span>
    </div>
  );

  const chartBlock = fit && (
    <section className={`chart-block ${fit.withheld || fit.exploratory ? "is-empty" : ""}`} aria-label={T.title}>
      {fit.withheld ? (
        <Underidentified fit={fit} T={T} lang={lang} />
      ) : fit.exploratory ? (
        <div className="under-card" data-testid="exploratory" role="alert">
          <div className="under-head"><StatusIcon sev="error" />{T.exploratoryTitle}</div>
          <p>{T.exploratoryBody(fit.identification.extra_normalized_periods.join(lang === "zh" ? "、" : ", "))}</p>
        </div>
      ) : series.length ? (
        <EventStudyChart series={series} range={range} level={display.level} />
      ) : (
        <div className="chart-skeleton" aria-hidden="true" />
      )}
    </section>
  );

  const pVal = fit?.pretrend_test?.p;
  const metrics = fit && (
    <div className="metrics" data-testid="facts">
      <Metric label={T.observations} value={<GroupedInt n={fit.N} />} testid="fact-n"
        sub={baseFit && baseFit.N !== fit.N ? <>{T.baselineSmall} <GroupedInt n={baseFit.N} /></> : undefined} />
      <Metric label={chat ? T.clusters : `${T.clusters} · ${fit.inference?.clustvar || fit.spec.cluster.join("+")}`}
        value={fit.N_clust == null ? "—" : <GroupedInt n={fit.N_clust} />} testid="fact-clusters" />
      {!chat && <Metric label={T.df} value={fmt(fit.df_r, 0)} />}
      <Metric label={T.pretrendP} value={pVal == null ? "N/A" : fmt(pVal, 3)} testid="fact-pretrend"
        sub={!chat && fit.pretrend_test?.F != null ? `F = ${fmt(fit.pretrend_test.F, 3)}` : undefined} />
      {!chat && <Metric label={T.singletons} value={fit.num_singletons ?? 0} secondary />}
      {!chat && <Metric label={T.trimmed} value={fit.n_trimmed ?? 0} secondary />}
    </div>
  );

  const notices = fit && (
    <div className="notices">
      <SampleChange fit={fit} cmpBase={cmpBase} cmpPrev={cmpPrev} T={T} />
      {/* the under-identification card already says it: not repeated in the notices */}
      <Notices ws={fit.withheld ? ws.filter((w) => w.code !== "UNDERIDENTIFIED") : ws} T={T} lang={lang} />
    </div>
  );

  const coefTable = fit && !fit.withheld && (
    <CoefTable fit={fit} points={mainCI?.points ?? []} level={display.level} exploratory={!!fit.exploratory} T={T} lang={lang}
      open={chat ? true : undefined} />
  );

  const historyList = (
    <details className="section history" open={chat ? true : history.length > 0 && history.length < 6}>
      <summary>{T.history}<span className="hint">{T.historyCount(history.length)}</span></summary>
      <ol data-testid="history">
        {[...history].reverse().map((h) => {
          const sp = h.spec as any;
          const isBase = baseline?.job_id === h.job_id;
          const isCur = shown?.job.job_id === h.job_id;
          return (
            <li key={h.seq} className={`${isCur ? "is-current" : ""} ${isBase ? "is-base" : ""}`}>
              <div className="h-main">
                <span className="h-seq num">#{h.seq}</span>
                <span className="h-text">{h.kind === "fixed" ? T.fixedTag : ""}{T.historyRow(sp.controls?.join(" ") || T.none, sp.absorb?.join("+") ?? "",
                  sp.cluster?.join("+") ?? "", `${sp.lead_min}..${sp.lag_max}`, sp.endpoints, h.N == null ? "—" : String(h.N),
                  h.withheld ? T.underShort : `${T.pretrendP} ${fmt(h.pretrend_p, 3)}`)}
                  {h.epoch !== conn.epoch && <span className="hint">{T.oldData(h.epoch ?? 0)}</span>}
                  {isBase && <b className="h-base">{T.baseMark}</b>}</span>
              </div>
              <span className="h-meta hint num">{h.at}</span>
              <button className="link" onClick={() => restore(h)} disabled={reset}>{T.restore}</button>
            </li>
          );
        })}
      </ol>
    </details>
  );

  const sessionDetails = (
    <details className="section session-details" data-testid="session-details" open={chat ? true : undefined}>
      <summary>{T.sessionDetails}<span className="hint">{T.sdHint}</span></summary>
      <dl className="kv">
        <dt>{T.sdEngine}</dt><dd>{isMock ? T.sdEngineMock : "Stata"}</dd>
        <dt>{T.sdFrame}</dt><dd>{cfg.frame ?? "—"}</dd>
        <dt>{T.sdSession}</dt><dd data-testid="session-id">{conn.session_id}</dd>
        <dt>{T.sdEpoch}</dt><dd>{conn.epoch}</dd>
        <dt>{T.sdShown}</dt><dd>{shown ? `#${shown.version} · job ${shown.job.job_id} · ${fmt(shown.job.run_ms ?? null, 0)} ms` : "—"}</dd>
        {pending != null && <><dt>{T.sdPending}</dt><dd>#{pending}</dd></>}
        {fit && chat && <><dt>{T.df}</dt><dd>{fmt(fit.df_r, 0)}</dd><dt>{T.singletons}</dt><dd>{fit.num_singletons ?? 0}</dd>
          <dt>{T.trimmed}</dt><dd>{fit.n_trimmed ?? 0}</dd>
          <dt>t</dt><dd>{mainCI?.t != null && fit.df_r != null ? `t(${fmt(fit.df_r, 0)}) = ${fmt(mainCI.t, 4)}` : "—"}</dd></>}
        <dt>{T.sdHost}</dt><dd>{host ? `${host.name}${host.modelContext ? "" : T.noUpdateCtx}` : "—"}</dd>
        <dt>{T.sdLang}</dt><dd data-testid="lang-source">{(() => { const ls = langSource(); return T.sdLangVal(ls.pref, ls.hostLocale ?? "—", ls.browserLocale); })()}</dd>
        <dt>{T.sdPanel}</dt><dd>{panelId}</dd>
        <dt>{T.sdHeight}</dt><dd data-testid="panel-height" className="num">{panelH != null ? `${panelH} px` : "—"}</dd>
      </dl>
    </details>
  );

  const langBtn = (
    <ChoiceMenu label={T.language} icon="globe" testid="lang" value={langPref}
      short={langPref === "auto" ? T.langAuto : langPref === "zh" ? "中" : "EN"} onChange={chooseLang}
      options={[{ value: "auto", label: T.langAuto, hint: T.langAutoHint(lang === "zh" ? "简体中文" : "English") },
                { value: "en", label: "English", lang: "en" }, { value: "zh", label: "简体中文", lang: "zh-CN" }]} />
  );
  const themeBtn = <>{langBtn}<IconButton icon={theme === "dark" ? "moon" : "sun"} label={theme === "dark" ? T.themeLight : T.themeDark} onClick={toggleTheme} testid="theme" /></>;
  const noCtx = host && !host.modelContext && <div className="hint">{T.noModelContext}</div>;

  // ------------------------------------------------------------- A: chat card ----
  if (chat) {
    const ctlText = spec.controls.length ? spec.controls.join(", ") : T.none;
    const feText = spec.absorb.length ? spec.absorb.join(" + ") : T.none;
    const changed = (k: keyof Spec) => !!fit && JSON.stringify((fit.spec as any)[k]) !== JSON.stringify(spec[k]);
    const openSet = () => setSettingsOpen(!settingsOpen);
    return (
      <div ref={rootRef} className={`app lab ${fill} chat-mode ${reset ? "is-reset" : ""} ${isMock ? "is-mock" : ""} ${busy ? "is-busy" : ""}`}>
        {mockBanner}
        <div className="chat">
          <div className={`progress ${busy ? "on" : ""}`} role="progressbar" aria-hidden={!busy} aria-label={T.estimating} />
          <header className="chat-head">
            <BrandLockup app={T.app} />
            <div className="head-actions">
              {statusEl}
              <Menu label={T.more} testid="more" items={[
                { label: T.copyCode, icon: "copy", onClick: dox.copy, testid: "copy-do", disabled: actDisabled || dox.busy || !jobId, title: T.copyTitle },
                fit && !fit.withheld ? { label: T.coefTable, icon: "table", onClick: () => setExtra({ ...extra, coefs: !extra.coefs }), checked: extra.coefs, testid: "menu-coefs" } : null,
                { label: T.history, icon: "history", onClick: () => setExtra({ ...extra, history: !extra.history }), checked: extra.history, testid: "menu-history" },
                { label: T.sessionDetails, icon: "terminal", onClick: () => setExtra({ ...extra, details: !extra.details }), checked: extra.details, testid: "menu-details" },
                canFullscreen || transport.kind === "http" ? { label: T.openWorkbench, icon: "expand", onClick: () => void openWorkbench(), testid: "open-workbench" } : null,
              ]} />
              {themeBtn}
            </div>
          </header>
          <div className="chat-title">
            <h1>{T.title}</h1>
            <p className="subtitle">{T.subtitle}<span className="method-part"><span className="dot-sep" aria-hidden="true">·</span>{T.method}</span></p>
          </div>
          {alerts}
          <div className="pills" aria-label={T.modelSettings}>
            <span className="pill static pill-y"><span className="pill-k">{T.y}</span><span className="pill-v mono">{roles.outcome}</span></span>
            <Pill k={T.covariates} v={ctlText} onClick={openSet} controls="settings" testid="pill-controls" changed={changed("controls")} />
            <Pill k={T.fe} v={feText} onClick={openSet} controls="settings" testid="pill-fe" changed={changed("absorb")} />
            <Pill k={T.window} v={T.windowText(minus(spec.lead_min), plus(spec.lag_max))} onClick={openSet} controls="settings"
              testid="pill-window" changed={changed("lead_min") || changed("lag_max")} />
            <Pill icon="sliders" v={T.modelSettings} onClick={openSet} expanded={settingsOpen} controls="settings" testid="settings-toggle" />
          </div>
          {settingsOpen && (
            <section className="settings-panel" id="settings" aria-label={T.modelSettings}>
              {settings}
              <div className="settings-foot"><button onClick={() => setSettingsOpen(false)}>{T.done}</button></div>
            </section>
          )}
          {fit ? (
            <div className="chat-body">
              {fixedInfo}
              {metrics}
              {chartBlock}
              {pv && <Pretrend pv={pv} T={T} />}
              {notices}
            </div>
          ) : <Skeleton chat />}
          {baselineRow}
          <footer className="chat-actions">
            <div className="act-left">
              <ToolButton variant="secondary" icon="pin" label={T.pin} testid="pin" onClick={pin} disabled={pinDisabled || !fit} title={T.pinTitle} />
              <ToolButton variant="secondary" icon="image" label={T.exportFigure} testid="fig-toggle" expanded={figOpen && plotOK} controls="fig-tray"
                onClick={() => setFigOpen(!figOpen)} disabled={!plotOK} title={plotOK ? T.exportFigureTitle : T.noFigure} />
            </div>
            <ToolButton variant="primary" icon="download" label={T.exportDo} testid="save-do" onClick={() => void esx.start("do")}
              disabled={actDisabled || dox.busy || esx.busy || !jobId} title={T.exportDoTitle} />
          </footer>
          {esx.dialog}
          {esx.savedRow}
          {esx.errRow}
          {figTray}
          {fit && <DoExportPanel x={dox} />}
          {extra.coefs && coefTable}
          {extra.history && historyList}
          {extra.details && sessionDetails}
          {noCtx}
        </div>
      </div>
    );
  }

  // ------------------------------------------------------------ B: workbench ----
  return (
    <div ref={rootRef} className={`app lab ${fill} wb-mode ${reset ? "is-reset" : ""} ${isMock ? "is-mock" : ""} ${busy ? "is-busy" : ""}`}>
      {mockBanner}
      <header className="topbar wb-top">
        <BrandLockup app={T.app} size={20} />
        <div className="props" aria-label="variables">
          <span className="prop"><span className="k">Y</span>{roles.outcome}</span>
          <span className="prop"><span className="k">{T.unitFe}</span>{roles.id}</span>
          <span className="prop"><span className="k">{T.timeFe}</span>{roles.time}</span>
          <span className="prop"><span className="k">{T.firstTreat}</span>{roles.first_treat}</span>
          {roles.treat && <span className="prop"><span className="k">treat</span>{roles.treat}</span>}
        </div>
        <div className="wb-actions">
          {statusEl}
          {fit && (
            <Toolbar label={T.more}>
              <ToolButton icon="pin" label={T.pin} testid="pin" onClick={pin} disabled={pinDisabled} title={T.pinTitle} />
              <ToolButton icon="image" label={T.exportFigure} testid="fig-toggle" expanded={figOpen && plotOK} controls="fig-tray"
                onClick={() => setFigOpen(!figOpen)} disabled={!plotOK} title={plotOK ? T.exportFigureTitle : T.noFigure} />
              <ToolButton icon="copy" label={T.copyCode} testid="copy-do" onClick={dox.copy} disabled={actDisabled || dox.busy || !jobId} title={T.copyTitle} />
              <ToolSep />
              <ToolButton variant="primary" icon="download" label={T.exportDo} testid="save-do" onClick={() => void esx.start("do")}
                disabled={actDisabled || dox.busy || esx.busy || !jobId} title={T.exportDoTitle} />
            </Toolbar>
          )}
          {themeBtn}
          <Menu label={T.more} testid="more" items={[
            { label: displayMode === "fullscreen" ? T.backToCard : T.cardView, icon: "card", onClick: () => void backToCard(), testid: "card-view" },
          ]} />
        </div>
      </header>
      <div className={`progress ${busy ? "on" : ""}`} role="progressbar" aria-hidden={!busy} aria-label={T.estimating} />
      {alerts}
      <div className="cols">
        <aside className="sidebar controls" aria-label={T.modelSettings}>
          {settings}
          {historyList}
        </aside>
        <main className="main results" aria-label={T.title} aria-busy={busy}>
          <div className="wb-title">
            <h1>{T.title}</h1>
            <p className="subtitle">{T.subtitle}<span className="dot-sep" aria-hidden="true">·</span>{T.method}
              <span className="dot-sep" aria-hidden="true">·</span><span className="spec-line">{specText(spec, roles, lang)}</span></p>
          </div>
          {baselineRow}
          {esx.dialog}
          {esx.savedRow}
          {esx.errRow}
          {figTray}
          {fit && <DoExportPanel x={dox} />}
          {!fit && <Skeleton />}
          {fit && (
            <>
              {fixedInfo}
              {metrics}
              <div className="wb-chart">{chartBlock}</div>
              {pv && <Pretrend pv={pv} T={T} />}
              {notices}
              <div className={`wb-lower ${baseFit ? "has-cmp" : ""}`}>
                <div className="wb-lower-main">{coefTable}</div>
                {baseFit && baseline && <Comparison fit={fit} base={baseFit} seq={history.find((h) => h.job_id === baseline.job_id)?.seq ?? "—"} T={T} />}
              </div>
            </>
          )}
          {sessionDetails}
          {noCtx}
        </main>
      </div>
    </div>
  );
}

/** Settings shared by the chat card ("Model settings", expanded inside the card) and the workbench sidebar.
 *  Two groups: re-estimates (spec) and display only. In the chat card small option sets are choice pills
 *  (radio groups) instead of native dropdowns; the workbench keeps native selects. */
function Settings(p: {
  variant: "chat" | "workbench"; T: Strings; cfg: OpenConfig; spec: Spec; display: Display; setDisplay: (d: Display) => void;
  editSpec: (patch: Partial<Spec>) => void; can: (patch: Partial<Spec>) => boolean; rec: Recorded | null; baseline: Baseline | null;
  reset: boolean; inputErr: string | null; toggleIn: (l: string[], v: string) => string[];
}) {
  const { T, cfg, spec, display, setDisplay, editSpec, can, rec, baseline, toggleIn } = p;
  const chat = p.variant === "chat";
  const roles = cfg.roles;
  const leads = [] as number[];
  for (let k = spec.lead_min; k <= -1; k++) leads.push(k);
  const choose = <V extends string | number>(o: { testid: string; label: string; id?: string; value: V; options: { value: V; label: string; disabled?: boolean }[];
    onChange: (v: V) => void }) =>
    chat
      ? <ChoicePills name={o.testid} label={o.label} testid={o.testid} value={o.value} options={o.options} onChange={o.onChange} />
      : <select id={o.id} aria-label={o.label} data-testid={o.testid} value={String(o.value)}
          onChange={(e) => o.onChange((typeof o.value === "number" ? Number(e.target.value) : e.target.value) as V)}>
          {o.options.map((x) => <option key={String(x.value)} value={String(x.value)} disabled={x.disabled}>{x.label}</option>)}
        </select>;
  return (
    <div className={`settings ${chat ? "settings-chat" : "settings-wb"}`}>
      <fieldset className="group" disabled={p.reset}>
        <legend className="group-head"><span>{T.reestimates}</span><span className="hint">{T.reestimatesHint}</span></legend>
        {rec && <div className="hint" data-testid="mock-grid-note">{T.mockGrid}</div>}
        <Field label={T.fControls}>
          <div className="chips">
            {cfg.control_candidates.length === 0 && <span className="hint">{T.noCandidates}</span>}
            {cfg.control_candidates.map((c) => (
              <label key={c} className="chip">
                <input type="checkbox" data-testid={`ctl-${c}`} checked={spec.controls.includes(c)}
                  disabled={!can({ controls: toggleIn(spec.controls, c) })}
                  onChange={() => editSpec({ controls: cfg.control_candidates.filter((x) => x === c ? !spec.controls.includes(c) : spec.controls.includes(x)) })} />
                <span className="mono">{c}</span>
              </label>
            ))}
          </div>
        </Field>
        <Field label={T.fFe}>
          <div className="chips">
            {cfg.fe_candidates.map((v) => (
              <label key={v} className="chip">
                <input type="checkbox" data-testid={`fe-${v}`} checked={spec.absorb.includes(v)}
                  disabled={!can({ absorb: toggleIn(spec.absorb, v) })} onChange={() => editSpec({ absorb: toggleIn(spec.absorb, v) })} />
                <span>{v === roles.id ? `${T.unitFe} ` : v === roles.time ? `${T.timeFe} ` : ""}<span className="mono">{v}</span></span>
              </label>
            ))}
          </div>
        </Field>
        <Field label={T.fCluster} htmlFor={chat ? undefined : "f-cluster"}>
          {choose({ testid: "cluster", id: "f-cluster", label: T.fCluster, value: spec.cluster[0],
            options: cfg.cluster_candidates.map((v) => ({ value: v, label: v, disabled: !can({ cluster: [v] }) })), onChange: (v) => editSpec({ cluster: [v] }) })}
        </Field>
        <Field label={T.fWindow}>
          <div className="inline">
            {rec ? (
              <>
                {choose({ testid: "lead-min", label: T.leadMin, value: spec.lead_min,
                  options: withCurrent(rec.leadMins, spec.lead_min).map((k) => ({ value: k, label: minus(k), disabled: !can({ lead_min: k }) })),
                  onChange: (v) => editSpec({ lead_min: v }) })}
                <span className="sep">{T.to}</span>
                {choose({ testid: "lag-max", label: T.lagMax, value: spec.lag_max,
                  options: withCurrent(rec.lagMaxes, spec.lag_max).map((k) => ({ value: k, label: minus(k), disabled: !can({ lag_max: k }) })),
                  onChange: (v) => editSpec({ lag_max: v }) })}
              </>
            ) : (
              <>
                <input type="number" aria-label={T.leadMin} data-testid="lead-min" min={-20} max={-1} value={spec.lead_min}
                  onChange={(e) => editSpec({ lead_min: clampInt(e.target.value, -20, -1, spec.lead_min) })} />
                <span className="sep">{T.to}</span>
                <input type="number" aria-label={T.lagMax} data-testid="lag-max" min={0} max={20} value={spec.lag_max}
                  onChange={(e) => editSpec({ lag_max: clampInt(e.target.value, 0, 20, spec.lag_max) })} />
              </>
            )}
          </div>
        </Field>
        <Field label={T.fBase} htmlFor={chat ? undefined : "f-base"}>
          {choose({ testid: "base", id: "f-base", label: T.fBase, value: spec.base,
            options: leads.map((k) => ({ value: k, label: minus(k), disabled: (spec.endpoints === "bin" && k === spec.lead_min && k !== -1) || !can({ base: k }) })),
            onChange: (v) => editSpec({ base: v }) })}
        </Field>
        <Field label={T.fEndpoints} hint={T.fEndpointsHint}>
          <Segmented name="ep" label={T.fEndpointsHint} value={spec.endpoints} block={!chat} onChange={(v) => editSpec({ endpoints: v })}
            options={[{ value: "bin", label: T.epBin, testid: "ep-bin", disabled: !can({ endpoints: "bin" }) },
                      { value: "trim", label: T.epTrim, testid: "ep-trim", disabled: !can({ endpoints: "trim" }) }]} />
        </Field>
        <Field label={T.fSample}>
          <Segmented name="sm" label={T.fSample} value={spec.sampleMode} block={!chat} onChange={(v) => editSpec({ sampleMode: v })}
            options={[{ value: "dynamic", label: T.smDynamic, testid: "sm-dynamic", title: T.smDynamicTitle, disabled: !can({ sampleMode: "dynamic" }) },
                      { value: "fixed", label: T.smFixed, testid: "sm-fixed", title: T.smFixedTitle, disabled: !baseline || !can({ sampleMode: "fixed" }) }]} />
          <div className="hint">{spec.sampleMode === "fixed" ? T.smFixedHint : T.smDynamicHint}{!baseline && T.smNeedsBaseline}</div>
          {!cfg.unit_time_unique && <div className="hint warn-text">{T.notUnique(roles.id, roles.time)}</div>}
        </Field>
        <details className="advanced">
          <summary>{T.advanced}</summary>
          <label className="check">
            <input type="checkbox" data-testid="allow-under" checked={spec.allowUnderidentified} onChange={(e) => editSpec({ allowUnderidentified: e.target.checked })} />
            <span>{T.allowUnder}</span>
          </label>
        </details>
        {p.inputErr && <div className="notice-row error" role="alert"><StatusIcon sev="error" /><span>{p.inputErr}</span></div>}
      </fieldset>

      <fieldset className="group">
        <legend className="group-head"><span>{T.displayOnly}</span><span className="hint">{T.displayOnlyHint}</span></legend>
        <Field label={T.fLevel}>
          <Segmented name="level" label={T.fLevel} testid="level" value={display.level} onChange={(v) => setDisplay({ ...display, level: v })}
            options={withCurrent(LEVELS, display.level).map((l) => ({ value: l, label: `${l}%`, testid: `level-${l}` }))} />
        </Field>
        <Field label={T.fRange}>
          <div className="inline">
            <input type="number" aria-label={T.rangeFrom} data-testid="range-min" value={display.rangeMin} min={spec.lead_min} max={display.rangeMax}
              onChange={(e) => setDisplay({ ...display, rangeMin: clampInt(e.target.value, spec.lead_min, display.rangeMax, display.rangeMin) })} />
            <span className="sep">{T.to}</span>
            <input type="number" aria-label={T.rangeTo} data-testid="range-max" value={display.rangeMax} min={display.rangeMin} max={spec.lag_max}
              onChange={(e) => setDisplay({ ...display, rangeMax: clampInt(e.target.value, display.rangeMin, spec.lag_max, display.rangeMax) })} />
          </div>
        </Field>
        <Field label={T.fPalette}>
          <ChoicePills name="palette" label={T.fPalette} testid="palette" value={display.palette as string}
            options={(["blue", "green", "mono"] as const).map((v) => ({ value: v, label: v === "blue" ? T.palIndigo : v === "green" ? T.palGreen : T.palMono,
              swatch: [paletteColors(v).main] }))}
            onChange={(v) => setDisplay({ ...display, palette: v as Display["palette"] })} />
        </Field>
        <Field label={T.fBaseline}>
          <Switch label={T.overlayBaseline} testid="show-baseline" checked={display.showBaseline} onChange={(v) => setDisplay({ ...display, showBaseline: v })} />
        </Field>
      </fieldset>
    </div>
  );
}

/** Placeholder with the final layout's footprint (no layout jump when the first result arrives). */
function Skeleton({ chat }: { chat?: boolean }) {
  return (
    <div className="skeleton" aria-hidden="true">
      <div className="metrics">{[0, 1, 2].map((i) => <div key={i} className="metric"><div className="sk sk-k" /><div className="sk sk-v" /></div>)}</div>
      <div className={chat ? "" : "wb-chart"}><div className="chart-skeleton" /></div>
    </div>
  );
}

/** Pre-trend joint test (ref-1 box): three states told apart by a neutral glyph and the fixed wording, never
 *  by colour (a significant pre-trend is not "red", an insignificant one is not "green"). Always visible. */
function Pretrend({ pv, T }: { pv: PretrendView; T: Strings }) {
  const stat = pv.F != null || pv.p != null ? `F = ${fmt(pv.F ?? null, 3)}, p = ${fmt(pv.p ?? null, 3)}` : null;
  return (
    <div className="pretrend" data-testid="pretrend" data-state={pv.state} title={T.ptTitle[pv.state]}>
      <svg className="icon pt-glyph" width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
        {pv.state === "significant" ? <circle cx="8" cy="8" r="5.5" fill="currentColor" />
          : pv.state === "not_significant" ? <circle cx="8" cy="8" r="5.25" fill="none" stroke="currentColor" strokeWidth="1.5" />
          : <circle cx="8" cy="8" r="5.25" fill="none" stroke="currentColor" strokeWidth="1.5" strokeDasharray="2.2 2.2" />}
      </svg>
      <div className="pt-body">
        <span className="pt-label">{T.pretrendTitle}</span>
        <span className="pt-text">{pv.state === "unavailable" ? pv.text.replace(/^(前期趋势检验：|Pre-trend test: )/, "") : pv.text}</span>
      </div>
      {stat && <span className="pt-stat num" title={pv.stat}>{stat}</span>}
    </div>
  );
}

/** Notices (ref-1: one line each). Errors and the key cautions get their own row (always visible,
 *  click to read the full text); the method notes (absorbing treatment assumed, staggered timing / TWFE bias)
 *  and minor information fold into one "Methodological notes" row that names them. */
const OWN_ROW = (w: Warning) => w.severity === "error" || (w.severity === "caution" && !METHOD_CODES.has(w.code));
const METHOD_CODES = new Set(["ABSORBING_ASSUMED", "STAGGERED_ADOPTION"]);
function Notices({ ws, T, lang }: { ws: Warning[]; T: Strings; lang: Lang }) {
  if (!ws.length) return null;
  const rows = ws.filter(OWN_ROW);
  const folded = ws.filter((w) => !OWN_ROW(w));
  const short = (w: Warning) => pick(NOTICE_SHORT[w.code], lang) || T.sev[w.severity];
  const method = folded.filter((w) => METHOD_CODES.has(w.code));
  return (
    <div className="notice-list" data-testid="warnings">
      {rows.map((w) => (
        <details key={w.code} className={`notice-row ${w.severity}`} data-code={w.code} role={w.severity === "error" ? "alert" : undefined}>
          <summary><StatusIcon sev={w.severity} /><b>{short(w)}</b><span className="nr-sep">·</span><span className="nr-text">{pick(w, lang)}</span></summary>
          <p className="nr-full">{pick(w, lang)}</p>
        </details>
      ))}
      {folded.length > 0 && (
        <details className="notice-row method" data-testid="method-notes">
          <summary>
            <span className="nr-names">{method.length ? method.map(short).join(" · ") : folded.map(short).join(" · ")}</span>
            <span className="nr-sep">·</span><span className="nr-title">{method.length ? T.methodNotes : T.notes}</span>
            {folded.length > 1 && <span className="count num">{folded.length}</span>}
          </summary>
          <ul>{folded.map((w) => <li key={w.code} className={w.severity} data-code={w.code}><b>{short(w)}</b> — {pick(w, lang)}</li>)}</ul>
        </details>
      )}
    </div>
  );
}

/** Dropdown values incl. the current one (a restored spec can be off the grid; it then shows, disabled). */
function withCurrent(vals: number[], cur: number): number[] {
  return vals.includes(cur) ? vals : [...vals, cur].sort((a, b) => a - b);
}

function clampInt(v: string, lo: number, hi: number, fallback: number) {
  const n = Math.round(Number(v));
  return Number.isFinite(n) ? Math.min(hi, Math.max(lo, n)) : fallback;
}

type Cmp = { available: boolean; same?: boolean; only_here?: number; only_ref?: number };
function SampleChange(props: { fit: FitResult; cmpBase?: Cmp; cmpPrev?: Cmp; T: Strings }) {
  const { T } = props;
  const parts: string[] = [];
  const say = (who: string, c?: Cmp) => {
    if (!c || !c.available) return;
    parts.push(c.same ? T.sampleSame(who) : T.sampleDiff(who, c.only_here ?? 0, c.only_ref ?? 0));
  };
  say(T.whoBaseline, props.cmpBase);
  say(T.whoPrev, props.cmpPrev);
  if (!parts.length) return null;
  const changed = [props.cmpBase, props.cmpPrev].some((c) => c && c.available && !c.same);
  return (
    <div className={`notice-row sample ${changed ? "caution changed" : "quiet"}`} data-testid="sample-change" role={changed ? "status" : undefined}>
      {changed ? <StatusIcon sev="caution" /> : <Icon name="info" size={16} />}
      <span>{changed ? <b>{T.sampleChanged}<span className="nr-sep">·</span></b> : null}{parts.join(" · ")}</span>
    </div>
  );
}

/** Under-identified: the chart leaves; the reason and the remedies take its place . */
function Underidentified({ fit, T, lang }: { fit: FitResult; T: Strings; lang: Lang }) {
  const w = fit.warnings.find((x) => x.code === "UNDERIDENTIFIED");
  const ks = fit.identification.extra_normalized_periods;
  return (
    <div className="under-card" data-testid="underidentified" role="alert">
      <div className="under-head"><StatusIcon sev="error" />{T.underTitle}</div>
      <p className="under-reason">{pick(w, lang)}</p>
      <div className="under-periods"><span>{T.underPeriods}</span>
        {ks.length ? ks.map((k) => <span key={k} className="period-chip num">{minus(k)}</span>) : <span className="num">—</span>}</div>
      {fit.identification.remedies && fit.identification.remedies.length > 0 && (
        <div className="under-fix">
          <div className="under-sub">{T.underRemedies}</div>
          <ol>{fit.identification.remedies.map((r) => <li key={r.code}>{pick(r, lang)}</li>)}</ol>
        </div>
      )}
      <p className="hint">{T.underAdvanced}</p>
    </div>
  );
}

/** Workbench: current result next to the pinned baseline (same facts, two columns). */
function Comparison({ fit, base, seq, T }: { fit: FitResult; base: FitResult; seq: number | string; T: Strings }) {
  const rows: [string, any, any][] = [
    [T.cmpControls, fit.spec.controls.join(" ") || T.none, base.spec.controls.join(" ") || T.none],
    [T.observations, <GroupedInt n={fit.N} />, <GroupedInt n={base.N} />],
    [T.clusters, fit.N_clust ?? "—", base.N_clust ?? "—"],
    [T.pretrendP, fmt(fit.pretrend_test?.p ?? null, 3), fmt(base.pretrend_test?.p ?? null, 3)],
    [T.singletons, fit.num_singletons ?? 0, base.num_singletons ?? 0],
  ];
  return (
    <section className="cmp" data-testid="comparison" aria-label={T.comparison(seq)}>
      <div className="cmp-head"><b>{T.comparison(seq)}</b><span className="hint">{T.cmpSame}</span></div>
      <table>
        <thead><tr><th scope="col"><span className="sr-only">—</span></th><th scope="col">{T.cmpCurrent}</th><th scope="col">{T.cmpBase} #{seq}</th></tr></thead>
        <tbody>{rows.map(([k, a, b]) => <tr key={k}><td>{k}</td><td>{a}</td><td>{b}</td></tr>)}</tbody>
      </table>
    </section>
  );
}

function CoefTable({ fit, points, level, exploratory, T, lang, open }: { fit: FitResult; points: CiPoint[]; level: number; exploratory: boolean;
  T: Strings; lang: Lang; open?: boolean }) {
  const byK = new Map(points.map((p) => [p.rel_time, p]));
  const rows = [] as { k: number; label: string; coef: string; ci: string; n: number | string; note: string }[];
  for (let k = fit.spec.lead_min; k <= fit.spec.lag_max; k++) {
    if (k === fit.spec.base) {
      rows.push({ k, label: minus(k), coef: "0", ci: "—", n: "—", note: T.coefBase });
      continue;
    }
    const c = fit.coefficients.find((x) => x.rel_time === k);
    if (!c) continue;
    const p = byK.get(k);
    const label = c.binned ? (k === fit.spec.lead_min ? `≤${minus(k)}` : `≥${k}`) : minus(k);
    rows.push({
      k, label,
      coef: c.omitted ? T.notEstimableCell : fmt(c.coef),
      ci: c.omitted ? "—" : `[${fmt(p?.lo ?? null)}, ${fmt(p?.hi ?? null)}]`,
      n: c.n_obs_in_sample,
      note: c.omitted ? omitReason(c.omitted_reason, lang) : c.binned ? T.coefBinned : "",
    });
  }
  return (
    <details className="section coefs" open={open ?? exploratory}>
      <summary>{exploratory ? T.exploratoryTable : T.coefTable}<span className="hint">{T.ci(level)}</span></summary>
      <div className="table-wrap">
        <table data-testid="coef-table">
          <thead><tr><th scope="col">{T.coefRel}</th><th scope="col">{T.coefCoef}</th><th scope="col">{T.coefCI(level)}</th><th scope="col">{T.coefN}</th><th scope="col"><span className="sr-only">{T.coefNote}</span></th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.k} data-k={r.k}><td>{r.label}</td><td>{r.coef}</td><td>{r.ci}</td><td>{r.n}</td><td className="hint">{r.note}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

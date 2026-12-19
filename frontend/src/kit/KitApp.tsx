// The Kit panel (ui://stata-apps/chart.html): one card for every Kit spec, dispatched on spec.kind. Table kinds use
// the Table Kit components, chart kinds (chart.xy / chart.point_interval) the Chart Kit components. Layout A (chat card) of the C3 design system:
// brand row -> title + subtitle -> always-visible warnings -> view controls -> the table -> notes -> actions.
import { useEffect, useMemo, useRef, useState } from "react";
import { BrandLockup, ChoiceMenu, Icon, IconButton, Segmented, applyTheme, currentTheme, useTheme } from "../design";
import { ExportDialog, ExportSavedRow, type ExportFormatOption, type ExportRequest, type ExportSaved } from "../ExportDialog";
import { cleanName } from "../exportPath";
import { setLangPref, useLang, useLangPref, type LangPref } from "../i18n";
import { TransportError, type HostInfo } from "../transport";
import { useK } from "./i18n";
import { layout, mergeView, pick, toTsv } from "./layout";
import { KitTable, TableControls } from "./TableKit";
import { ChartControls, KitChart, PaperPreview, chartTsv } from "./ChartKit";
import { GraphView } from "./GraphView";
import { chartFigure } from "../pubfig/chart";
import { renderPng, toBase64 } from "../pubfig/png";
import type { KitExportResult, KitOpen, KitState, KitTransport, VarInfo } from "./transport";
import type { ChartSpec, ChartView, GraphSpec, KitSpec, ModelsSpec, PointIntervalSpec, TableSpec, TableView } from "./types";
import { defaultChartView, isChart, isGraph, isTable } from "./types";

type Problem = null | { kind: "no_session" | "session_reset" | "error"; message: string };

export function KitApp({ transport, engineHint }: { transport: KitTransport; engineHint?: string | null }) {
  const K = useK();
  const lang = useLang();
  const langPref = useLangPref();
  const theme = useTheme();
  const [host, setHost] = useState<HostInfo | null>(null);
  const [spec, setSpec] = useState<KitSpec | null>(null);
  const [view, setViewState] = useState<TableView>(mergeView("table.grid"));
  const [cview, setCView] = useState<ChartView>(defaultChartView());
  const [conn, setConn] = useState<KitState | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<Problem>(null);
  const [rerunErr, setRerunErr] = useState<string | null>(null);
  // every chart card shows either the interactive chart or the black-and-white paper figure (the SVG
  // the export writes), like Table Kit's three-line mode
  const [cmode, setCMode] = useState<"browse" | "paper">("browse");
  // after a switch the figure (paper sheet or chart) is scrolled into view when it is not already
  const scrollWant = useRef(false);
  const switchMode = (m: "browse" | "paper") => { scrollWant.current = true; setCMode(m); };
  useEffect(() => {
    if (!scrollWant.current) return;
    scrollWant.current = false;
    const el = document.querySelector<HTMLElement>(cmode === "paper" ? "[data-testid=ck-paper-desk]" : "[data-testid=ck-canvas]");
    if (!el) return;
    const r = el.getBoundingClientRect();
    if (r.top < 0 || r.top > window.innerHeight - Math.min(r.height, window.innerHeight * 0.6)) el.scrollIntoView({ block: "nearest" });
  }, [cmode]);
  const [vars, setVars] = useState<VarInfo[] | null>(null);
  const [ests, setEsts] = useState<string[] | null>(null);
  const [editing, setEditing] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [mock, setMock] = useState<boolean>(engineHint === "mock");
  const sessionRef = useRef<string | null>(null);

  const open = (o: KitOpen) => {
    setSpec(o.spec);
    sessionRef.current = o.spec.provenance.session_id;
    if (isTable(o.spec)) setViewState(mergeView(o.spec.kind, o.view ?? {}));
    else setCView(defaultChartView(o.spec, (o.view ?? {}) as Partial<ChartView>));
    setConn({ session_id: o.spec.provenance.session_id, epoch: o.spec.provenance.epoch, worker_alive: true, engine: "" });
    setProblem(null);
    setRerunErr(null);
    setEditing(false);
    if (o.mock) setMock(true);
  };

  useEffect(() => {
    transport.connect(open, undefined, (st) => track(st)).then(setHost).catch((e) => setProblem({ kind: "error", message: String(e?.message ?? e) }));
    transport.prefs().then((p) => { if (p?.ui_lang) setLangPref(p.ui_lang, false); }).catch(() => {});
  }, []);

  // pickers: variables (summary groups) and stored estimates (regression columns); read-only, cheap
  useEffect(() => {
    if (!spec) return;
    const sid = sessionRef.current;
    if (isGraph(spec)) return;
    if (isChart(spec)) {
      const est = spec.kind === "chart.point_interval" && (spec as PointIntervalSpec).source === "estimates";
      if (est && ests == null) transport.estimates(sid).then((r) => { setEsts(r.names); track(r); }).catch(() => {});
      if (!est && vars == null) transport.vars(sid).then((r) => { setVars(r.vars); track(r); }).catch(() => {});
      return;
    }
    if (!isTable(spec)) return;
    if (spec.kind === "table.grid" && vars == null) transport.vars(sid).then((r) => { setVars(r.vars); track(r); }).catch(() => {});
    if (spec.kind === "table.models" && ests == null) transport.estimates(sid).then((r) => { setEsts(r.names); track(r); }).catch(() => {});
  }, [spec?.id]);

  const track = (st: Partial<KitState>) => {
    if (st && "epoch" in st) setConn((c) => ({ ...(c ?? { worker_alive: true, engine: "" }), ...st } as KitState));
  };
  const fail = (e: any) => {
    const sc = e instanceof TransportError ? (e.payload as any) : null;
    if (sc?.status === "no_session") setProblem({ kind: "no_session", message: e.message });
    else if (sc?.status === "session_reset") setProblem({ kind: "session_reset", message: e.message });
    else if (sc?.status === "invalid_arguments" && sc.message) setProblem({ kind: "error", message: lang === "zh" && sc.message_zh ? sc.message_zh : sc.message });
    else setProblem({ kind: "error", message: String(e?.message ?? e) });
    if (sc) track(sc);
  };

  // Panel re-runs: the controls stay usable while Stata works; the newest choice wins (a reply to an
  // older request is dropped) and patches build on the spec the user sees, plus the choices still in flight.
  const seq = useRef(0);
  const pending = useRef<Record<string, unknown>>({});
  const refetch = async (patch: Record<string, unknown>) => {
    if (!spec) return;
    const my = ++seq.current;
    pending.current = { ...pending.current, ...patch };
    const all = pending.current;
    setBusy(true);
    setProblem(null);
    try {
      const r = await transport.data(spec.id, sessionRef.current, all);
      if (my !== seq.current) return;
      setRerunErr(null);
      transport.follow?.(r.spec.id);
      setSpec(r.spec);
      track(r);
      if (r.spec.kind === "table.models" || r.spec.kind === "table.grid") setEsts((x) => x);
    } catch (e) {
      if (my === seq.current) {
        // a chart keeps the previous picture and shows the reason over the plot (no row is inserted
        // above the chart, nothing is cleared); a lost session is still a card-level problem
        const sc = e instanceof TransportError ? (e.payload as any) : null;
        if (isChart(spec) && sc?.status !== "no_session" && sc?.status !== "session_reset") {
          setRerunErr(sc?.message ? (lang === "zh" && sc.message_zh ? sc.message_zh : sc.message) : String((e as any)?.message ?? e));
          if (sc) track(sc);
        } else fail(e);
      }
    } finally {
      if (my === seq.current) { setBusy(false); pending.current = {}; }
    }
  };
  const onView = (v: Partial<TableView>) => setViewState((cur) => ({ ...cur, ...v }));

  const chooseLang = (p: LangPref) => { setLangPref(p); transport.prefs({ ui_lang: p }).catch(() => {}); };
  const langBtn = (
    <ChoiceMenu label={K.language} icon="globe" testid="lang" value={langPref} short={langPref === "auto" ? K.langAuto : langPref === "zh" ? "中" : "EN"}
      onChange={chooseLang} options={[{ value: "auto", label: K.langAuto }, { value: "en", label: "English", lang: "en" }, { value: "zh", label: "简体中文", lang: "zh-CN" }]} />
  );
  const themeBtn = <IconButton icon={theme === "dark" ? "moon" : "sun"} label={theme === "dark" ? K.themeLight : K.themeDark}
    onClick={() => applyTheme(currentTheme() === "dark" ? "light" : "dark")} testid="theme" />;

  const appName = !spec ? K.appTable : spec.kind === "table.models" ? K.appRegression : spec.kind === "table.matrix" ? K.appCorrelation
    : spec.kind === "table.grid" ? K.appSummary : isGraph(spec) ? K.appGraph : chartAppName(spec, K);
  // a Stata graph is not tied to the data epoch (it stays what Stata drew), so a graph view is never "stale"
  const stale = !!spec && !isGraph(spec) && !!conn && conn.epoch != null && spec.provenance.epoch != null &&
    (conn.epoch !== spec.provenance.epoch || (conn.session_id != null && conn.session_id !== spec.provenance.session_id));

  const exp = useKitExport(transport, spec, view, cview, (z) => setCView((c) => ({ ...c, size: z })), lang, sessionRef, host, fail);
  const copy = async () => {
    if (!spec || !(isTable(spec) || isChart(spec))) return;
    try {
      await navigator.clipboard.writeText(isTable(spec) ? toTsv(layout(spec, view, lang)) : chartTsv(spec, lang));
      setToast(isTable(spec) ? K.copied : K.dataCopied);
    } catch {
      setToast(K.copyFail);
    }
    setTimeout(() => setToast(null), 3000);
  };
  const copyRerun = async () => {
    const code = (spec as ModelsSpec)?.rerun_code;
    if (!code) return;
    try { await navigator.clipboard.writeText(code); setToast(K.rerunCopied); } catch { setToast(K.copyFail); }
    setTimeout(() => setToast(null), 3000);
  };

  const subtitle = spec ? pick(spec.subtitle ?? null, lang) : "";
  const pv = spec?.provenance;
  const audit = spec && "sample_check" in spec ? spec.sample_check?.audit : null;
  const range = pv?.sample.n_range;
  const n = pv?.sample.n ?? (range && range[0] === range[1] ? range[0] : null);
  return (
    <div className={`app kit chat-mode ${mock ? "is-mock" : ""} ${busy ? "is-busy" : ""}`} data-testid="kit-app">
      {mock && (
        <div className="mock-banner" role="note"><span className="mock-tag">{K.mock}</span><b>{K.mockText}</b></div>
      )}
      <div className="chat">
        <div className={`progress ${busy ? "on" : ""}`} role="progressbar" aria-hidden={!busy} aria-label={K.refreshing} />
        <header className="chat-head">
          <BrandLockup app={appName} />
          <div className="head-actions">{langBtn}{themeBtn}</div>
        </header>
        {!spec && !problem && (
          <div className="kit-empty" data-testid="kit-waiting"><p>{K.waiting}</p><p className="hint">{K.waitingHint}</p></div>
        )}
        {problem && (
          <div className={`notice-row ${problem.kind === "error" ? "error" : "caution"} kit-problem`} role="alert" data-testid={`kit-${problem.kind}`}>
            <Icon name="info" />
            <span>{problem.kind === "no_session" ? <><b>{K.noSessionTitle}</b> {K.noSessionBody}</>
              : problem.kind === "session_reset" ? <><b>{K.resetTitle}</b> {K.resetBody}</> : <>{K.error}{problem.message}</>}</span>
          </div>
        )}
        {spec && (
          <>
            <div className="chat-title">
              <h1 data-testid="kit-title">{pick(spec.title ?? null, lang)}</h1>
              {subtitle && <p className="subtitle">{subtitle}</p>}
            </div>
            {stale && (
              <div className="notice-row caution" role="alert" data-testid="kit-stale">
                <Icon name="info" /><span>{isChart(spec) ? K.staleChart(spec.provenance.epoch, conn!.epoch) : K.stale(spec.provenance.epoch, conn!.epoch)}</span>
                <button type="button" className="link" onClick={() => refetch({})} disabled={busy} data-testid="kit-refresh">{K.refresh}</button>
              </div>
            )}
            {audit && (
              <details className="hint"><summary>{lang === "zh" ? "方法 / 来源" : "Method / source"}</summary>
                {pick(audit, lang)}
              </details>
            )}
            {spec.warnings.map((w) => w.code === "version_unknown" ?
              <div key={w.en} className="hint" data-testid="kit-warn-version_unknown">{pick(w, lang)}</div> : (
              <div key={w.code + w.en} className={`notice-row ${w.code === "mock" ? "neutral" : "caution"}`} role="alert" data-testid={`kit-warn-${w.code}`}>
                <Icon name="info" /><span>{pick(w, lang)}</span>
                {w.code === "sample_differs" && spec.warnings.some(x => x.code === "version_changed") &&
                  <span>{lang === "zh" ? "复跑前请恢复原始数据。" : "Restore the original data before rerunning."}</span>}
                {w.code === "sample_differs" && (spec as ModelsSpec).rerun_code &&
                  <button type="button" className="link" onClick={copyRerun} data-testid="kit-rerun">{K.rerun}</button>}
              </div>
            ))}
            {isTable(spec) ? (
              <TableBody spec={spec} view={view} onView={onView} onRefetch={refetch} busy={busy} vars={vars} ests={ests} editing={editing} setEditing={setEditing} />
            ) : isGraph(spec) ? (
              <GraphView spec={spec as GraphSpec} transport={transport} sessionId={sessionRef.current} host={host} busy={busy}
                onSwitch={(name) => refetch({ name })} onError={fail} />
            ) : isChart(spec) ? (
              <>
                <div className="tk-fields ck-modebar" data-testid="ck-modebar">
                  <Segmented name="ck-mode" label={K.mode} value={cmode} testid="ck-mode" onChange={switchMode}
                    options={[{ value: "browse", label: K.chartBrowse, testid: "ck-mode-browse" }, { value: "paper", label: K.chartPaper, testid: "ck-mode-paper" }]} />
                  {cmode === "paper" && (
                    <Segmented name="ck-psize" label={K.figWidth} value={cview.size} testid="ck-psize" onChange={(z) => setCView((c) => ({ ...c, size: z }))}
                      options={[{ value: "single", label: K.figSingle, testid: "ck-psize-single" }, { value: "double", label: K.figDouble, testid: "ck-psize-double" }]} />
                  )}
                </div>
                {/* paper mode folds the editing controls away so the figure is right under the switch */}
                {cmode === "browse" && <ChartControls spec={spec} view={cview} onView={(v) => setCView((c) => ({ ...c, ...v }))} onRefetch={refetch} busy={busy} vars={vars} estimates={ests} />}
                {cmode === "paper"
                  ? <PaperPreview spec={spec} view={cview} busy={busy} error={rerunErr} onDismiss={() => setRerunErr(null)} />
                  : <KitChart spec={spec} view={cview} busy={busy} error={rerunErr} onDismiss={() => setRerunErr(null)} />}
              </>
            ) : (
              <div className="notice-row info" data-testid="kit-chart-pending"><Icon name="info" /><span>{K.nodeEdgePending}</span></div>
            )}
            {exp.dialog}
            {exp.savedRow}
            {toast && <div className="hint kit-toast" role="status" data-testid="kit-toast">{toast}</div>}
            <footer className="actions kit-actions">
              <span className="hint kit-prov" data-testid="kit-prov" title={pv?.commands.join("\n")}>
                {isGraph(spec) ? K.drawnBy : K.numbersFrom}: <span className="mono">{pv?.source}</span>{pv?.stata_version ? ` · Stata ${pv.stata_version}` : ""}
                {n != null ? ` · N = ${n.toLocaleString("en-US")}`
                  : range ? ` · N ${range[0].toLocaleString("en-US")}–${range[1].toLocaleString("en-US")}` : ""}
              </span>
              <span className="kit-buttons">
                {!isGraph(spec) && <button type="button" className="btn secondary" onClick={copy} disabled={!isTable(spec) && !isChart(spec)} data-testid="kit-copy"><Icon name="copy" />{isChart(spec) ? K.copyData : K.copy}</button>}
                <button type="button" className="btn primary" onClick={() => exp.start()} disabled={(!isTable(spec) && !isChart(spec) && !(isGraph(spec) && spec.name)) || exp.busy} data-testid="kit-export"><Icon name="download" />{K.export}</button>
              </span>
            </footer>
          </>
        )}
      </div>
    </div>
  );
}

function TableBody(p: { spec: TableSpec; view: TableView; onView: (v: Partial<TableView>) => void; onRefetch: (patch: Record<string, unknown>) => void;
  busy: boolean; vars: VarInfo[] | null; ests: string[] | null; editing: boolean; setEditing: (b: boolean) => void }) {
  return (
    <>
      <TableControls spec={p.spec} view={p.view} onView={p.onView} onRefetch={p.onRefetch} busy={p.busy} vars={p.vars} estimates={p.ests}
        editing={p.editing} setEditing={p.setEditing} />
      <KitTable spec={p.spec} view={p.view} editing={p.editing} onView={p.onView} />
    </>
  );
}

// ------------------------------------------------------------------------------- export ----
function chartAppName(spec: KitSpec, K: ReturnType<typeof useK>): string {
  const r = spec.recipe;
  if (r === "point_interval") return (spec as PointIntervalSpec).source === "estimates" ? K.appCoef : K.appMeans;
  if (r === "step" && (spec.args as any)?.source === "km") return K.appKM;
  if (r === "facet" && (spec.args as any)?.of === "matrix") return K.appMatrix;
  return ({ line: K.appLine, scatter: K.appScatter, bar: K.appBar, histogram: K.appHistogram, density: K.appDensity,
    box: K.appBox, band: K.appBand, area: K.appArea, spike: K.appSpike, step: K.appStep, heatmap: K.appHeatmap, pie: K.appPie,
    facet: K.appFacet, mediation: K.appMediation, path: K.appPath, network: K.appNetwork } as Record<string, string>)[r ?? ""] ?? K.appChart;
}

const CHART_FORMATS: (ExportFormatOption & { mime: string; binary?: boolean })[] = [
  { value: "svg", label: "SVG", ext: ".svg", mime: "image/svg+xml" },
  { value: "png", label: "PNG 300 dpi", ext: ".png", mime: "image/png", binary: true },
  { value: "pdf", label: "PDF (Stata)", ext: ".pdf", mime: "application/pdf", binary: true },
  { value: "csv", label: "CSV", ext: ".csv", mime: "text/csv" },
  { value: "do", label: "Stata .do", ext: ".do", mime: "text/plain" },
];

const GRAPH_FORMATS: (ExportFormatOption & { mime: string; binary?: boolean })[] = [
  { value: "png", label: "PNG", ext: ".png", mime: "image/png", binary: true },
  { value: "svg", label: "SVG", ext: ".svg", mime: "image/svg+xml" },
  { value: "pdf", label: "PDF", ext: ".pdf", mime: "application/pdf", binary: true },
];

const FORMATS: (ExportFormatOption & { mime: string; binary?: boolean })[] = [
  { value: "docx", label: "Word", ext: ".docx", mime: "application/vnd.openxmlformats-officedocument.wordprocessingml.document", binary: true },
  { value: "xlsx", label: "Excel", ext: ".xlsx", mime: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", binary: true },
  { value: "tex", label: "LaTeX", ext: ".tex", mime: "text/x-tex" },
  { value: "md", label: "Markdown", ext: ".md", mime: "text/markdown" },
  { value: "csv", label: "CSV", ext: ".csv", mime: "text/csv" },
  { value: "do", label: "Stata .do", ext: ".do", mime: "text/plain" },
];

function useKitExport(transport: KitTransport, spec: KitSpec | null, view: TableView, cview: ChartView, setSize: (z: "single" | "double") => void,
  lang: "en" | "zh", sessionRef: { current: string | null }, host: HostInfo | null, fail: (e: any) => void) {
  const zh = lang === "zh";
  const chart = !!spec && isChart(spec);
  const graph = !!spec && isGraph(spec);
  const size = cview.size;   // one width for the paper preview and the export
  const [info, setInfo] = useState<KitExportResult | null>(null);
  const [saved, setSaved] = useState<ExportSaved | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { setInfo(null); setSaved(null); }, [spec?.id]);
  const v = useMemo(() => view, [view]);
  const start = async () => {
    if (!spec) return;
    setBusy(true);
    setSaved(null);
    try {
      setInfo(await transport.export(sessionRef.current, { spec_id: spec.id, format: graph ? "png" : "do", view: v, lang }));
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };
  const figureFor = async (fmt: string): Promise<string | undefined> => {
    if (!chart || (fmt !== "svg" && fmt !== "png")) return undefined;
    const fig = chartFigure(spec as ChartSpec, cview, lang, size);
    return fmt === "svg" ? fig.svg : toBase64(await renderPng(fig, 300));
  };
  const onSave = async (req: ExportRequest): Promise<ExportSaved> => {
    const figure = await figureFor(req.format);
    const r = await transport.export(sessionRef.current, { spec_id: spec!.id, format: req.format, view: chart ? (cview as any) : v, lang, path: req.path, write: true,
      snapshot: req.snapshot, figure, size });
    return { path: r.path ?? req.path, snapshotPath: r.snapshot_path, bytes: r.bytes };
  };
  const base = cleanName(info?.suggested_name || (graph ? "graph" : chart ? "chart" : "table"));
  const formats = graph ? GRAPH_FORMATS.map((f) => f.value === "pdf" && spec?.warnings.some((w) => w.code === "mock") ? { ...f, disabled: true, title: zh ? "模拟引擎没有 Stata，不能导出 PDF" : "The Mock engine has no Stata to export PDF" } : f)
    : chart ? CHART_FORMATS.map((f) => f.value === "pdf" && spec?.warnings.some((w) => w.code === "mock") ? { ...f, disabled: true, title: zh ? "模拟引擎没有 Stata，不能画 PDF" : "The Mock engine has no Stata to draw the PDF" } : f) : FORMATS;
  const sizeCtl = (
    <Segmented name="ck-size" label={zh ? "图宽" : "Figure width"} value={size} testid="ck-size" onChange={setSize}
      options={[{ value: "single", label: zh ? "单栏 3.5 英寸" : "Single column 3.5 in", testid: "ck-size-single" }, { value: "double", label: zh ? "双栏 7 英寸" : "Double column 7 in", testid: "ck-size-double" }]} />
  );
  const chartNote = (fmt: string) => fmt === "csv" ? <p className="hint xd-sub">{zh ? "图上画的每个数（全精度，长格式），UTF-8。" : "Every number the chart draws (full precision, long format), UTF-8."}</p>
    : <div className="xd-sub ck-xd">{sizeCtl}<p className="hint">{fmt === "svg" || fmt === "png" ? (zh ? "黑白论文图（白底黑字，灰度区分系列），由面板按同一份数字画出。" : "Black-and-white paper figure (grayscale series), drawn by the panel from the same numbers.")
      : fmt === "pdf" ? (zh ? "由 Stata 按同一份数字画出并 graph export。" : "Drawn by Stata from the same numbers, then graph export.")
      : (zh ? "在新的 Stata 里重跑取数命令，用 assert 逐个核对图上的数字，再画出论文图。" : "Re-runs the Stata commands behind the chart, checks every number with assert, then draws the paper figure.")}</p></div>;
  const dialog = info && spec && (
    <ExportDialog key={spec.id} formats={formats} initialFormat={graph ? "png" : chart ? "svg" : "docx"} initialDir={info.default_dir ?? null}
      nameFor={() => base}
      snapshotFor={(fmt) => fmt === "do" && info.snapshot_needed ? { needed: true, vars: info.snapshot_vars, rows: info.snapshot_N } : null}
      pickFolder={(initial) => transport.pickFolder(initial)}
      onSave={onSave}
      onSaved={(s) => { setSaved(s); setInfo(null); }}
      onClose={() => setInfo(null)}
      testid="kit-export-dialog"
      busyFor={(fmt) => (graph ? (zh ? "Stata 正在导出…" : "Stata is exporting…") : chart && fmt === "pdf" ? (zh ? "Stata 正在画图…" : "Stata is drawing…") : null)}
      noteFor={(fmt) => graph ? <p className="hint xd-sub">{fmt === "png" ? (zh ? "Stata graph export，2000 像素宽。" : "Stata graph export, 2000 px wide.") : zh ? "Stata graph export（矢量）。" : "Stata graph export (vector)."}</p>
        : chart ? chartNote(fmt) : fmt === "docx" ? <p className="hint xd-sub">{zh ? "可编辑的 Word 三线表：Times New Roman + 宋体 10.5 磅，表题在上、注释在下。" : "Editable three-line Word table: Times New Roman + SimSun 10.5 pt, title above, notes below."}</p>
        : fmt === "xlsx" ? <p className="hint xd-sub">{zh ? "数字保存为数值（数字格式显示括号和星号），另有一张 data 工作表存原始数。" : "Numbers stay numbers (the number format shows brackets and stars); a data sheet holds the raw numbers."}</p>
        : fmt === "csv" ? <p className="hint xd-sub">{zh ? "长格式原始数（全精度），UTF-8 编码。" : "Raw numbers in long format (full precision), UTF-8."}</p>
        : fmt === "do" ? <p className="hint xd-sub">{zh ? "重新运行产生这些数字的命令，并用 assert 逐个核对表里的数字。" : "Re-runs the commands that produced the numbers and checks each number in the table with assert."}</p> : null}
      download={host?.download && transport.download ? {
        label: transport.kind === "http" ? "browser" : "host",
        can: (fmt, snap) => (graph ? fmt !== "pdf" || !spec.warnings.some((w) => w.code === "mock") : fmt !== "pdf") && (fmt !== "do" || (!snap && !info.snapshot_needed)),
        run: async (fmt, file) => {
          const f = (graph ? GRAPH_FORMATS : chart ? CHART_FORMATS : FORMATS).find((x) => x.value === fmt)!;
          const fig = await figureFor(fmt);
          if (fig != null) return transport.download!(file, f.mime, fmt === "png" ? { base64: fig } : { text: fig });
          const r = await transport.export(sessionRef.current, { spec_id: spec.id, format: fmt, view: v, lang, content: true });
          return transport.download!(file, f.mime, f.binary ? { base64: r.content_b64 } : { text: r.text ?? "" });
        },
      } : undefined} />
  );
  const savedRow = saved && <ExportSavedRow saved={saved} testid="kit-saved" reveal={(p) => transport.reveal(p)} />;
  return { start, dialog, savedRow, busy };
}

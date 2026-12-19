// EngineTransport: the one interface the panel talks to. Same request/result JSON for every mode.
//  - McpAppsTransport: MCP Apps embedded mode, via app.callServerTool().
//  - HttpTransport: companion-browser mode against the same MCP server process's loopback HTTP
//    endpoint (same worker), authenticated by an HttpOnly cookie + CSRF header.
// main.tsx picks one from the page itself: the companion server injects <meta name="stata-apps-transport">.
import type { App } from "@modelcontextprotocol/ext-apps";
import { applyHostContextTheme } from "./design/theme";
import { setLocale } from "./i18n";
import type { Baseline, EstimateRequest, ExportResult, FigureArgs, FigureResult, HistoryResponse, JobStatus, OpenConfig, SessionState, SubmitAck } from "./types";

export interface HostInfo {
  name: string;
  version: string;
  /** Can the host forward panel → server tool calls? */
  serverTools: boolean;
  /** Can the panel push a summary into the model's context? */
  modelContext: boolean;
  /** Can the panel hand a file to the user directly (browser download / host downloadFile)? */
  download: boolean;
  /** MCP Apps display modes the host offers (e.g. ["inline", "fullscreen"]); empty in the browser. */
  displayModes?: string[];
  /** Display mode at connect time ("inline" | "fullscreen" | "pip"). */
  displayMode?: string;
}

export type DisplayMode = "inline" | "fullscreen" | "pip";

/** User preferences stored by the backend (es_prefs, a local file). */
export interface Prefs { ui_lang: "auto" | "en" | "zh"; figure_lang: "en" | "zh" }

export interface TransportHandlers {
  /** The panel's open config (from the stata_event_study tool result, or es_history as fallback). */
  onOpenConfig(cfg: OpenConfig): void;
  /** Host is closing the panel. */
  onTeardown?(): void;
  /** The host changed the display mode (MCP Apps: inline / fullscreen). */
  onDisplayMode?(mode: DisplayMode): void;
}

export class TransportError extends Error {
  constructor(
    message: string,
    readonly kind: "invalid" | "tool_error" | "transport" | "not_implemented",
    readonly payload?: unknown,
  ) {
    super(message);
  }
}

export interface EngineTransport {
  readonly kind: "mcp-apps" | "http";
  /** Mock engine only (browser mode): switch the preset dataset and reopen the lab on it. */
  mockOpen?(dataset: string): Promise<OpenConfig>;
  connect(h: TransportHandlers): Promise<HostInfo>;
  /** Submit one estimate; resolves with a job id at once (asynchronous job). */
  submit(req: EstimateRequest): Promise<SubmitAck>;
  /** Fixed-sample comparison of the pinned baseline and req.spec (asynchronous job). */
  submitFixed(req: EstimateRequest): Promise<SubmitAck>;
  /** Job state; the server waits up to waitMs for completion (long poll). */
  job(jobId: string, waitMs: number): Promise<JobStatus>;
  /** Pin a finished estimate as baseline, or unpin with null. */
  pinBaseline(jobId: string | null): Promise<{ baseline: Baseline | null } & SessionState>;
  history(): Promise<HistoryResponse>;
  /** Fallback t critical value from the backend (when df_r/vce information is not enough locally). */
  criticalValue(df: number, level: number): Promise<number>;
  /** Push a short summary of the current spec + key results to the model; false if unsupported. */
  syncModelContext(text: string): Promise<boolean>;
  /** Do-file of a finished result. write=false: code + suggested path only; write=true: write to path. */
  exportDo(jobId: string, opts?: ExportOpts): Promise<ExportResult>;
  /** Publication figure: SVG/PNG drawn by the panel are written to a confirmed path; PDF is drawn by Stata. */
  figure(args: FigureArgs): Promise<FigureResult>;
  /** Hand a file to the user (only when HostInfo.download): browser download or the host's downloadFile. */
  download?(name: string, mime: string, data: { text?: string; base64?: string }): Promise<boolean>;
  /** Export dialog: this computer's native "choose a folder" dialog (shown by the local server). */
  pickFolder(initial?: string | null): Promise<PickFolderResult>;
  /** Export dialog: show a file this export just saved in its folder. */
  reveal(path: string): Promise<boolean>;
  /** Read (no argument) or update the user's preferences; never runs Stata. */
  prefs(patch?: Partial<Prefs>): Promise<Prefs>;
  /** MCP Apps only: ask the host for another display mode; resolves with the mode actually set. */
  requestDisplayMode?(mode: DisplayMode): Promise<DisplayMode>;
}

export interface ExportOpts { path?: string; write?: boolean; overwrite?: boolean; snapshot?: boolean }
/** sa_pick_folder: available=false means no native dialog here (type the folder instead). */
export interface PickFolderResult { available: boolean; path?: string | null; cancelled?: boolean; busy?: boolean;
  reason?: string; timed_out?: boolean; rejected?: string }

function figureArgs(a: FigureArgs): Record<string, unknown> {
  return { job_id: a.jobId, format: a.format, path: a.path || undefined, write: !!a.write, overwrite: !!a.overwrite,
           content: a.content, level: a.level, range_min: a.range?.[0], range_max: a.range?.[1], size: a.size,
           baseline_job_id: a.baselineJobId ?? undefined };
}

function exportArgs(jobId: string, opts?: ExportOpts) {
  return { job_id: jobId, path: opts?.path || undefined, write: !!opts?.write, overwrite: !!opts?.overwrite,
           ...(opts?.snapshot === false ? { snapshot: false } : {}) };
}

/** Wire form of a request: roles + spec flattened into tool arguments. */
export function toArgs(req: EstimateRequest): Record<string, unknown> {
  const s = req.spec;
  return {
    ...req.roles,
    treat: req.roles.treat ?? undefined,
    controls: s.controls,
    absorb: s.absorb,
    cluster: s.cluster,
    lead_min: s.lead_min,
    lag_max: s.lag_max,
    base: s.base,
    endpoints: s.endpoints,
    allow_underidentified: s.allowUnderidentified,
    panel_id: req.panel_id,
    req_version: req.req_version,
    session_id: req.session_id,
    epoch: req.epoch,
    open_id: req.open_id ?? undefined,
  };
}

/** MCP tool result (or the HTTP endpoint's identical JSON) -> structuredContent, or a TransportError. */
function unwrap<T>(name: string, r: any): T {
  const sc = r?.structuredContent;
  if (r?.isError) {
    const msg = sc?.message ?? r.text ?? (r.content ?? []).map((c: any) => c.text ?? "").join(" ") ?? "tool error";
    throw new TransportError(msg, sc?.status === "invalid_arguments" ? "invalid" : "tool_error", sc);
  }
  if (!sc) throw new TransportError(`${name}: no structuredContent`, "transport");
  return sc as T;
}

// ------------------------------------------------------------------ MCP Apps ----
export class McpAppsTransport implements EngineTransport {
  readonly kind = "mcp-apps" as const;
  /** Number of server tool calls per tool name (diagnostics / e2e). */
  readonly calls: Record<string, number> = {};

  constructor(private readonly app: App) {}

  async connect(h: TransportHandlers): Promise<HostInfo> {
    this.app.ontoolresult = (params: any) => {
      const sc = params?.structuredContent;
      if (sc && sc.roles && sc.status === "ok") h.onOpenConfig(sc as OpenConfig);
    };
    // follow the host's light / dark theme (the CSS falls back to prefers-color-scheme without it), its
    // language (else the browser's) and its display mode (fullscreen = workbench layout)
    this.app.onhostcontextchanged = (ctx: any) => {
      applyHostContextTheme(ctx);
      if (ctx?.locale) setLocale(ctx.locale);
      if (ctx?.displayMode) h.onDisplayMode?.(ctx.displayMode);
    };
    this.app.onteardown = async () => {
      h.onTeardown?.();
      return {};
    };
    await this.app.connect();
    const v = this.app.getHostVersion();
    const caps: any = this.app.getHostCapabilities() ?? {};
    const ctx: any = this.app.getHostContext?.() ?? null;
    applyHostContextTheme(ctx);
    if (ctx?.locale) setLocale(ctx.locale);
    return {
      name: v?.name ?? "?",
      version: v?.version ?? "",
      serverTools: !!caps.serverTools,
      modelContext: !!caps.updateModelContext,
      download: !!caps.downloadFile,
      displayModes: Array.isArray(ctx?.availableDisplayModes) ? ctx.availableDisplayModes : [],
      displayMode: ctx?.displayMode ?? "inline",
    };
  }

  async requestDisplayMode(mode: DisplayMode): Promise<DisplayMode> {
    try {
      const r = await this.app.requestDisplayMode({ mode });
      return (r?.mode ?? mode) as DisplayMode;
    } catch {
      return "inline";
    }
  }

  private async call<T>(name: string, args: Record<string, unknown>): Promise<T> {
    this.calls[name] = (this.calls[name] ?? 0) + 1;
    let r: any;
    try {
      r = await this.app.callServerTool({ name, arguments: stripUndefined(args) });
    } catch (e: any) {
      throw new TransportError(String(e?.message ?? e), "transport");
    }
    return unwrap<T>(name, r);
  }

  submit(req: EstimateRequest) {
    return this.call<SubmitAck>("es_submit", toArgs(req));
  }
  submitFixed(req: EstimateRequest) {
    return this.call<SubmitAck>("es_submit_fixed", toArgs(req));
  }
  job(jobId: string, waitMs: number) {
    return this.call<JobStatus>("es_job", { job_id: jobId, wait_ms: waitMs });
  }
  pinBaseline(jobId: string | null) {
    return this.call<{ baseline: Baseline | null } & SessionState>("es_pin_baseline", jobId ? { job_id: jobId } : {});
  }
  history() {
    return this.call<HistoryResponse>("es_history", {});
  }
  async criticalValue(df: number, level: number) {
    const r = await this.call<{ t_crit: number }>("es_critical_value", { df, level });
    return r.t_crit;
  }
  exportDo(jobId: string, opts?: ExportOpts) {
    return this.call<ExportResult>("es_export_do", exportArgs(jobId, opts));
  }
  figure(args: FigureArgs) {
    return this.call<FigureResult>("es_figure", figureArgs(args));
  }
  async prefs(patch?: Partial<Prefs>) {
    return (await this.call<{ prefs: Prefs }>("es_prefs", { ...patch })).prefs;
  }
  pickFolder(initial?: string | null) {
    return this.call<PickFolderResult>("sa_pick_folder", initial ? { initial } : {});
  }
  async reveal(path: string) {
    try { await this.call("sa_reveal", { path }); return true; } catch { return false; }
  }
  async download(name: string, mime: string, data: { text?: string; base64?: string }) {
    try {
      const r = await this.app.downloadFile({
        contents: [{ type: "resource", resource: { uri: `file:///${name}`, mimeType: mime,
          ...(data.text != null ? { text: data.text } : { blob: data.base64 ?? "" }) } }],
      } as any);
      return !r?.isError;
    } catch {
      return false;
    }
  }
  async syncModelContext(text: string) {
    const caps: any = this.app.getHostCapabilities() ?? {};
    if (!caps.updateModelContext) return false;
    // also kept server-side, so the model can read it back with stata_event_study_status
    void this.call("es_panel_context", { text, source: "mcp-apps" }).catch(() => {});
    try {
      await this.app.updateModelContext({ content: [{ type: "text", text }] });
      return true;
    } catch {
      return false;
    }
  }
}

function stripUndefined(o: Record<string, unknown>) {
  return Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined));
}

// ---------------------------------------------------------------------- HTTP ----
/**
 * Companion browser. Same JSON as the MCP tools, one POST endpoint per panel tool:
 *   submit, submit_fixed, job, baseline, history, critical_value, context, export (+ mock_open with the Mock engine).
 * Auth: HttpOnly session cookie (set when the one-time link was exchanged) + CSRF header from the page's
 * <meta name="stata-apps-csrf">. No CORS: only this origin can call it. The model learns the panel state
 * through stata_event_study_status (the page stores its summary with `context`).
 */
export class HttpTransport implements EngineTransport {
  readonly kind = "http" as const;
  readonly calls: Record<string, number> = {};
  private timer: ReturnType<typeof setInterval> | null = null;
  private openId: string | undefined;

  constructor(
    readonly baseUrl: string,
    private readonly csrf: string,
    private readonly fetchImpl: typeof fetch = (...a) => fetch(...a),
    private readonly pollOpenMs = 3000,
  ) {}

  async connect(h: TransportHandlers): Promise<HostInfo> {
    const first = await this.history();
    if (first.open_config) {
      this.openId = first.open_config.open_id;
      h.onOpenConfig(first.open_config);
    }
    // a new stata_event_study call (e.g. on new data) replaces the open config: follow it
    if (this.pollOpenMs > 0) {
      this.timer = setInterval(async () => {
        try {
          const r = await this.post<HistoryResponse>("history", {}, false);
          if (r.open_config && r.open_config.open_id !== this.openId) {
            this.openId = r.open_config.open_id;
            h.onOpenConfig(r.open_config);
          }
        } catch { /* reported by the next real request */ }
      }, this.pollOpenMs);
    }
    return { name: "browser", version: "", serverTools: true, modelContext: true, download: true };
  }

  close() {
    if (this.timer) clearInterval(this.timer);
    this.timer = null;
  }

  private async post<T>(op: string, args: Record<string, unknown>, count = true): Promise<T> {
    if (count) this.calls[op] = (this.calls[op] ?? 0) + 1;
    let r: Response;
    try {
      r = await this.fetchImpl(`${this.baseUrl}/api/es/${op}`, {
        method: "POST",
        credentials: "same-origin",
        headers: { "content-type": "application/json", "x-stata-apps-csrf": this.csrf },
        body: JSON.stringify(stripUndefined(args)),
      });
    } catch (e: any) {
      throw new TransportError(`无法连接本地 stata-apps 服务器（MCP 服务器可能已关闭）：${e?.message ?? e}`, "transport");
    }
    if (r.status === 403) {
      throw new TransportError("浏览器会话已失效（链接过期，或 MCP 服务器已重启）。请让 AI 再调用一次 stata_event_study 获取新链接。", "transport");
    }
    let body: any;
    try {
      body = await r.json();
    } catch {
      throw new TransportError(`${op}: HTTP ${r.status}`, "transport");
    }
    if (r.status >= 400 && !body?.isError) throw new TransportError(`${op}: HTTP ${r.status} ${body?.reason ?? ""}`, "transport");
    return unwrap<T>(op, body);
  }

  submit(req: EstimateRequest) {
    return this.post<SubmitAck>("submit", toArgs(req));
  }
  submitFixed(req: EstimateRequest) {
    return this.post<SubmitAck>("submit_fixed", toArgs(req));
  }
  job(jobId: string, waitMs: number) {
    return this.post<JobStatus>("job", { job_id: jobId, wait_ms: waitMs });
  }
  pinBaseline(jobId: string | null) {
    return this.post<{ baseline: Baseline | null } & SessionState>("baseline", jobId ? { job_id: jobId } : {});
  }
  history() {
    return this.post<HistoryResponse>("history", {});
  }
  async criticalValue(df: number, level: number) {
    const r = await this.post<{ t_crit: number }>("critical_value", { df, level });
    return r.t_crit;
  }
  async syncModelContext(text: string) {
    try {
      await this.post("context", { text, source: "browser" });
      return true;
    } catch {
      return false;
    }
  }
  exportDo(jobId: string, opts?: ExportOpts) {
    return this.post<ExportResult>("export", exportArgs(jobId, opts));
  }
  figure(args: FigureArgs) {
    return this.post<FigureResult>("figure", figureArgs(args));
  }
  async prefs(patch?: Partial<Prefs>) {
    return (await this.post<{ prefs: Prefs }>("prefs", { ...patch })).prefs;
  }
  pickFolder(initial?: string | null) {
    return this.post<PickFolderResult>("pick_folder", initial ? { initial } : {});
  }
  async reveal(path: string) {
    try { await this.post("reveal", { path }); return true; } catch { return false; }
  }
  async download(name: string, mime: string, data: { text?: string; base64?: string }) {
    const blob = data.text != null ? new Blob([data.text], { type: mime })
      : new Blob([Uint8Array.from(atob(data.base64 ?? ""), (c) => c.charCodeAt(0))], { type: mime });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
    return true;
  }
  async mockOpen(dataset: string) {
    const cfg = await this.post<OpenConfig>("mock_open", { dataset });
    this.openId = cfg.open_id;
    return cfg;
  }
}

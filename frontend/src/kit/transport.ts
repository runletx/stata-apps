// Kit panel <-> server. Same request / result JSON in both modes:
//  - McpKitTransport: MCP Apps iframe, app.callServerTool("kit_*").
//  - HttpKitTransport: companion browser page at /kit, POST /api/kit/<op> (cookie + CSRF header).
// Every call carries the panel's session_id (a client may start two server processes; a process
// without the Stata session answers status "no_session" and the panel says so).
import type { App } from "@modelcontextprotocol/ext-apps";
import { applyHostContextTheme } from "../design/theme";
import { setLocale } from "../i18n";
import type { DisplayMode, HostInfo, PickFolderResult, Prefs } from "../transport";
import { TransportError } from "../transport";
import type { KitSpec, TableView } from "./types";

export interface KitState { session_id: string | null; epoch: number | null; worker_alive: boolean; engine: string }
export interface KitOpen { spec: KitSpec; view?: Partial<TableView>; mock?: any; browser?: { url: string } }
export interface KitExportResult {
  status: string; format: string; written: boolean; path: string | null; snapshot_path: string | null; snapshot_needed: boolean;
  snapshot_vars?: number; snapshot_N?: number | null; default_dir: string | null; suggested_name: string; text?: string;
  content_b64?: string; bytes?: number; data_source?: { kind: string; path?: string; why?: string }; notes: string[];
}
export interface KitExportArgs { spec_id: string; format: string; view: Partial<TableView>; lang: "en" | "zh"; path?: string;
  write?: boolean; overwrite?: boolean; snapshot?: boolean; content?: boolean; siunitx?: boolean; figure?: string; size?: "single" | "double" }
export interface VarInfo { name: string; label: string; is_string: boolean; value_label: string | null;
  /** continuous | category (group codes) | id (panel id) | time (time variable) | other (codes on few rows);
   *  absent on older servers */
  role?: "continuous" | "category" | "id" | "time" | "other";
  /** distinct values of a code (category / other), from the first 5,000 observations */
  levels?: number | null }

export interface KitTransport {
  readonly kind: "mcp-apps" | "http";
  follow?(id: string): void;
  /** onState: the session / data epoch seen by a light periodic check, so the panel can say "data changed since". */
  connect(onOpen: (o: KitOpen) => void, onDisplayMode?: (m: string) => void, onState?: (s: KitState) => void): Promise<HostInfo>;
  data(specId: string, sessionId: string | null, patch: Record<string, unknown>): Promise<{ spec: KitSpec } & KitState>;
  spec(specId?: string | null, sessionId?: string | null): Promise<{ spec: KitSpec | null } & KitState>;
  vars(sessionId: string | null): Promise<{ vars: VarInfo[] } & KitState>;
  estimates(sessionId: string | null): Promise<{ names: string[]; current_cmd: string | null } & KitState>;
  export(sessionId: string | null, a: KitExportArgs): Promise<KitExportResult & KitState>;
  pickFolder(initial?: string | null): Promise<PickFolderResult>;
  reveal(path: string): Promise<boolean>;
  prefs(patch?: Partial<Prefs>): Promise<Prefs>;
  download?(name: string, mime: string, data: { text?: string; base64?: string }): Promise<boolean>;
  /** Graph Viewer: graph `name` exported by Stata (SVG text or a 2000 px PNG, base64) and the graphs in memory. */
  gvRender(sessionId: string | null, name: string, format: "svg" | "png"): Promise<{ data_b64: string; format: string; bytes: number } & KitState>;
  gvList(sessionId: string | null): Promise<{ graphs: string[]; current: string | null } & KitState>;
  requestDisplayMode?(mode: DisplayMode): Promise<DisplayMode>;
}

function unwrap<T>(name: string, r: any): T {
  const sc = r?.structuredContent;
  if (r?.isError) {
    const msg = sc?.message ?? r.text ?? (r.content ?? []).map((c: any) => c.text ?? "").join(" ") ?? "tool error";
    throw new TransportError(msg, sc?.status === "invalid_arguments" ? "invalid" : "tool_error", sc);
  }
  if (!sc) throw new TransportError(`${name}: no structuredContent`, "transport");
  return sc as T;
}
const strip = (o: Record<string, unknown>) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined && v !== null));

export class McpKitTransport implements KitTransport {
  readonly kind = "mcp-apps" as const;
  readonly calls: Record<string, number> = {};
  constructor(private readonly app: App) {}

  private poll: ReturnType<typeof setInterval> | null = null;
  async connect(onOpen: (o: KitOpen) => void, onDisplayMode?: (m: string) => void, onState?: (s: KitState) => void): Promise<HostInfo> {
    if (onState && !this.poll) {
      this.poll = setInterval(async () => {
        if (typeof document !== "undefined" && document.hidden) return;
        try { onState(await this.call<KitState>("kit_spec", {})); } catch { /* the next real request reports it */ }
      }, 10_000);
    }
    this.app.ontoolresult = (params: any) => {
      const sc = params?.structuredContent;
      if (sc?.status === "ok" && sc.spec) onOpen(sc as KitOpen);
    };
    this.app.onhostcontextchanged = (ctx: any) => {
      applyHostContextTheme(ctx);
      if (ctx?.locale) setLocale(ctx.locale);
      if (ctx?.displayMode) onDisplayMode?.(ctx.displayMode);
    };
    await this.app.connect();
    const v = this.app.getHostVersion();
    const caps: any = this.app.getHostCapabilities() ?? {};
    const ctx: any = this.app.getHostContext?.() ?? null;
    applyHostContextTheme(ctx);
    if (ctx?.locale) setLocale(ctx.locale);
    return { name: v?.name ?? "?", version: v?.version ?? "", serverTools: !!caps.serverTools, modelContext: !!caps.updateModelContext,
      download: !!caps.downloadFile, displayModes: ctx?.availableDisplayModes ?? [], displayMode: ctx?.displayMode ?? "inline" };
  }
  private async call<T>(name: string, args: Record<string, unknown>): Promise<T> {
    this.calls[name] = (this.calls[name] ?? 0) + 1;
    let r: any;
    try {
      r = await this.app.callServerTool({ name, arguments: strip(args) });
    } catch (e: any) {
      throw new TransportError(String(e?.message ?? e), "transport");
    }
    return unwrap<T>(name, r);
  }
  data(specId: string, sessionId: string | null, patch: Record<string, unknown>) {
    return this.call<{ spec: KitSpec } & KitState>("kit_data", { spec_id: specId, session_id: sessionId, patch });
  }
  spec(specId?: string | null, sessionId?: string | null) {
    return this.call<{ spec: KitSpec | null } & KitState>("kit_spec", { spec_id: specId, session_id: sessionId });
  }
  vars(sessionId: string | null) { return this.call<{ vars: VarInfo[] } & KitState>("kit_vars", { session_id: sessionId }); }
  estimates(sessionId: string | null) {
    return this.call<{ names: string[]; current_cmd: string | null } & KitState>("kit_estimates", { session_id: sessionId });
  }
  export(sessionId: string | null, a: KitExportArgs) {
    return this.call<KitExportResult & KitState>("kit_export", { ...a, session_id: sessionId });
  }
  gvRender(sessionId: string | null, name: string, format: "svg" | "png") {
    return this.call<{ data_b64: string; format: string; bytes: number } & KitState>("gv_render", { name, format, session_id: sessionId });
  }
  gvList(sessionId: string | null) { return this.call<{ graphs: string[]; current: string | null } & KitState>("gv_list", { session_id: sessionId }); }
  async requestDisplayMode(mode: DisplayMode): Promise<DisplayMode> {
    try {
      const r = await this.app.requestDisplayMode({ mode });
      return (r?.mode ?? mode) as DisplayMode;
    } catch {
      return "inline";
    }
  }
  pickFolder(initial?: string | null) { return this.call<PickFolderResult>("sa_pick_folder", initial ? { initial } : {}); }
  async reveal(path: string) { try { await this.call("sa_reveal", { path }); return true; } catch { return false; } }
  async prefs(patch?: Partial<Prefs>) { return (await this.call<{ prefs: Prefs }>("es_prefs", { ...patch })).prefs; }
  async download(name: string, mime: string, data: { text?: string; base64?: string }) {
    try {
      const r = await this.app.downloadFile({ contents: [{ type: "resource", resource: { uri: `file:///${name}`, mimeType: mime,
        ...(data.text != null ? { text: data.text } : { blob: data.base64 ?? "" }) } }] } as any);
      return !r?.isError;
    } catch {
      return false;
    }
  }
}

export class HttpKitTransport implements KitTransport {
  readonly kind = "http" as const;
  readonly calls: Record<string, number> = {};
  private timer: ReturnType<typeof setInterval> | null = null;
  private current: string | null = null;
  constructor(private readonly csrf: string, private readonly pollMs = 3000) {}

  close() {
    if (this.timer) clearInterval(this.timer);
    this.timer = null;
  }

  async connect(onOpen: (o: KitOpen) => void, _onDisplayMode?: (m: string) => void, onState?: (s: KitState) => void): Promise<HostInfo> {
    const id = new URLSearchParams(location.search).get("spec_id");
    const first = await this.spec(id, null);
    if (id && !first.spec) throw new Error("Result expired / 结果已失效，请重新生成");
    if (first.spec) { this.current = first.spec.id; onOpen({ spec: first.spec }); }
    if (this.pollMs > 0) {
      this.timer = setInterval(async () => {
        try {
          const requested = this.current;
          const r = await this.post<{ spec: KitSpec | null; current: string | null } & KitState>("spec", { spec_id: this.current }, false);
          onState?.(r);
          if (!r.spec && requested && this.current === requested) { this.close(); location.reload(); }
        } catch { /* the next real request reports it */ }
      }, this.pollMs);
    }
    return { name: "browser", version: "", serverTools: true, modelContext: false, download: true };
  }
  private async post<T>(op: string, args: Record<string, unknown>, count = true): Promise<T> {
    if (count) this.calls[op] = (this.calls[op] ?? 0) + 1;
    let r: Response;
    try {
      r = await fetch(`/api/kit/${op}`, { method: "POST", credentials: "same-origin",
        headers: { "content-type": "application/json", "x-stata-apps-csrf": this.csrf }, body: JSON.stringify(strip(args)) });
    } catch (e: any) {
      throw new TransportError(`cannot reach the local stata-apps server: ${e?.message ?? e}`, "transport");
    }
    if (r.status === 403) throw new TransportError("browser session expired (link expired or the server restarted)", "transport");
    let body: any;
    try { body = await r.json(); } catch { throw new TransportError(`${op}: HTTP ${r.status}`, "transport"); }
    if (r.status >= 400 && !body?.isError) throw new TransportError(`${op}: HTTP ${r.status}`, "transport");
    return unwrap<T>(op, body);
  }
  follow(id: string) {
    this.current = id;
    history.replaceState(null, "", "?spec_id=" + encodeURIComponent(id));
  }
  data(specId: string, sessionId: string | null, patch: Record<string, unknown>) {
    return this.post<{ spec: KitSpec } & KitState>("data", { spec_id: specId, session_id: sessionId, patch });
  }
  spec(specId?: string | null, sessionId?: string | null) {
    return this.post<{ spec: KitSpec | null } & KitState>("spec", { spec_id: specId, session_id: sessionId });
  }
  vars(sessionId: string | null) { return this.post<{ vars: VarInfo[] } & KitState>("vars", { session_id: sessionId }); }
  estimates(sessionId: string | null) {
    return this.post<{ names: string[]; current_cmd: string | null } & KitState>("estimates", { session_id: sessionId });
  }
  export(sessionId: string | null, a: KitExportArgs) { return this.post<KitExportResult & KitState>("export", { ...a, session_id: sessionId }); }
  gvRender(sessionId: string | null, name: string, format: "svg" | "png") {
    return this.post<{ data_b64: string; format: string; bytes: number } & KitState>("gv_render", { name, format, session_id: sessionId });
  }
  gvList(sessionId: string | null) { return this.post<{ graphs: string[]; current: string | null } & KitState>("gv_list", { session_id: sessionId }); }
  pickFolder(initial?: string | null) { return this.post<PickFolderResult>("pick_folder", initial ? { initial } : {}); }
  async reveal(path: string) { try { await this.post("reveal", { path }); return true; } catch { return false; } }
  async prefs(patch?: Partial<Prefs>) { return (await this.post<{ prefs: Prefs }>("prefs", { ...patch })).prefs; }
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
}

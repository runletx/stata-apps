// Minimal MCP client over stdio (newline-delimited JSON-RPC), playing the part of Claude Code / Codex:
// it starts `python -m stata_apps serve`, calls tools, and never advertises MCP Apps support.
import { spawn, type ChildProcess } from "node:child_process";
import { createWriteStream, existsSync } from "node:fs";
import { join } from "node:path";

export function repoPython(repo: string): string {
  if (process.env.STATA_APPS_PYTHON) return process.env.STATA_APPS_PYTHON;
  const win = join(repo, ".venv", "Scripts", "python.exe");
  return existsSync(win) ? win : join(repo, ".venv", "bin", "python");
}

export class StdioMcp {
  private p: ChildProcess;
  private buf = "";
  private id = 0;
  private waiting = new Map<number, (m: any) => void>();
  /** Every byte the server wrote to stdout (must be pure JSON-RPC). */
  stdout = "";

  constructor(repo: string, logFile: string, env: Record<string, string> = {}) {
    this.p = spawn(repoPython(repo), ["-m", "stata_apps", "serve"], {
      cwd: repo, stdio: ["pipe", "pipe", "pipe"], windowsHide: true,
      // user preferences (C3.1) in a test file, never the real %APPDATA%\stata-apps\prefs.json
      env: { ...process.env, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8",
             STATA_APPS_PREFS_FILE: join(repo, "frontend", "e2e", "_out", "prefs-stdio.json"), ...env },
    });
    const log = createWriteStream(logFile);
    this.p.stderr!.pipe(log);
    this.p.stdout!.setEncoding("utf8");
    this.p.stdout!.on("data", (d: string) => {
      this.stdout += d;
      this.buf += d;
      let i: number;
      while ((i = this.buf.indexOf("\n")) >= 0) {
        const line = this.buf.slice(0, i);
        this.buf = this.buf.slice(i + 1);
        if (!line.trim()) continue;
        const m = JSON.parse(line);
        if (m.id != null && this.waiting.has(m.id)) {
          this.waiting.get(m.id)!(m);
          this.waiting.delete(m.id);
        }
      }
    });
  }

  private send(obj: unknown) {
    this.p.stdin!.write(JSON.stringify(obj) + "\n");
  }

  private request(method: string, params: unknown): Promise<any> {
    const id = ++this.id;
    return new Promise((resolve) => {
      this.waiting.set(id, resolve);
      this.send({ jsonrpc: "2.0", id, method, params });
    });
  }

  async init() {
    await this.request("initialize", { protocolVersion: "2025-06-18", capabilities: {},
                                       clientInfo: { name: "e2e-cli-client", version: "0" } });
    this.send({ jsonrpc: "2.0", method: "notifications/initialized" });
  }

  async tool(name: string, args: Record<string, unknown>): Promise<{ isError: boolean; sc: any; text: string }> {
    const r = await this.request("tools/call", { name, arguments: args });
    if (r.error) throw new Error(JSON.stringify(r.error));
    return { isError: !!r.result.isError, sc: r.result.structuredContent,
             text: (r.result.content ?? []).map((c: any) => c.text ?? "").join("") };
  }

  /** The whole CallToolResult (content + structuredContent), as an MCP Apps host forwards it to the panel. */
  async toolRaw(name: string, args: Record<string, unknown>): Promise<any> {
    const r = await this.request("tools/call", { name, arguments: args });
    if (r.error) throw new Error(JSON.stringify(r.error));
    return r.result;
  }

  close() {
    try { this.p.stdin!.end(); } catch { /* ignore */ }
    const p = this.p;
    setTimeout(() => {
      if (p.exitCode == null) {
        if (process.platform === "win32") spawn("taskkill", ["/F", "/T", "/PID", String(p.pid)], { stdio: "ignore" });
        else p.kill();
      }
    }, 5000);
  }
}

// Minimal MCP client over streamable HTTP, used by the e2e test to call es_estimate directly
// (bypassing the panel) and compare the numbers.
export class DirectClient {
  private sid: string | null = null;
  private id = 0;
  constructor(private readonly url: string) {}

  private async post(body: unknown): Promise<any> {
    const headers: Record<string, string> = { "content-type": "application/json", accept: "application/json, text/event-stream" };
    if (this.sid) headers["mcp-session-id"] = this.sid;
    const r = await fetch(this.url, { method: "POST", headers, body: JSON.stringify(body) });
    const sid = r.headers.get("mcp-session-id");
    if (sid) this.sid = sid;
    const text = await r.text();
    if (!text) return null;
    if ((r.headers.get("content-type") ?? "").includes("text/event-stream")) {
      const datas = text.split(/\r?\n/).filter((l) => l.startsWith("data:")).map((l) => JSON.parse(l.slice(5)));
      return datas.find((d) => "result" in d || "error" in d) ?? null;
    }
    return JSON.parse(text);
  }

  async init() {
    await this.post({ jsonrpc: "2.0", id: ++this.id, method: "initialize",
      params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "e2e-direct", version: "0" } } });
    await this.post({ jsonrpc: "2.0", method: "notifications/initialized" });
  }

  async tool(name: string, args: Record<string, unknown>): Promise<{ isError: boolean; sc: any }> {
    const r = await this.post({ jsonrpc: "2.0", id: ++this.id, method: "tools/call", params: { name, arguments: args } });
    if (r?.error) throw new Error(JSON.stringify(r.error));
    return { isError: !!r.result.isError, sc: r.result.structuredContent };
  }
}

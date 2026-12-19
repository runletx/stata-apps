import { describe, expect, it } from "vitest";
import { HttpTransport, TransportError, toArgs } from "./transport";

type Call = { url: string; init: RequestInit };

function fakeFetch(handler: (op: string, body: any) => { status?: number; json: any }) {
  const calls: Call[] = [];
  const f = (async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    const op = url.split("/").pop()!;
    const r = handler(op, JSON.parse(String(init.body)));
    return new Response(JSON.stringify(r.json), { status: r.status ?? 200, headers: { "content-type": "application/json" } });
  }) as unknown as typeof fetch;
  return { f, calls };
}

const ok = (sc: any) => ({ json: { isError: false, structuredContent: sc, text: "" } });

describe("HttpTransport (companion browser)", () => {
  it("POSTs JSON with the CSRF header to /api/es/<op> and unwraps structuredContent", async () => {
    const { f, calls } = fakeFetch((op) => ok({ op, job_id: "j1", state: "queued", session_id: "s", epoch: 0, worker_alive: true }));
    const t = new HttpTransport("", "csrf-123", f, 0);
    const ack = await t.submit({ roles: { outcome: "y", id: "id", time: "t", first_treat: "g", treat: null },
      spec: { controls: ["x"], absorb: ["id", "t"], cluster: ["id"], lead_min: -5, lag_max: 5, base: -1, endpoints: "bin",
              sampleMode: "dynamic", allowUnderidentified: false },
      panel_id: "p-1", req_version: 1, session_id: "s", epoch: 0, open_id: "o-1" });
    expect(ack.job_id).toBe("j1");
    expect(calls[0].url).toBe("/api/es/submit");
    expect(calls[0].init.method).toBe("POST");
    expect((calls[0].init.headers as any)["x-stata-apps-csrf"]).toBe("csrf-123");
    expect((calls[0].init.headers as any)["content-type"]).toBe("application/json");
    const body = JSON.parse(String(calls[0].init.body));
    expect(body).toMatchObject({ outcome: "y", controls: ["x"], open_id: "o-1", panel_id: "p-1" });
    expect("treat" in body).toBe(false); // undefined stripped, like the MCP transport
    expect(t.calls.submit).toBe(1);
  });

  it("tool errors keep their kind; 403 says the link expired", async () => {
    const { f } = fakeFetch((op) =>
      op === "submit"
        ? { status: 200, json: { isError: true, structuredContent: { status: "invalid_arguments", message: "bad name" } } }
        : { status: 403, json: { error: "forbidden" } });
    const t = new HttpTransport("", "c", f, 0);
    await expect(t.submit({ roles: {} as any, spec: {} as any, panel_id: "p-1", req_version: 1, session_id: "s", epoch: 0 }))
      .rejects.toMatchObject({ kind: "invalid", message: "bad name" });
    const e = await t.history().catch((x) => x);
    expect(e).toBeInstanceOf(TransportError);
    expect(String(e.message)).toContain("stata_event_study");
  });

  it("connect() delivers the open config from history; syncModelContext stores the summary", async () => {
    const seen: any[] = [];
    const { f, calls } = fakeFetch((op, body) => {
      if (op === "history") return ok({ open_config: { open_id: "o-1", roles: {} }, history: [], baseline: null });
      if (op === "context") seen.push(body);
      return ok({ status: "ok" });
    });
    const t = new HttpTransport("", "c", f, 0);
    const cfgs: any[] = [];
    const host = await t.connect({ onOpenConfig: (c) => cfgs.push(c) });
    expect(host).toMatchObject({ name: "browser", serverTools: true, modelContext: true });
    expect(cfgs[0].open_id).toBe("o-1");
    expect(await t.syncModelContext("summary")).toBe(true);
    expect(seen[0]).toEqual({ text: "summary", source: "browser" });
    expect(calls.map((c) => c.url)).toEqual(["/api/es/history", "/api/es/context"]);
  });

  it("toArgs carries open_id", () => {
    const a = toArgs({ roles: { outcome: "y", id: "i", time: "t", first_treat: "g", treat: null },
      spec: { controls: [], absorb: [], cluster: ["i"], lead_min: -5, lag_max: 5, base: -1, endpoints: "bin",
              sampleMode: "dynamic", allowUnderidentified: false },
      panel_id: "p", req_version: 2, session_id: "s", epoch: 1, open_id: "o-9" });
    expect(a.open_id).toBe("o-9");
  });
});

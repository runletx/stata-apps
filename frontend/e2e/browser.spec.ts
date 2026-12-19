// End-to-end: companion browser mode with REAL Stata.
// A CLI-style MCP client (stdio, no MCP Apps support) runs stata_run, then stata_event_study returns a local
// link; Playwright opens it like a user would. Same worker: the variable created by stata_run is usable.
import { expect, test } from "@playwright/test";
import { mkdirSync, readFileSync, rmSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { close, lab, settled } from "./labkit";
import { StdioMcp } from "./stdio";

const REPO = process.env.E2E_REPO ?? resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const DATA = join(REPO, "tests", "data").replace(/\\/g, "/");
const OUT = join(REPO, "frontend", "e2e", "_out");
// screenshots refresh the docs only on request (E2E_DOC_IMAGES=1), so regression runs leave the tree clean
const IMG = process.env.E2E_DOC_IMAGES === "1" ? join(REPO, "docs", "img") : join(REPO, "frontend", "e2e", "_out", "img");
mkdirSync(OUT, { recursive: true });
mkdirSync(IMG, { recursive: true });
const ROLES = { outcome: "y", id: "id", time: "year", first_treat: "g" };

test("browser mode: same worker as stata_run, results == es_estimate, security, remount", async ({ page, browser }) => {
  // no native folder window in this run: the export dialog falls back to typing the folder
  const mcp = new StdioMcp(REPO, join(OUT, "browser-real-server.log"), { STATA_APPS_PICKER: "off" });
  try {
    await mcp.init();
    let r = await mcp.tool("stata_run", { code: `clear all\nimport delimited using "${DATA}/es_main.csv", clear asdouble` });
    expect(r.isError).toBe(false);
    // the AI creates a new variable; the browser page must be able to use it
    r = await mcp.tool("stata_run", { code: "generate double xz = x + 0.5 * z" });
    expect(r.isError).toBe(false);
    // no `mode`: this client does not advertise MCP Apps, so it gets a link (auto mode)
    const open = await mcp.tool("stata_event_study", { ...ROLES, controls: ["x", "z", "xz"], cluster_candidates: ["state"] });
    expect(open.isError).toBe(false);
    const url: string = open.sc.browser.url;
    expect(url).toMatch(/^http:\/\/127\.0\.0\.1:\d+\/lab\?t=/);
    expect(open.text).toContain(url);

    const apiCalls: Record<string, number> = {};
    page.on("request", (req) => {
      const m = req.url().match(/\/api\/es\/([a-z_]+)$/);
      if (m) apiCalls[m[1]] = (apiCalls[m[1]] ?? 0) + 1;
    });
    await page.goto(url);
    // the one-time token left the address bar
    await expect(page).toHaveURL(/\/lab$/);
    expect(page.url()).not.toContain("t=");
    const f = page.mainFrame();
    let s = await settled(f, []);
    expect(s.shown.N).toBe(3388);
    await expect(page.getByTestId("mock-banner")).toHaveCount(0);
    await expect(page.getByTestId("ctl-xz")).toBeVisible();

    // tick the AI-made variable: numbers == es_estimate on the same worker
    await page.getByTestId("ctl-xz").check();
    s = await settled(f, ["xz"], 2);
    const d = (await mcp.tool("es_estimate", { ...ROLES, controls: ["xz"] })).sc;
    expect(s.shown.N).toBe(d.N);
    await expect(page.getByTestId("fact-n")).toHaveText(String(d.N));
    for (const c of d.coefficients.filter((c: any) => !c.omitted)) {
      const p = s.points.find((q: any) => q.rel_time === c.rel_time);
      expect(close(p.coef, c.coef) && close(p.lo, c.ci_low) && close(p.hi, c.ci_high), `rel ${c.rel_time}`).toBe(true);
    }
    await expect(page.getByTestId("es-chart")).toBeVisible();
    await page.locator(".lab").screenshot({ path: join(IMG, "browser-real-xz.png") });

    // display-only changes send no estimation request
    const before = { ...apiCalls };
    await page.getByTestId("level-90").check();
    await page.getByTestId("palette-green").check();
    await page.waitForTimeout(1500);
    expect(apiCalls.submit ?? 0).toBe(before.submit ?? 0);
    expect(apiCalls.job ?? 0).toBe(before.job ?? 0);

    // paper figure. SVG / PNG drawn by the panel (double column, the display level 90%), PDF by Stata
    await page.getByTestId("fig-toggle").click();
    await page.getByTestId("fig-size-double").check();
    const dl = async (fmt: string) => {
      const ev = page.waitForEvent("download");
      await page.getByTestId(`fig-dl-${fmt}`).click();
      const file = join(OUT, `browser-fig.${fmt}`);
      await (await ev).saveAs(file);
      return readFileSync(file);
    };
    const png = await dl("png");
    expect(png.readUInt32BE(16)).toBe(2100); // 7 in x 300 dpi
    expect(png.readUInt32BE(20)).toBe(1080); // 3.6 in x 300 dpi
    const phys = png.indexOf("pHYs");
    expect(phys).toBeGreaterThan(0);
    expect(Math.round(png.readUInt32BE(phys + 4) * 0.0254)).toBe(300);
    const svg = (await dl("svg")).toString("utf8");
    expect(svg).toContain('width="7in" height="3.6in"');
    expect(svg).toContain("Coefficient and 90% CI");
    expect(svg).not.toMatch(/<title/);
    const drawn = [...svg.matchAll(/<g data-series="1">[\s\S]*?<\/g>/g)][0][0];
    const ks = [...drawn.matchAll(/data-k="(-?\d+)" data-base="(\d)"/g)].map((m) => ({ k: Number(m[1]), base: m[2] === "1" }));
    for (const c of d.coefficients) expect(ks.some((m) => m.k === c.rel_time), `rel ${c.rel_time}`).toBe(!c.omitted);
    expect(ks.filter((m) => m.base).map((m) => m.k)).toEqual([-1]);
    const pdfPath = join(OUT, "browser-fig.pdf");
    rmSync(pdfPath, { force: true });
    await page.getByTestId("fig-save-pdf").click();
    // shared export dialog: PDF preselected; "Browse…" finds no folder window here -> the folder is typed
    await expect(page.getByTestId("export-fmt-pdf")).toBeChecked();
    await expect(page.getByTestId("export-ext")).toHaveText(".pdf");
    await page.getByTestId("export-browse").click();
    await expect(page.getByTestId("export-manual-note")).toBeVisible();
    await page.getByTestId("export-dir").fill(OUT);
    await page.getByTestId("export-name").fill("browser-fig");
    await page.getByTestId("export-save").click();
    await expect(page.getByTestId("fig-done")).toBeVisible({ timeout: 60_000 });
    await expect(page.getByTestId("fig-done")).toContainText(pdfPath);
    expect(readFileSync(pdfPath).subarray(0, 5).toString()).toBe("%PDF-");
    expect(apiCalls.submit ?? 0).toBe(before.submit ?? 0); // exporting never re-estimates
    await page.getByTestId("fig-toggle").click();

    // the model reads back what the user settled on
    await expect.poll(async () => (await mcp.tool("stata_event_study_status", {})).text, { timeout: 15_000 })
      .toContain("[Stata Event Study Lab");
    const st = await mcp.tool("stata_event_study_status", {});
    expect(st.text).toContain("xz");
    expect(st.sc.panel_context.source).toBe("browser");

    // remount (reload): the panel continues from its last spec instead of the defaults
    await page.reload();
    s = await settled(f, ["xz"]);
    expect(s.restored).not.toBeNull();
    await expect(page.getByTestId("restored")).toBeVisible();
    await expect(page.getByTestId("ctl-xz")).toBeChecked();
    await expect(page.getByTestId("sample-change")).toContainText("和上一次的样本完全相同");

    // the used link is dead (single use); a fresh context without the cookie gets the "expired" page
    const ctx2 = await browser.newContext();
    const p2 = await ctx2.newPage();
    const resp = await p2.goto(url);
    expect(resp!.status()).toBe(403);
    await expect(p2.locator("h1")).toContainText("链接已失效");
    // the API refuses a cookie-less call even from the right origin
    const status = await p2.evaluate(async (u) => {
      const r = await fetch(new URL("/api/es/history", u).toString(), { method: "POST", headers: { "content-type": "application/json" }, body: "{}" });
      return r.status;
    }, url).catch(() => -1);
    expect([403, -1]).toContain(status);
    await ctx2.close();

    // the AI changes the data while the page is open: the next request is stale, one click recovers
    await mcp.tool("stata_run", { code: "replace xz = 2 * xz" });
    await page.getByTestId("ctl-x").check();
    await expect(page.getByTestId("banner-stale")).toBeVisible({ timeout: 30_000 });
    await page.getByTestId("banner-stale").getByRole("button").click();
    s = await settled(f, ["x", "xz"]);
    const d2 = (await mcp.tool("es_estimate", { ...ROLES, controls: ["x", "xz"] })).sc;
    expect(s.shown.N).toBe(d2.N);

    // MCP stdout stayed pure JSON-RPC during all of this
    const lines = mcp.stdout.split("\n");
    expect(lines[lines.length - 1]).toBe("");
    for (const line of lines.slice(0, -1)) expect(JSON.parse(line).jsonrpc).toBe("2.0");
  } finally {
    mcp.close();
  }
});

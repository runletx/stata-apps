// the panels inside MCP Apps hosts other than Claude Desktop (Codex, Antigravity), Mock engine, no Stata.
//   A hand-written MCP Apps host page (this file) loads the single-file panel into an iframe served with a host CSP,
//   answers ui/initialize with a chosen hostContext, forwards tools/call to `stata-apps serve` (stdio, Mock engine)
//   and sends ui/notifications/tool-result and host-context-changed, like a desktop client does.
//   - fonts without the host: a host that sends no styles at all, and one that sends its own font variables and
//     @font-face, both draw Latin / digits in the embedded Inter subset and Chinese in a system Chinese face
//     (CDP CSS.getPlatformFontsForNode = the fonts Chromium really used); a CSP without `font-src data:` falls back
//     to the system faces and nothing breaks; Event Study Lab the same;
//   - theme: the host switches light -> dark -> light (hostContext.theme), a host that only sends its background
//     colour, the OS preference without a host theme, the card's theme button; the browse table follows; the paper
//     three-line table stays a white sheet, on a grey desk under the short tag "论文三线表" (no "白纸黑字").
//   - CLIENT_SHOTS=before|after writes docs/img/client-<phase>-*.png; CLIENT_PANEL_DIR loads other panel builds
//     (the "before" pictures: the HEAD panels), and then only the pictures are taken, no assertions.
import { expect, test, type Browser, type Page } from "@playwright/test";
import { mkdirSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { StdioMcp } from "./stdio";

const REPO = process.env.E2E_REPO ?? resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const OUT = join(REPO, "frontend", "e2e", "_out");
const IMG = join(REPO, "docs", "img");
const PANEL_DIR = process.env.CLIENT_PANEL_DIR ?? join(REPO, "src", "stata_apps", "ui");
const PHASE = process.env.CLIENT_SHOTS ?? "";
const ONLY_SHOTS = !!process.env.CLIENT_PANEL_DIR;
mkdirSync(OUT, { recursive: true });

const ORIGIN = "http://e2e-host.test";
// the MCP Apps default sandbox CSP (no network) with / without data: fonts
const CSP = {
  ok: "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; connect-src 'none'",
  nofont: "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; connect-src 'none'",
};
const HOST_HTML = `<!doctype html><html><head><meta charset="utf-8"><style>
html, body { margin: 0; background: #fff; } body.dark { background: #1e1e1e; }
iframe { display: block; border: 0; width: 100%; height: 100vh; }</style></head><body><iframe id="app" title="app"></iframe><script>
window.__host = { ctx: null, initialized: false, calls: [] };
const f = document.getElementById("app");
window.addEventListener("message", async (ev) => {
  if (ev.source !== f.contentWindow) return;
  const m = ev.data;
  if (!m || m.jsonrpc !== "2.0" || !m.method) return;
  const reply = (result) => f.contentWindow.postMessage({ jsonrpc: "2.0", id: m.id, result }, "*");
  if (m.method === "ui/initialize") reply({ protocolVersion: m.params && m.params.protocolVersion || "2026-01-26",
    hostInfo: { name: "e2e-host", version: "0" }, hostCapabilities: { serverTools: {} }, hostContext: window.__host.ctx });
  else if (m.method === "ui/notifications/initialized") window.__host.initialized = true;
  else if (m.method === "tools/call") {
    window.__host.calls.push(m.params.name);
    try { reply(await window.hostCallTool(m.params.name, m.params.arguments || {})); }
    catch (e) { f.contentWindow.postMessage({ jsonrpc: "2.0", id: m.id, error: { code: -32000, message: String(e) } }, "*"); }
  } else if (m.id != null) reply({});
});
window.__send = (method, params) => f.contentWindow.postMessage({ jsonrpc: "2.0", method, params }, "*");
window.__load = (src, ctx) => { window.__host.ctx = ctx; f.src = src; };
</script></body></html>`;

let mcp: StdioMcp;
test.beforeAll(async () => {
  mcp = new StdioMcp(REPO, join(OUT, "client-server.log"), { STATA_APPS_ENGINE: "mock", STATA_APPS_MOCK_DELAY_MS: "30" });
  await mcp.init();
});
test.afterAll(() => mcp?.close());

type Opts = { ctx: Record<string, unknown> | null; csp?: keyof typeof CSP; dark?: boolean; width?: number; panel?: "chart" | "event_study" };
async function openHost(browser: Browser, o: Opts): Promise<Page> {
  const context = await browser.newContext({ locale: "zh-CN", viewport: { width: o.width ?? 760, height: 1000 }, deviceScaleFactor: 2,
    colorScheme: o.dark ? "dark" : "light" });
  const page = await context.newPage();
  await page.exposeFunction("hostCallTool", (name: string, args: Record<string, unknown>) => mcp.toolRaw(name, args));
  await page.route(`${ORIGIN}/**`, async (route) => {
    const u = new URL(route.request().url());
    if (u.pathname === "/") return route.fulfill({ contentType: "text/html; charset=utf-8", body: HOST_HTML });
    const m = u.pathname.match(/^\/panel\/(chart|event_study)$/);
    if (!m) return route.fulfill({ status: 404, body: "" });
    return route.fulfill({ contentType: "text/html; charset=utf-8", body: readFileSync(join(PANEL_DIR, `${m[1]}.html`), "utf-8"),
      headers: { "content-security-policy": CSP[(u.searchParams.get("csp") as keyof typeof CSP) ?? "ok"] } });
  });
  await page.goto(`${ORIGIN}/`);
  await page.evaluate(([src, ctx]) => (window as any).__load(src, ctx), [`${ORIGIN}/panel/${o.panel ?? "chart"}?csp=${o.csp ?? "ok"}`, o.ctx] as const);
  await expect.poll(() => page.evaluate(() => (window as any).__host.initialized), { timeout: 30_000 }).toBe(true);
  return page;
}
const app = (page: Page) => page.frameLocator("#app");
const frame = (page: Page) => page.frame({ url: /\/panel\// })!;
const sendResult = (page: Page, result: unknown) => page.evaluate((r) => (window as any).__send("ui/notifications/tool-result", r), result);
const hostChange = (page: Page, ctx: unknown) => page.evaluate((c) => (window as any).__send("ui/notifications/host-context-changed", c), ctx);
const dataTheme = (page: Page) => frame(page).evaluate(() => document.documentElement.getAttribute("data-theme"));
const bgOf = (page: Page, sel: string) => frame(page).evaluate((s) => getComputedStyle(document.querySelector(s)!).backgroundColor, sel);
const colorOf = (page: Page, sel: string) => frame(page).evaluate((s) => getComputedStyle(document.querySelector(s)!).color, sel);

/** The fonts Chromium really drew this element's text with (CDP CSS.getPlatformFontsForNode). */
async function usedFonts(page: Page, selector: string): Promise<string[]> {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("DOM.enable");
  await cdp.send("CSS.enable");
  const { root } = await cdp.send("DOM.getDocument", { depth: -1, pierce: true });
  const find = (n: any): any => {
    if (n.nodeName === "IFRAME" && n.contentDocument) return n.contentDocument;
    for (const c of n.children ?? []) { const r = find(c); if (r) return r; }
    return null;
  };
  const doc = find(root);
  const { nodeId } = await cdp.send("DOM.querySelector", { nodeId: doc.nodeId, selector });
  expect(nodeId, selector).toBeGreaterThan(0);
  const { fonts } = await cdp.send("CSS.getPlatformFontsForNode", { nodeId });
  await cdp.detach();
  if (process.env.CLIENT_DEBUG) console.log(selector, JSON.stringify(fonts));
  return fonts.map((f: any) => f.familyName as string);
}
const CJK_FACE = /YaHei|PingFang|Hiragino Sans GB|Noto Sans (CJK )?SC|Source Han Sans|WenQuanYi/;
const BAD_FACE = /SimSun|NSimSun|Song|Times|Yu Gothic|MS Gothic|Meiryo|Malgun|Comic/i;

async function regression(page: Page) {
  const r = await mcp.toolRaw("stata_table", { kind: "regression", estimates: ["baseline", "controls", "full"] });
  expect(r.isError ?? false, JSON.stringify(r.content)).toBe(false);
  await sendResult(page, r);
  await expect(app(page).getByTestId("tk-table")).toBeVisible({ timeout: 30_000 });
  await frame(page).evaluate(() => (document as any).fonts.ready);
  await page.waitForTimeout(200);
}
const shot = async (page: Page, name: string, sel = ".chat") => {
  if (!PHASE) return;
  mkdirSync(IMG, { recursive: true });
  await page.waitForTimeout(300);
  await app(page).locator(sel).first().screenshot({ path: join(IMG, `client-${PHASE}-${name}.png`) });
};

test("fonts: no host styles, host styles with other fonts, font CSP blocked (Table Kit, Mock)", async ({ browser }) => {
  test.skip(ONLY_SHOTS, "pictures of another build only");
  for (const [name, ctx] of [
    ["no host styles", { locale: "zh-CN" }],
    ["host font variables + @font-face", { locale: "zh-CN", theme: "light", styles: {
      variables: { "--font-sans": "\"Comic Sans MS\", cursive", "--font-mono": "\"Courier New\"", "--color-background-primary": "#ffffff" },
      css: { fonts: "@font-face { font-family: 'Host Sans'; src: local('Comic Sans MS'); }" } } }],
  ] as const) {
    const page = await openHost(browser, { ctx });
    await regression(page);
    const f = frame(page);
    // the stack names the embedded face first and never a host variable
    expect(await f.evaluate(() => getComputedStyle(document.body).fontFamily), name).toMatch(/^"?stata-apps Inter"?, "?Inter"?/);
    expect(await f.evaluate(() => (document as any).fonts.check('14px "stata-apps Inter"')), name).toBe(true);
    // numbers (a table cell) and Latin-only controls: only the embedded Inter
    const num = await usedFonts(page, "[data-testid^=cell-]");
    expect(num.length, name).toBeGreaterThan(0);
    for (const x of num) expect(x, `${name}: number cell`).toMatch(/Inter/);
    // Chinese: a system Chinese face, never a serif / Japanese / Korean fallback or the host's font
    const zh = await usedFonts(page, "[data-testid=tk-mode-browse] + span");
    expect(zh.some((x) => CJK_FACE.test(x)), `${name}: ${zh}`).toBe(true);
    for (const x of zh) expect(x, name).not.toMatch(BAD_FACE);
    // mixed title + subtitle: Inter for the Latin, a Chinese face for the Hanzi
    const sub = await usedFonts(page, ".kit .subtitle");
    expect(sub.some((x) => /Inter/.test(x)) && sub.some((x) => CJK_FACE.test(x)), `${name}: ${sub}`).toBe(true);
    await page.context().close();
  }
  // a host CSP that blocks data: fonts: the system faces take over, the panel renders the same table
  const page = await openHost(browser, { ctx: { locale: "zh-CN" }, csp: "nofont" });
  await regression(page);
  const num = await usedFonts(page, "[data-testid^=cell-]");
  expect(num.length).toBeGreaterThan(0);
  for (const x of num) expect(x).not.toMatch(BAD_FACE);
  const zh = await usedFonts(page, "[data-testid=tk-mode-browse] + span");
  expect(zh.some((x) => CJK_FACE.test(x)), String(zh)).toBe(true);
  await expect(app(page).locator("tbody tr").first()).toBeVisible();
  await page.context().close();
});

test("fonts: Event Study Lab in the same host (Mock)", async ({ browser }) => {
  test.skip(ONLY_SHOTS, "pictures of another build only");
  const page = await openHost(browser, { ctx: { locale: "zh-CN", theme: "light" }, panel: "event_study" });
  const r = await mcp.toolRaw("stata_event_study", { outcome: "y", id: "id", time: "year", first_treat: "g", controls: ["x", "z"] });
  expect(r.isError ?? false, JSON.stringify(r.content)).toBe(false);
  await sendResult(page, r);
  await expect(app(page).locator(".chat-title h1, .wb-title h1").first()).toBeVisible({ timeout: 60_000 });
  await frame(page).evaluate(() => (document as any).fonts.ready);
  expect(await frame(page).evaluate(() => getComputedStyle(document.body).fontFamily)).toMatch(/^"?stata-apps Inter"?/);
  const h1 = await usedFonts(page, ".chat-title h1, .wb-title h1");
  expect(h1.some((x) => /Inter|YaHei|PingFang|Noto/.test(x)), String(h1)).toBe(true);
  for (const x of h1) expect(x).not.toMatch(BAD_FACE);
  await page.context().close();
});

test("theme: host switches light / dark, background-only host, OS preference, theme button; paper table = white sheet on a desk", async ({ browser }) => {
  test.skip(ONLY_SHOTS, "pictures of another build only");
  const page = await openHost(browser, { ctx: { locale: "zh-CN", theme: "light" } });
  await regression(page);
  expect(await dataTheme(page)).toBe("light");
  const lightBody = await bgOf(page, "body");
  const lightInk = await colorOf(page, "[data-testid^=cell-]");
  // the host switches to dark: the interactive (browse) table follows
  await hostChange(page, { theme: "dark" });
  await expect.poll(() => dataTheme(page)).toBe("dark");
  expect(await bgOf(page, "body")).not.toBe(lightBody);
  const darkInk = await colorOf(page, "[data-testid^=cell-]");
  expect(darkInk).not.toBe(lightInk);
  expect(darkInk).not.toBe("rgb(0, 0, 0)");
  // paper three-line table: a white sheet, black ink, on a grey desk under a short tag, in dark ...
  await app(page).getByTestId("tk-mode-paper").click();
  const desk = app(page).getByTestId("tk-paper-desk");
  await expect(desk).toBeVisible();
  await expect(app(page).getByTestId("tk-paper-tag")).toHaveText("论文三线表");
  await expect(desk).not.toContainText("白纸");
  await expect(desk).not.toContainText("黑字");
  const check = async () => {
    expect(await bgOf(page, ".tk-sheet.paper")).toBe("rgb(255, 255, 255)");
    expect(await colorOf(page, ".tk-paper td")).toBe("rgb(0, 0, 0)");
    const d = await bgOf(page, "[data-testid=tk-paper-desk]");
    expect(d).not.toBe("rgb(255, 255, 255)");
    expect(d).not.toBe(await bgOf(page, "body"));
    // the sheet sits inside the desk with a visible margin of desk around it
    const [db, sb] = await Promise.all([desk.boundingBox(), app(page).locator(".tk-sheet.paper").boundingBox()]);
    expect(sb!.x - db!.x).toBeGreaterThanOrEqual(8);
    expect(sb!.y - db!.y).toBeGreaterThanOrEqual(20);   // the tag is above the sheet
  };
  await check();
  // ... and in light
  await hostChange(page, { theme: "light" });
  await expect.poll(() => dataTheme(page)).toBe("light");
  await check();
  // the card's theme button still overrides, and the next host change wins again
  await app(page).getByTestId("theme").click();
  await expect.poll(() => dataTheme(page)).toBe("dark");
  await hostChange(page, { theme: "light" });
  await expect.poll(() => dataTheme(page)).toBe("light");
  // browse mode has no desk
  await app(page).getByTestId("tk-mode-browse").click();
  await expect(app(page).getByTestId("tk-paper-desk")).toHaveCount(0);
  await page.context().close();

  // a host that sends only its style variables (no theme): its background decides
  const p2 = await openHost(browser, { ctx: { locale: "zh-CN", styles: { variables: { "--color-background-primary": "#1e1e1e" } } } });
  await regression(p2);
  expect(await dataTheme(p2)).toBe("dark");
  await p2.context().close();
  // no host theme at all: the OS preference (prefers-color-scheme) applies, and a later host theme wins
  const p3 = await openHost(browser, { ctx: { locale: "zh-CN" }, dark: true });
  await regression(p3);
  expect(await dataTheme(p3)).toBeNull();
  expect(await bgOf(p3, "body")).toBe("rgb(23, 23, 28)");
  await hostChange(p3, { theme: "light" });
  await expect.poll(() => dataTheme(p3)).toBe("light");
  expect(await bgOf(p3, "body")).toBe("rgb(255, 255, 255)");
  await p3.context().close();
});

test("pictures: before / after (CLIENT_SHOTS)", async ({ browser }) => {
  test.skip(!PHASE, "CLIENT_SHOTS=before|after");
  // dark host, paper three-line table (a reported Codex screenshot), then the browse table, then light
  const page = await openHost(browser, { ctx: { locale: "zh-CN", theme: "dark" }, width: 900 });
  await regression(page);
  await app(page).getByTestId("tk-mode-paper").click();
  await shot(page, "table-dark-paper");
  await app(page).getByTestId("tk-mode-browse").click();
  await shot(page, "table-dark-browse");
  await hostChange(page, { theme: "light" });
  await page.waitForTimeout(300);
  await shot(page, "table-light-browse");
  // close-up of the mixed Chinese / Latin / digits controls (type)
  await shot(page, "type", ".tk-controls");
  await page.context().close();
  const es = await openHost(browser, { ctx: { locale: "zh-CN", theme: "light" }, panel: "event_study", width: 900 });
  const r = await mcp.toolRaw("stata_event_study", { outcome: "y", id: "id", time: "year", first_treat: "g", controls: ["x", "z"] });
  await sendResult(es, r);
  await expect(app(es).locator(".chat-title h1, .wb-title h1").first()).toBeVisible({ timeout: 60_000 });
  await es.waitForTimeout(1500);
  await shot(es, "es-light", "body");
  await es.context().close();
});

test("Table typography across hosts", async ({ browser }) => {
  const reference = new Map<string, unknown>();
  for (const args of [{kind:"regression", estimates:["baseline","controls","full"]},
    {kind:"correlation", vars:["resilience","slack","size","lev","roa","kz"]}, {kind:"summary", vars:["resilience","slack","size","lev","roa","kz"]}]) {
    const r = await mcp.toolRaw("stata_table", {...args, mode:"browser"});
    for (const host of ["browser","embedded"]) {
      const embedded = host === "embedded";
      const page = embedded ? await openHost(browser, {ctx:{locale:"zh-CN",theme:"light"}}) : await browser.newPage({locale:"zh-CN"});
      if (embedded) await sendResult(page,r);
      else { expect(r.structuredContent.browser, JSON.stringify(r.content).slice(0,500)).toBeTruthy(); await page.goto(r.structuredContent.browser.url); }
      const root = embedded ? app(page) : page;
      const table = root.getByTestId("tk-table");
      await expect(table).toBeVisible();
      if (args.kind === "regression") {
        await root.getByTestId("tk-more").click();
        await expect(root.getByTestId("kit-warn-version_unknown")).toHaveClass("hint");
        await expect(root.locator(".tk-extra .chip")).toHaveCount(0);
        await expect(root.locator(".tk-extra .choice").first()).toBeVisible();
      }
      for (const mode of ["browse","paper"]) {
        if (mode === "paper") await root.getByTestId("tk-mode-paper").click();
        const styles = await table.evaluate(async el => {
          await document.fonts.ready;
          return ["thead th:last-child","tbody th.lab","tbody td.num"].map(sel => {
            const s = getComputedStyle(el.querySelector(sel)!);
            return [s.fontFamily,s.fontWeight,s.fontVariantNumeric,s.fontSize,s.color];
          });
        });
        if (process.env.CLIENT_SHOT_TAG) await root.locator(".chat").screenshot({path:join(IMG,
          `client-${process.env.CLIENT_SHOT_TAG}-${host}-${args.kind}-${mode}.png`)});
        if (!reference.has(mode)) reference.set(mode,styles);
        expect.soft(styles).toEqual(reference.get(mode));
        expect(styles[2][2]).toContain("tabular-nums");
        expect(styles[2][0]).toContain("Inter");
      }
      await page.context().close();
    }
  }
});

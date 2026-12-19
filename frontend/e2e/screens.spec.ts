// Screenshots for review (not part of the regression run): `npm run screens` (needs local Stata).
//   SCREENS_PREFIX (default "screens") -> docs/img/<prefix>-*.png
// Stage C3: real Stata in the companion browser, English UI (the reference images are English) for the
// reference comparisons, plus Chinese; chat card (layout A) light / dark / narrow / Model settings /
// under-identified, workbench (layout B) light / dark, the paper figure, the Mock demo, and side-by-side
// collages "reference | ours" (docs/img/<prefix>-compare-*.png).
import { expect, test, type Browser, type Page } from "@playwright/test";
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { settled } from "./labkit";
import { repoPython, StdioMcp } from "./stdio";

const REPO = process.env.E2E_REPO ?? resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const DATA = join(REPO, "tests", "data").replace(/\\/g, "/");
const OUT = join(REPO, "frontend", "e2e", "_out");
const IMG = join(REPO, "docs", "img");
const REF = join(REPO, "docs", "design", "reference");
const P = process.env.SCREENS_PREFIX ?? "screens";
mkdirSync(OUT, { recursive: true });
mkdirSync(IMG, { recursive: true });
const ROLES = { outcome: "y", id: "id", time: "year", first_treat: "g" };
const img = (name: string) => join(IMG, `${P}-${name}`);
const full = (page: Page, name: string) => page.screenshot({ path: img(`${name}.png`), fullPage: true });
const card = (page: Page, name: string) => page.locator(".chat").screenshot({ path: img(`${name}.png`) });

async function openLab(browser: Browser, url: string, locale: string, width: number) {
  const ctx = await browser.newContext({ locale, viewport: { width, height: 1000 }, deviceScaleFactor: 2 });
  const page = await ctx.newPage();
  await page.goto(url);
  await settled(page.mainFrame(), []);
  return page;
}
async function toCard(page: Page) {
  await page.getByTestId("more").click();
  await page.getByTestId("card-view").click();
  await expect(page.locator(".chat")).toBeVisible();
}
async function toWorkbench(page: Page) {
  await page.getByTestId("more").click();
  await page.getByTestId("open-workbench").click();
  await expect(page.locator(".sidebar")).toBeVisible();
}
async function settings(page: Page, open: boolean) {
  const t = page.getByTestId("settings-toggle");
  if (((await t.getAttribute("aria-expanded")) === "true") !== open) await t.click();
}

test("screens: real Stata, chat card + workbench, light / dark / narrow, figure, under-identified", async ({ browser }) => {
  const mcp = new StdioMcp(REPO, join(OUT, "screens-server.log"));
  try {
    await mcp.init();
    await mcp.tool("stata_run", { code: `clear all\nimport delimited using "${DATA}/es_main.csv", clear asdouble` });
    let open = await mcp.tool("stata_event_study", { ...ROLES, controls: ["x", "z"], cluster_candidates: ["state"] });
    const page = await openLab(browser, open.sc.browser.url, "en-US", 1440);
    const f = page.mainFrame();
    // the reference state: baseline without covariates, current specification with x
    await page.getByTestId("pin").click();
    await page.getByTestId("ctl-x").check();
    await settled(f, ["x"], 2);
    await page.mouse.move(0, 0);
    await page.waitForTimeout(500);

    // B: workbench (browser default), light and dark
    await full(page, "workbench-light");
    await page.emulateMedia({ colorScheme: "dark" });
    await page.waitForTimeout(400);
    await full(page, "workbench-dark");
    await page.emulateMedia({ colorScheme: "light" });

    // A: chat card at the reference's width, light and dark
    await toCard(page);
    await page.setViewportSize({ width: 1024, height: 1000 });
    await page.waitForTimeout(500);
    await card(page, "chat-light");
    await page.emulateMedia({ colorScheme: "dark" });
    await page.waitForTimeout(400);
    await card(page, "chat-dark");
    await page.emulateMedia({ colorScheme: "light" });
    // a typical chat column (~720 px)
    await page.setViewportSize({ width: 720, height: 1000 });
    await page.waitForTimeout(400);
    await card(page, "chat-720");

    // Model settings expanded inside the card
    await page.setViewportSize({ width: 1024, height: 1000 });
    await settings(page, true);
    await page.waitForTimeout(300);
    await card(page, "settings");
    await settings(page, false);

    // narrow side panel (~360 px): chart on the first screen, no horizontal scroll down to 320 px
    await page.setViewportSize({ width: 360, height: 760 });
    await page.waitForTimeout(500);
    await page.screenshot({ path: img("narrow-first-screen.png") });
    await card(page, "narrow");
    const chartTop = await page.getByTestId("es-chart").boundingBox();
    expect(chartTop!.y + chartTop!.height).toBeLessThan(760);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
    await page.setViewportSize({ width: 320, height: 760 });
    await page.waitForTimeout(300);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
    await page.emulateMedia({ colorScheme: "dark" });
    await page.setViewportSize({ width: 360, height: 760 });
    await page.waitForTimeout(400);
    await card(page, "narrow-dark");
    await page.emulateMedia({ colorScheme: "light" });

    // paper figure (academic black and white): default (no title) and with the "Include title" export option
    await page.setViewportSize({ width: 1024, height: 1000 });
    await page.getByTestId("fig-toggle").click();
    await expect(page.getByTestId("fig-preview")).toBeVisible();
    await page.getByTestId("fig-size-double").check();
    await page.locator("#fig-tray").screenshot({ path: img("figure-export.png") });
    const png = async (name: string) => {
      const dl = page.waitForEvent("download");
      await page.getByTestId("fig-dl-png").click();
      await (await dl).saveAs(img(`${name}.png`));
    };
    await png("figure-double-en");
    await page.getByTestId("fig-title").check();
    await png("figure-double-en-title");
    await page.getByTestId("fig-title").uncheck();
    await page.getByTestId("fig-size-single").check();
    await page.getByTestId("fig-lang-zh").check();
    await png("figure-single-zh");
    await page.getByTestId("fig-toggle").click();

    // the "…" menu
    await page.getByTestId("more").click();
    await page.waitForTimeout(200);
    await page.locator(".chat-head").screenshot({ path: img("menu.png") });
    await page.keyboard.press("Escape");

    // Chinese UI (browser language zh-CN): a fresh link for a second browser context
    open = await mcp.tool("stata_event_study", { ...ROLES, controls: ["x", "z"], cluster_candidates: ["state"] });
    const zh = await openLab(browser, open.sc.browser.url, "zh-CN", 1440);
    await zh.getByTestId("ctl-x").check();
    await settled(zh.mainFrame(), ["x"], 2);
    await zh.mouse.move(0, 0);
    await zh.waitForTimeout(500);
    await full(zh, "workbench-zh");
    await toCard(zh);
    await zh.setViewportSize({ width: 1024, height: 1000 });
    await zh.waitForTimeout(400);
    await card(zh, "chat-zh");
    await zh.context().close();

    // under-identified: no never-treated units, window -9..8 -> the chart leaves, reason and fixes take its place
    await mcp.tool("stata_run", { code: `clear all\nimport delimited using "${DATA}/es_no_never.csv", clear asdouble` });
    const o2 = await mcp.tool("stata_event_study", { ...ROLES, time: "time", controls: ["x"] });
    expect(o2.isError, o2.text).toBe(false);
    const u = await openLab(browser, o2.sc.browser.url, "en-US", 1024);
    await toCard(u);
    await settings(u, true);
    await u.getByTestId("lead-min").fill("-9");
    await u.getByTestId("lag-max").fill("8");
    await expect(u.getByTestId("underidentified")).toBeVisible({ timeout: 120_000 });
    await settings(u, false);
    await u.waitForTimeout(400);
    await card(u, "underidentified");
    await toWorkbench(u);
    await u.setViewportSize({ width: 1440, height: 1000 });
    await u.waitForTimeout(400);
    await full(u, "workbench-underidentified");
    await u.context().close();
    await page.context().close();
  } finally {
    await mcp.close();
  }
});

test("screens: Mock demo", async ({ browser }) => {
  const demo = spawn(repoPython(REPO), ["-m", "stata_apps", "demo"], {
    cwd: REPO, stdio: ["pipe", "pipe", "pipe"], windowsHide: true,
    env: { ...process.env, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8", STATA_APPS_PREFS_FILE: join(OUT, "prefs-screens.json") },
  });
  let link = "";
  demo.stdout!.setEncoding("utf8");
  demo.stdout!.on("data", (d: string) => {
    const m = d.match(/http:\/\/127\.0\.0\.1:\d+\/lab\?t=[A-Za-z0-9_-]+/);
    if (m && !link) link = m[0];
  });
  try {
    await expect.poll(() => link, { timeout: 30_000 }).not.toBe("");
    const page = await openLab(browser, link, "en-US", 1440);
    await page.waitForTimeout(400);
    await full(page, "mock");
    await toCard(page);
    await page.setViewportSize({ width: 1024, height: 1000 });
    await page.waitForTimeout(400);
    await full(page, "mock-chat");
    await page.context().close();
  } finally {
    if (process.platform === "win32") spawn("taskkill", ["/F", "/T", "/PID", String(demo.pid)], { stdio: "ignore" });
    else demo.kill();
  }
});

test("screens: reference | ours collages", async ({ page }) => {
  const src = (p: string) => `data:image/png;base64,${readFileSync(p).toString("base64")}`;
  const ours = (n: string) => join(IMG, `${P}-${n}.png`);
  test.skip(!existsSync(ours("chat-light")), "run the real-Stata screens first");
  const css = `body{margin:0;padding:28px;background:#eeeef2;font:15px -apple-system,"Segoe UI","Microsoft YaHei",sans-serif;color:#111118}
    h1{font-size:20px;margin:0 0 4px} p{margin:0 0 18px;color:#555} .row{display:grid;gap:20px;align-items:start}
    figure{margin:0;background:#fff;border:1px solid #e3e3ea;border-radius:12px;padding:12px;overflow:hidden}
    figcaption{font-weight:600;margin:0 0 10px;font-size:14px} img{display:block;width:100%;border-radius:6px}
    .crop{width:100%;aspect-ratio:var(--ar);background-repeat:no-repeat;border-radius:6px}`;
  const shoot = async (name: string, title: string, note: string, cols: string, cells: string[], width = 2200) => {
    await page.setViewportSize({ width, height: 900 });
    await page.setContent(`<style>${css}</style><h1>${title}</h1><p>${note}</p><div class="row" style="grid-template-columns:${cols}">${cells.join("")}</div>`);
    await page.waitForTimeout(300);
    await page.screenshot({ path: img(`compare-${name}.png`), fullPage: true });
  };
  const fig = (cap: string, file: string) => `<figure><figcaption>${cap}</figcaption><img src="${src(file)}"></figure>`;
  // ref-2's narrow card: top-right region of the 1536 x 1024 board (x 1195-1510, y 22-455)
  const ref2 = src(join(REF, "ref-2-system-board.png"));
  const narrowRef = `<figure><figcaption>Reference · ref-2 (top right, narrow card)</figcaption><div class="crop" style="--ar:315/433;
    background-image:url(${ref2});background-size:${(1536 / 315) * 100}% auto;background-position:${(1195 / (1536 - 315)) * 100}% ${(22 / (1024 - 433)) * 100}%"></div></figure>`;
  await shoot("chat-light", "Chat card · light — reference (left) vs ours (right)", "ref-1-chat-light.png vs real Stata on tests/data/es_main.csv (baseline pinned without covariates, current spec with x). Numbers are real.",
    "1fr 1fr", [fig("Reference · ref-1", join(REF, "ref-1-chat-light.png")), fig("Ours · chat card 1024 px", ours("chat-light"))]);
  await shoot("chat-dark", "Chat card · dark — reference vs ours", "ref-3-chat-dark.png vs the same state in dark mode.",
    "1fr 1fr", [fig("Reference · ref-3", join(REF, "ref-3-chat-dark.png")), fig("Ours · chat card dark", ours("chat-dark"))]);
  await shoot("narrow", "Narrow card (~360 px) — reference vs ours", "ref-2 top right vs our card at 360 px (light and dark) and its first screen (760 px tall).",
    "1fr 1fr 1fr 1fr", [narrowRef, fig("Ours · first screen 360×760", ours("narrow-first-screen")), fig("Ours · whole card", ours("narrow")), fig("Ours · dark", ours("narrow-dark"))], 1800);
  await shoot("paper", "Paper figure (academic black and white) — reference vs ours", "ref-4 vs our PNG export (double column, 300 dpi). Default: no title (the paper's caption carries it); right: with the “Include title” export option.",
    "1fr 1fr 1fr", [fig("Reference · ref-4", join(REF, "ref-4-paper-figure.png")), fig("Ours · default (no title)", ours("figure-double-en")), fig("Ours · Include title", ours("figure-double-en-title"))], 2600);
  await shoot("system", "Design system board vs the product", "ref-2 (whole board) vs our chat card light / dark at 1024 px.",
    "1.25fr 1fr 1fr", [fig("Reference · ref-2", join(REF, "ref-2-system-board.png")), fig("Ours · light", ours("chat-light")), fig("Ours · dark", ours("chat-dark"))], 2600);
  await shoot("workbench", "Browser workbench (layout B) — light and dark", "Left: controls (re-estimates / display only) and specification history; right: metrics, large chart, pre-trend, notices, comparison with the baseline.",
    "1fr 1fr", [fig("Workbench · light", ours("workbench-light")), fig("Workbench · dark", ours("workbench-dark"))], 2600);
  await shoot("states", "Under-identified · Model settings · Mock", "Under-identified: the chart leaves, the reason and the fixes take its place. Model settings expand inside the card (no native dropdowns). Mock demo keeps its always-visible banner.",
    "1fr 1fr 1fr", [fig("Under-identified (chat card)", ours("underidentified")), fig("Model settings expanded", ours("settings")), fig("Mock demo (chat card)", ours("mock-chat"))], 2600);
});

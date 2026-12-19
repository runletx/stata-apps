// README demo recording (not part of the regression run): `npx playwright test -c e2e/playwright.config.ts e2e/demo.spec.ts`
// Needs a local Stata. REAL Stata, never the Mock engine: a stdio MCP client (playing Claude Code / Codex) loads
// tests/data/es_main.csv with stata_run and calls stata_event_study; the companion browser workbench is recorded.
// Flow: panel appears -> pin the default specification as the baseline -> tick a control (re-estimation, the chart
// refreshes with the baseline overlay) -> export the .do file. Captions are an overlay drawn by this script.
// Output: frontend/e2e/_out/demo/*.webm (converted to docs/img/demo.gif / demo.mp4 by scripts/make_demo.ps1).
import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, rmSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { settled } from "./labkit";
import { StdioMcp } from "./stdio";

const REPO = process.env.E2E_REPO ?? resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const DATA = join(REPO, "tests", "data").replace(/\\/g, "/");
const OUT = join(REPO, "frontend", "e2e", "_out", "demo");
const ROLES = { outcome: "y", id: "id", time: "year", first_treat: "g" };
const W = 1280, H = 860;
// a neutral folder so the recorded "Saved: ..." line shows no repository or user path
const SAVE_DIR = process.env.DEMO_SAVE_DIR ?? "C:/stata-demo/event-study";

async function caption(page: Page, text: string) {
  await page.evaluate((t) => {
    let el = document.getElementById("__demo_caption");
    if (!el) {
      el = document.createElement("div");
      el.id = "__demo_caption";
      el.setAttribute("style", "position:fixed;left:50%;bottom:14px;transform:translateX(-50%);z-index:99999;" +
        "background:rgba(17,19,38,.88);color:#fff;font:500 15px/1.35 'Segoe UI',system-ui,sans-serif;" +
        "padding:9px 16px;border-radius:8px;box-shadow:0 4px 18px rgba(0,0,0,.25);pointer-events:none;" +
        "max-width:80%;text-align:center");
      document.body.appendChild(el);
    }
    el.textContent = t;
  }, text);
}

test("demo recording: real Stata, companion browser workbench", async ({ browser }) => {
  rmSync(OUT, { recursive: true, force: true });
  mkdirSync(OUT, { recursive: true });
  const mcp = new StdioMcp(REPO, join(OUT, "demo-server.log"), { STATA_APPS_PREFS_FILE: join(OUT, "prefs.json") });
  try {
    await mcp.init();
    let r = await mcp.tool("stata_run", { code: `clear all\nimport delimited using "${DATA}/es_main.csv", clear asdouble` });
    expect(r.isError).toBe(false);
    const open = await mcp.tool("stata_event_study", { ...ROLES, controls: ["x", "z"], cluster_candidates: ["state"] });
    expect(open.isError).toBe(false);

    const ctx = await browser.newContext({ locale: "en-US", viewport: { width: W, height: H }, colorScheme: "light",
                                           recordVideo: { dir: OUT, size: { width: W, height: H } } });
    const page = await ctx.newPage();
    await page.goto(open.sc.browser.url);
    const f = page.mainFrame();
    await settled(f, []);
    await expect(page.getByTestId("es-chart")).toBeVisible();
    await expect(page.getByTestId("mock-banner")).toHaveCount(0);
    await caption(page, "The AI ran stata_run (import es_main.csv) and stata_event_study: live Stata 18 result");
    await page.waitForTimeout(3500);

    await caption(page, "Pin the current specification as the baseline");
    await page.waitForTimeout(900);
    await page.getByTestId("pin").click();
    await page.waitForTimeout(2000);

    await caption(page, "Add a control: Stata re-estimates, the chart refreshes against the baseline");
    await page.waitForTimeout(900);
    await page.getByTestId("ctl-x").check();
    await settled(f, ["x"], 2);
    await expect(page.getByTestId("sample-change")).toBeVisible();
    await page.waitForTimeout(4000);

    await caption(page, "Export a standalone .do file that reproduces this result in a fresh Stata session");
    await page.waitForTimeout(900);
    await page.getByTestId("save-do").first().click();
    const path = page.getByTestId("save-path");
    await expect(path).toBeVisible();
    mkdirSync(SAVE_DIR, { recursive: true });
    rmSync(join(SAVE_DIR, "event_study.do"), { force: true });
    rmSync(join(SAVE_DIR, "event_study_data.dta"), { force: true });
    await path.fill(join(SAVE_DIR, "event_study.do"));
    await page.waitForTimeout(800);
    await page.getByTestId("save-confirm").click();
    await expect(page.getByTestId("save-done")).toBeVisible();
    await page.waitForTimeout(3500);
    await page.screenshot({ path: join(OUT, "last-frame.png") });
    await ctx.close();
  } finally {
    await mcp.close();
  }
});

// README stills (real Stata, English UI): chat card light / dark, workbench, paper figure -> docs/img/readme-*.png
test("readme stills: real Stata, chat card light / dark, workbench, paper figure", async ({ browser }) => {
  const IMG = join(REPO, "docs", "img");
  mkdirSync(OUT, { recursive: true });
  const mcp = new StdioMcp(REPO, join(OUT, "stills-server.log"), { STATA_APPS_PREFS_FILE: join(OUT, "prefs-stills.json") });
  try {
    await mcp.init();
    await mcp.tool("stata_run", { code: `clear all\nimport delimited using "${DATA}/es_main.csv", clear asdouble` });
    const open = await mcp.tool("stata_event_study", { ...ROLES, controls: ["x", "z"], cluster_candidates: ["state"] });
    const ctx = await browser.newContext({ locale: "en-US", viewport: { width: 1360, height: 900 }, deviceScaleFactor: 1.5 });
    const page = await ctx.newPage();
    await page.goto(open.sc.browser.url);
    const f = page.mainFrame();
    await settled(f, []);
    await page.getByTestId("pin").click();
    await page.getByTestId("ctl-x").check();
    await settled(f, ["x"], 2);
    await page.waitForTimeout(600);
    await page.screenshot({ path: join(IMG, "readme-workbench.png") });

    await page.getByTestId("more").click();
    await page.getByTestId("card-view").click();
    await expect(page.locator(".chat")).toBeVisible();
    await page.setViewportSize({ width: 900, height: 1000 });
    await page.waitForTimeout(600);
    await page.locator(".chat").screenshot({ path: join(IMG, "readme-chat-light.png") });
    await page.emulateMedia({ colorScheme: "dark" });
    await page.waitForTimeout(500);
    await page.locator(".chat").screenshot({ path: join(IMG, "readme-chat-dark.png") });
    await page.emulateMedia({ colorScheme: "light" });

    await page.getByTestId("fig-toggle").click();
    await expect(page.getByTestId("fig-preview")).toBeVisible();
    await page.getByTestId("fig-size-double").check();
    const dl = page.waitForEvent("download");
    await page.getByTestId("fig-dl-png").click();
    await (await dl).saveAs(join(IMG, "readme-figure.png"));
    await ctx.close();
  } finally {
    await mcp.close();
  }
});

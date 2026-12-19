// Chart Kit B batch + node-and-edge diagrams, e2e + screenshots (real Stata, companion browser page /kit).
//   npm run e2e:chart   (runs with the A-batch file)
//   - every B kind renders (box, band, stacked area, spike, Kaplan-Meier, heatmaps, pie, facets, scatter matrix,
//     mediation, SEM path, network); recipe options re-run Stata through the panel (kit_data) without the model;
//     view switches (orientation, steps, edges only, intervals) call nothing; a mediation diagram re-fits with the fixed template when a variable changes
//     and its effects are always visible; 360 px has no horizontal scroll; export SVG / PDF / do-file of a diagram.
//   - CK_SHOTS=1 also writes docs/img/ck-b-*.png (light / dark x en / zh, 360 px).
import { expect, test, type Browser, type Page } from "@playwright/test";
import { existsSync, mkdirSync, readFileSync, rmSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { StdioMcp } from "./stdio";

const REPO = process.env.E2E_REPO ?? resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const DATA = join(REPO, "tests", "data").replace(/\\/g, "/");
const OUT = join(REPO, "frontend", "e2e", "_out");
const IMG = join(REPO, "docs", "img");
const SHOTS = process.env.CK_SHOTS === "1";
mkdirSync(OUT, { recursive: true });

const SETUP = `clear all
import delimited using "${DATA}/tk_firms.csv", clear asdouble
do "${DATA}/tk_firms_setup.do"
do "${DATA}/ck_setup.do"
do "${DATA}/ck_b_setup.do"`;

async function open(browser: Browser, url: string, o: { locale?: string; width?: number; dark?: boolean } = {}) {
  const ctx = await browser.newContext({ locale: o.locale ?? "en-US", viewport: { width: o.width ?? 760, height: 1000 },
    deviceScaleFactor: 2, colorScheme: o.dark ? "dark" : "light" });
  const page = await ctx.newPage();
  await page.goto(url, { timeout: 30_000 });
  await expect(page.getByTestId("ck-canvas").first()).toBeVisible({ timeout: 30_000 });
  await page.waitForTimeout(500);
  return page;
}
const shot = async (page: Page, name: string) => {
  if (!SHOTS) return;
  mkdirSync(IMG, { recursive: true });
  await page.waitForTimeout(300);
  await page.locator(".chat").screenshot({ path: join(IMG, `ck-b-${name}.png`) });
};
const apiCalls = (page: Page, op: string) =>
  page.evaluate((o) => performance.getEntriesByType("resource").filter((e) => e.name.includes(`/api/kit/${o}`)).length, op);

const CASES: { name: string; args: Record<string, unknown>; all?: boolean; narrow?: boolean; check?: (p: Page, lang: "en" | "zh") => Promise<void> }[] = [
  { name: "box", args: { kind: "box", y: "size", over: "industry" }, all: true, narrow: true },
  { name: "band", args: { kind: "band", x: "bt", y: "bm", over: "bg", options: { lo: "blo", hi: "bhi" } }, all: true, narrow: true },
  { name: "area", args: { kind: "area", y: "slack", x: "year", over: "region", options: { percent: true } }, all: true },
  { name: "spike", args: { kind: "spike", y: "perf", x: "year", stat: "mean" } },
  { name: "km", args: { kind: "step", over: "soe", options: { source: "km" } }, all: true, narrow: true },
  { name: "heatmap-corr", args: { kind: "heatmap", y: ["size", "lev", "roa", "slack", "perf"] }, all: true, narrow: true,
    check: async (p) => { await expect(p.getByTestId("ck-heat-legend")).toBeVisible(); } },
  { name: "heatmap-table", args: { kind: "heatmap", options: { rows: "industry", cols: "region", stat: "row_pct" } } },
  { name: "pie", args: { kind: "pie", over: "industry" }, all: true, narrow: true },
  { name: "facet", args: { kind: "facet", y: "margin", x: "size", fit: "quadratic", options: { of: "scatter", by: "region" } }, all: true, narrow: true,
    check: async (p) => { await expect(p.getByTestId("ck-facet")).toHaveCount(3); } },
  { name: "matrix", args: { kind: "facet", y: ["size", "lev", "roa"], options: { of: "matrix", max_points: 600 } },
    check: async (p) => { await expect(p.getByTestId("ck-facet")).toHaveCount(3); await expect(p.getByTestId("ck-sampled")).toBeVisible(); } },
  { name: "mediation", args: { kind: "mediation", y: "perf", x: "size", options: { mediators: ["dig", "inno"] } }, all: true, narrow: true,
    check: async (p, lang) => { await expect(p.getByTestId("ck-effects")).toContainText(lang === "zh" ? "间接效应" : "Indirect effect"); await expect(p.getByTestId("ck-med-line")).toContainText("size → dig, inno → perf"); await p.getByTestId("ck-med-edit").click(); await expect(p.getByTestId("ck-med-mediators")).toBeVisible(); } },
  { name: "path", args: { kind: "path", estimates: "sem1" }, all: true, narrow: true,
    check: async (p) => { await expect(p.getByTestId("ck-effects")).toBeVisible(); } },
  { name: "network", args: { kind: "network", options: { from: "ego", to: "alter", weight: "tie" } }, all: true, narrow: true },
];

test("Chart Kit B batch and node-and-edge diagrams: render, panel re-runs, view switches, export (real Stata)", async ({ browser }) => {
  test.setTimeout(900_000);
  const mcp = new StdioMcp(REPO, join(OUT, "chartkit-b-server.log"));
  try {
    await mcp.init();
    const run = await mcp.tool("stata_run", { code: SETUP });
    expect(run.isError, run.text).toBe(false);

    for (const c of CASES) {
      const combos: [string, "en" | "zh", boolean][] = SHOTS ? (c.all
        ? [["en-US", "en", false], ["en-US", "en", true], ["zh-CN", "zh", false], ["zh-CN", "zh", true]]
        : [["en-US", "en", false], ["zh-CN", "zh", true]]) : [["en-US", "en", false]];
      for (const [locale, lang, dark] of combos) {
        const r = await mcp.tool("stata_chart", { ...c.args, mode: "browser" });
        expect(r.isError, r.text).toBe(false);
        const page = await open(browser, r.sc.browser.url, { locale, dark });
        await expect(page.getByTestId("kit-title")).toHaveText(r.sc.spec.title[lang]);
        await expect(page.getByTestId("kit-prov")).toContainText("Stata");
        if (c.check) await c.check(page, lang);
        await shot(page, `${c.name}-${lang}-${dark ? "dark" : "light"}`);
        if (c.narrow && lang === "en" && !dark) {
          await page.setViewportSize({ width: 360, height: 1000 });
          await page.waitForTimeout(350);
          const sw = await page.evaluate(() => document.documentElement.scrollWidth);
          expect(sw, c.name).toBeLessThanOrEqual(362);
          await shot(page, `${c.name}-en-light-360`);
        }
        await page.context().close();
      }
    }

    // ------------------------------------------- recipe options re-run Stata (no model); view switches call nothing ----
    let r = await mcp.tool("stata_chart", { kind: "box", y: "size", over: "industry", mode: "browser" });
    let page = await open(browser, r.sc.browser.url);
    let d = await apiCalls(page, "data");
    await page.getByTestId("ck-orient-h").check();
    expect(await apiCalls(page, "data")).toBe(d);
    await page.getByTestId("ck-over-region").check();
    await expect.poll(() => apiCalls(page, "data")).toBe(d + 1);
    await expect(page.getByTestId("kit-title")).toContainText("Size");
    await page.context().close();

    r = await mcp.tool("stata_chart", { kind: "band", x: "bt", y: "bm", over: "bg", options: { lo: "blo", hi: "bhi" }, mode: "browser" });
    page = await open(browser, r.sc.browser.url);
    d = await apiCalls(page, "data");
    await page.getByTestId("ck-step").check();
    await page.getByTestId("ck-outline").check();
    await shot(page, "band-steps-outline-en-light");
    expect(await apiCalls(page, "data")).toBe(d);
    await page.context().close();

    r = await mcp.tool("stata_chart", { kind: "step", over: "soe", options: { source: "km" }, mode: "browser" });
    page = await open(browser, r.sc.browser.url);
    d = await apiCalls(page, "data");
    await page.getByTestId("ck-show-ci").uncheck();
    expect(await apiCalls(page, "data")).toBe(d);
    await page.getByTestId("ck-show-ci").check();
    await page.getByTestId("ck-level-90").check();
    await expect.poll(() => apiCalls(page, "data")).toBe(d + 1);
    await expect(page.getByTestId("ck-notes")).toContainText("90%");
    await page.context().close();

    r = await mcp.tool("stata_chart", { kind: "path", estimates: "sem1", mode: "browser" });
    page = await open(browser, r.sc.browser.url);
    d = await apiCalls(page, "data");
    await page.getByTestId("ck-std").check();
    await expect.poll(() => apiCalls(page, "data")).toBe(d + 1);
    await expect(page.locator(".chat-title .subtitle")).toContainText("standardized");
    await page.context().close();

    r = await mcp.tool("stata_chart", { kind: "network", options: { from: "ego", to: "alter", weight: "tie" }, mode: "browser" });
    page = await open(browser, r.sc.browser.url);
    d = await apiCalls(page, "data");
    await page.getByTestId("ck-directed").uncheck();
    await expect.poll(() => apiCalls(page, "data")).toBe(d + 1);
    await expect(page.locator(".chat-title")).toContainText("–");
    await page.context().close();

    r = await mcp.tool("stata_chart", { kind: "facet", y: "size", options: { of: "histogram", by: "region" }, mode: "browser" });
    page = await open(browser, r.sc.browser.url);
    await expect(page.getByTestId("ck-facet")).toHaveCount(3);
    d = await apiCalls(page, "data");
    await page.getByTestId("ck-by-soe").check();
    await expect(page.getByTestId("ck-facet")).toHaveCount(2, { timeout: 30_000 });
    expect(await apiCalls(page, "data")).toBe(d + 1);
    await page.context().close();

    // ---------------- mediation: re-fitted by the panel with the fixed sem template; export ----
    r = await mcp.tool("stata_chart", { kind: "mediation", y: "perf", x: "size", options: { mediators: ["dig", "inno"] }, mode: "browser" });
    page = await open(browser, r.sc.browser.url);
    await expect(page.getByTestId("ck-nofit")).toHaveCount(0);
    await page.getByTestId("ck-med-edit").click();                           // the variable pickers are folded by default
    await expect(page.getByTestId("ck-mediators-dig")).toBeChecked();
    await expect(page.getByTestId("ck-mediators-perf")).toBeDisabled();       // the outcome cannot also be a mediator
    d = await apiCalls(page, "data");
    await page.getByTestId("ck-mediators-inno").uncheck();
    await expect.poll(() => apiCalls(page, "data")).toBe(d + 1);
    await expect(page.getByTestId("kit-title")).not.toContainText("Innovation", { timeout: 120_000 });
    await expect(page.getByTestId("ck-effects")).toContainText("Indirect effect");
    await page.getByTestId("ck-mediators-inno").check();
    await expect(page.getByTestId("kit-title")).toContainText("Innovation", { timeout: 120_000 });
    await expect(page.locator(".app.is-busy")).toHaveCount(0, { timeout: 60_000 });
    d = await apiCalls(page, "data");
    await page.getByTestId("ck-show-ci").uncheck();
    expect(await apiCalls(page, "data")).toBe(d);
    await page.getByTestId("ck-show-ci").check();
    const dir = join(OUT, "chart-b-export");
    if (existsSync(dir)) rmSync(dir, { recursive: true });
    mkdirSync(dir, { recursive: true });
    for (const fmt of ["svg", "pdf", "do"]) {
      await page.getByTestId("kit-export").click();
      await expect(page.getByTestId("kit-export-dialog")).toBeVisible();
      await page.getByTestId(`export-fmt-${fmt}`).check();
      if (await page.getByTestId("export-type-folder").isVisible()) await page.getByTestId("export-type-folder").click();
      await page.getByTestId("export-dir").fill(dir);
      await page.getByTestId("export-name").fill("ck_mediation");
      if (fmt === "svg") await shot(page, "export-dialog-en-light");
      await page.getByTestId("export-save").click();
      await expect(page.getByTestId("kit-saved")).toContainText(`ck_mediation.${fmt}`, { timeout: 180_000 });
    }
    expect(readFileSync(join(dir, "ck_mediation.svg"), "utf-8")).toContain('data-role="edge"');
    expect(readFileSync(join(dir, "ck_mediation.pdf")).subarray(0, 4).toString()).toBe("%PDF");
    expect(readFileSync(join(dir, "ck_mediation.do"), "utf-8")).toContain("estat teffects");
    await page.context().close();
  } finally {
    mcp.close();
  }
});

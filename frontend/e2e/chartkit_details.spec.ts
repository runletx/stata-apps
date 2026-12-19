// Chart Kit details, e2e with real Stata on the companion browser page /kit.   npm run e2e:chart
//   - #16 pie: eight slices in eight different categorical colours (indigo first), light and dark;
//   - #17 facets: the panel picker lists group codes only (no bt / tie / event); panels by bt (asked by the model)
//     draw with "too few observations; not fitted" on every panel; a re-run that fails keeps the chart -- the same
//     ECharts instances, no blank frame, nothing moves -- and says why over the plot;
//   - #19 path diagrams (gsem1, sem1) and the mediation diagram render; the mediation diagram re-fits from the panel
// in place;
//   - #5 every chart kind switches to its paper figure, and the preview is byte for byte the SVG the export writes
//     (single and double column).
//   - CK_SHOTS=1 also writes docs/img/chartkit-details-*.png.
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
  await page.locator(".chat").screenshot({ path: join(IMG, `chartkit-details-${name}.png`) });
};
const apiCalls = (page: Page, op: string) =>
  page.evaluate((o) => performance.getEntriesByType("resource").filter((e) => e.name.includes(`/api/kit/${o}`)).length, op);
const order = (page: Page, testid: string) =>
  page.locator(`[data-testid=${testid}] input[type=radio]`).evaluateAll((xs) => xs.map((x) => (x as HTMLInputElement).dataset.testid));

/** Every frame: the ECharts instance ids of all canvases, their ink, the top of the first canvas, the error bar. */
async function watch(page: Page) {
  await page.evaluate(() => {
    const w = window as any;
    w.__f = [];
    const tick = () => {
      const els = [...document.querySelectorAll("[data-testid=ck-canvas]")] as HTMLElement[];
      let ink = 0;
      for (const el of els) {
        const cv = el.querySelector("canvas") as HTMLCanvasElement | null;
        if (cv && cv.width) { const d = cv.getContext("2d")!.getImageData(0, 0, cv.width, cv.height).data; for (let i = 3; i < d.length; i += 512) if (d[i] > 0) ink++; }
      }
      w.__f.push({ inst: els.map((e) => e.getAttribute("_echarts_instance_")).join(","), n: els.length, ink,
        top: Math.round(els[0]?.getBoundingClientRect().top ?? -1), err: !!document.querySelector("[data-testid=ck-rerun-error]") });
      if (!w.__stop) requestAnimationFrame(tick);
    };
    tick();
  });
}
const stop = (page: Page) => page.evaluate(() => { (window as any).__stop = true; return (window as any).__f as { inst: string; n: number; ink: number; top: number; err: boolean }[]; });

async function exportSvg(page: Page, dir: string, name: string): Promise<string> {
  await page.getByTestId("kit-export").click();
  await expect(page.getByTestId("kit-export-dialog")).toBeVisible();
  await page.getByTestId("export-fmt-svg").check();
  if (await page.getByTestId("export-type-folder").isVisible()) await page.getByTestId("export-type-folder").click();
  await page.getByTestId("export-dir").fill(dir);
  await page.getByTestId("export-name").fill(name);
  await page.getByTestId("export-save").click();
  await expect(page.getByTestId("kit-saved")).toContainText(`${name}.svg`, { timeout: 60_000 });
  return readFileSync(join(dir, `${name}.svg`), "utf-8");
}
const previewSvg = (page: Page) => page.getByTestId("ck-paper-img").evaluate((img) => decodeURIComponent((img as HTMLImageElement).src.split(",").slice(1).join(",")));

// one chart of every kind (A batch, B batch, node-and-edge)
const KINDS: [string, Record<string, unknown>][] = [
  ["line", { kind: "line", y: "margin", x: "size", fit: "quadratic" }],
  ["bar", { kind: "bar", y: "resilience", over: "industry", options: { ci: true } }],
  ["histogram", { kind: "histogram", y: "size", options: { normal: true } }],
  ["density", { kind: "density", y: "size", over: "soe" }],
  ["coefplot", { kind: "point_interval", estimates: ["m1", "m2", "m3"], options: { keep: ["size", "lev", "roa", "slack"] } }],
  ["box", { kind: "box", y: "size", over: "industry" }],
  ["band", { kind: "band", x: "bt", y: "bm", over: "bg", options: { lo: "blo", hi: "bhi" } }],
  ["area", { kind: "area", y: "slack", x: "year", over: "region", options: { percent: true } }],
  ["spike", { kind: "spike", y: "perf", x: "year", stat: "mean" }],
  ["km", { kind: "step", over: "soe", options: { source: "km" } }],
  ["heatmap", { kind: "heatmap", options: { source: "table", rows: "industry", cols: "region", stat: "row_pct" } }],
  ["pie", { kind: "pie", over: "industry" }],
  ["facet", { kind: "facet", y: "margin", x: "size", fit: "quadratic", options: { of: "scatter", by: "region" } }],
  ["matrix", { kind: "facet", y: ["size", "lev", "roa"], options: { of: "matrix" } }],
  ["mediation", { kind: "mediation", y: "perf", x: "size", options: { mediators: ["dig", "inno"] } }],
  ["path-gsem", { kind: "path", estimates: "gsem1" }],
  ["path-sem", { kind: "path", estimates: "sem1" }],
  ["network", { kind: "network", options: { from: "ego", to: "alter", weight: "tie" } }],
];

test("palette, group pickers, small panels, failed re-run in place, diagrams, paper preview (real Stata)", async ({ browser }) => {
  const mcp = new StdioMcp(REPO, join(OUT, "chartkit-details-server.log"));
  try {
    await mcp.init();
    const run = await mcp.tool("stata_run", { code: SETUP });
    expect(run.isError, run.text).toBe(false);
    const chart = async (args: Record<string, unknown>) => {
      const r = await mcp.tool("stata_chart", { ...args, mode: "browser" });
      expect(r.isError, r.text).toBe(false);
      return r;
    };

    // ---------------------------------------------------------------- #16 pie colours ----
    for (const [locale, dark] of [["en-US", false], ["zh-CN", true]] as [string, boolean][]) {
      const r = await chart({ kind: "pie", over: "industry" });
      const page = await open(browser, r.sc.browser.url, { locale, dark });
      const keys = await page.locator("[data-testid=ck-legend] .ck-key-bar").evaluateAll((xs) => xs.map((x) => getComputedStyle(x).backgroundColor));
      expect(keys.length).toBe(8);
      expect(new Set(keys).size, "eight different slice colours").toBe(8);
      expect(keys[0]).toBe(dark ? "rgb(142, 139, 255)" : "rgb(91, 87, 230)");   // indigo first
      await shot(page, `pie-${dark ? "zh-dark" : "en-light"}`);
      await page.context().close();
    }

    // ------------------------------------------------- #17 facet pickers, small panels ----
    let r = await chart({ kind: "facet", y: "margin", x: "size", fit: "quadratic", options: { of: "scatter", by: "region" } });
    let page = await open(browser, r.sc.browser.url, { locale: "zh-CN" });
    const by = await order(page, "ck-by");
    for (const n of ["bt", "tie", "event", "bg", "dur"]) expect(by, n).not.toContain(`ck-by-${n}`);
    expect(by).toEqual(expect.arrayContaining(["ck-by-industry", "ck-by-soe", "ck-by-region"]));
    await shot(page, "facet-zh-light");
    // a re-run that fails keeps the chart in place: forced failure of the next kit_data call
    await watch(page);
    await page.route("**/api/kit/data", (route) => route.fulfill({ status: 200, contentType: "application/json",
      body: JSON.stringify({ isError: true, content: [{ type: "text", text: "Not made: too few observations for a fitted curve (2)" }],
        structuredContent: { status: "invalid_arguments", message: "too few observations for a fitted curve (2)", message_zh: "观测太少，不能拟合曲线（2 个）" } }) }));
    await page.getByTestId("ck-by-soe").check();
    await expect(page.getByTestId("ck-rerun-error")).toContainText("观测太少");
    await expect(page.getByTestId("ck-rerun-error")).toContainText("保留上一张图");
    await page.waitForTimeout(400);
    let frames = await stop(page);
    expect(new Set(frames.map((f) => f.inst)).size, "the same ECharts instances throughout (nothing rebuilt)").toBe(1);
    expect(frames[0].n).toBe(3);
    expect(Math.min(...frames.map((f) => f.ink)), "never a blank frame").toBeGreaterThan(30);
    expect(new Set(frames.map((f) => f.top)).size, "nothing moves").toBe(1);
    await expect(page.getByTestId("ck-facet")).toHaveCount(3);
    await expect(page.getByTestId("kit-error")).toHaveCount(0);           // no card-level error row above the chart
    await expect(page.getByTestId("ck-by-region")).toBeChecked();          // the choice falls back to the chart shown
    await shot(page, "rerun-error-zh-light");
    await page.unroute("**/api/kit/data");
    // the next re-run works and clears the bar, in place
    await page.getByTestId("ck-by-soe").check();
    await expect(page.getByTestId("ck-facet")).toHaveCount(2, { timeout: 120_000 });
    await expect(page.getByTestId("ck-rerun-error")).toHaveCount(0);
    await page.context().close();
    // a reported case: panels by bt (8 panels of 2 points) -- a chart, not an error
    r = await chart({ kind: "facet", y: "margin", x: "size", fit: "quadratic", options: { of: "scatter", by: "bt" } });
    page = await open(browser, r.sc.browser.url, { locale: "zh-CN" });
    await expect(page.getByTestId("ck-facet")).toHaveCount(8);
    await expect(page.getByTestId("ck-facet-note")).toHaveCount(8);
    await expect(page.getByTestId("ck-facet-note").first()).toHaveText("观测太少，未拟合");
    await shot(page, "facet-bt-zh-light");
    await page.context().close();

    // -------------------------------------------- #19 diagrams; mediation re-fit in place ----
    for (const [name, args] of [["path-gsem", { kind: "path", estimates: "gsem1" }], ["path-sem", { kind: "path", estimates: "sem1" }],
      ["mediation", { kind: "mediation", y: "perf", x: "size", options: { mediators: ["dig", "inno"] } }]] as [string, Record<string, unknown>][]) {
      for (const [locale, lang, dark, width] of [["en-US", "en", false, 760], ["zh-CN", "zh", true, 760], ["en-US", "en", false, 360]] as [string, string, boolean, number][]) {
        r = await chart(args);
        page = await open(browser, r.sc.browser.url, { locale, dark, width });
        if (width === 360) expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
        await shot(page, `${name}-${width === 360 ? "360" : `${lang}-${dark ? "dark" : "light"}`}`);
        await page.context().close();
      }
    }
    r = await chart({ kind: "mediation", y: "perf", x: "size", options: { mediators: ["dig", "inno"] } });
    page = await open(browser, r.sc.browser.url, { locale: "zh-CN" });
    await page.getByTestId("ck-notes").locator("summary").click();
    await expect(page.getByTestId("ck-notes")).toContainText("模型由 Stata sem 按固定模板估计");
    await watch(page);
    await page.getByTestId("ck-med-edit").click();                           // folded by default
    const d0 = await apiCalls(page, "data");
    await page.getByTestId("ck-controls-lev").check();
    await expect.poll(() => apiCalls(page, "data")).toBe(d0 + 1);
    await expect(page.locator(".app.is-busy")).toHaveCount(0, { timeout: 120_000 });
    frames = await stop(page);
    expect(new Set(frames.map((f) => f.inst)).size, "re-fit in place: one ECharts instance").toBe(1);
    expect(Math.min(...frames.map((f) => f.ink))).toBeGreaterThan(30);
    await expect(page.getByTestId("ck-controls-lev")).toBeChecked();
    expect(await page.getByTestId("ck-notes").textContent()).toContain("lev");
    await shot(page, "mediation-refit-zh-light");
    await page.context().close();

    // ---------------------------- #5 paper preview of every kind = the exported SVG ----
    const dir = join(OUT, "chartkit-details-paper");
    if (existsSync(dir)) rmSync(dir, { recursive: true });
    mkdirSync(dir, { recursive: true });
    for (const [name, args] of KINDS) {
      r = await chart(args);
      page = await open(browser, r.sc.browser.url);
      const d = await apiCalls(page, "data");
      await page.getByTestId("ck-mode-paper").check();
      await expect(page.getByTestId("ck-paper-img")).toBeVisible();
      await expect(page.getByTestId("ck-paper-note")).toContainText("PDF (Stata)");
      const single = await previewSvg(page);
      expect(single.startsWith("<svg"), name).toBe(true);
      expect(await exportSvg(page, dir, `${name}-single`), `${name}: preview = exported SVG (single)`).toBe(single);
      if (["line", "pie", "mediation", "path-gsem", "box"].includes(name)) {
        await page.getByTestId("ck-psize-double").check();
        const dbl = await previewSvg(page);
        expect(dbl).not.toBe(single);
        expect(await exportSvg(page, dir, `${name}-double`), `${name}: preview = exported SVG (double)`).toBe(dbl);
        await page.getByTestId("ck-psize-single").check();
      }
      if (["line", "pie", "path-gsem", "facet", "mediation"].includes(name)) await shot(page, `paper-${name}-en-light`);
      expect(await apiCalls(page, "data"), "switching to the paper figure does not call Stata").toBe(d);
      await page.getByTestId("ck-mode-browse").check();
      await expect(page.getByTestId("ck-canvas").first()).toBeVisible();
      await page.context().close();
    }
    // dark theme: the paper figure stays a white sheet
    r = await chart({ kind: "path", estimates: "gsem1" });
    page = await open(browser, r.sc.browser.url, { locale: "zh-CN", dark: true });
    await page.getByTestId("ck-mode-paper").check();
    expect(await page.locator(".ck-paper-sheet").evaluate((e) => getComputedStyle(e).backgroundColor)).toBe("rgb(255, 255, 255)");
    await shot(page, "paper-path-gsem-zh-dark");
    await page.context().close();
  } finally {
    mcp.close();
  }
});

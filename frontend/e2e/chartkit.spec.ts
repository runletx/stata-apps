// Chart Kit e2e + screenshots (real Stata, companion browser page /kit). `npm run e2e:chart`
//   - functional checks: the six A-batch kinds render; a recipe option (bins, variable, fit) re-runs Stata through
//     the panel (kit_data) without the model; view switches (intervals, orientation) call nothing; the sampling label
//     of a big scatter is visible over the plot (also at 360 px) and the warning row stays; the stale notice appears
//     when the data changes and "Refresh" clears it; sample warnings of a coefficient plot are visible; export writes
//     SVG / PDF / do-file through the shared dialog.
//   - CK_SHOTS=1 also writes docs/img/ck-a-*.png (light / dark x en / zh, 360 px).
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

// tk_firms (synthetic) + a synthetic inverted-U outcome for the quadratic fit, and three stored models
export const CK_SETUP = `clear all
import delimited using "${DATA}/tk_firms.csv", clear asdouble
do "${DATA}/tk_firms_setup.do"
do "${DATA}/ck_setup.do"`;

async function open(browser: Browser, url: string, o: { locale?: string; width?: number; dark?: boolean } = {}) {
  const ctx = await browser.newContext({ locale: o.locale ?? "en-US", viewport: { width: o.width ?? 760, height: 1000 },
    deviceScaleFactor: 2, colorScheme: o.dark ? "dark" : "light" });
  const page = await ctx.newPage();
  await page.goto(url, { timeout: 30_000 });
  await expect(page.getByTestId("ck-canvas")).toBeVisible({ timeout: 30_000 });
  await page.waitForTimeout(400);
  return page;
}
const shot = async (page: Page, name: string) => {
  if (!SHOTS) return;
  mkdirSync(IMG, { recursive: true });
  await page.waitForTimeout(250);
  await page.locator(".chat").screenshot({ path: join(IMG, `ck-a-${name}.png`) });
};
const apiCalls = (page: Page, op: string) =>
  page.evaluate((o) => performance.getEntriesByType("resource").filter((e) => e.name.includes(`/api/kit/${o}`)).length, op);

const CASES: { name: string; args: Record<string, unknown>; all?: boolean; narrow?: boolean }[] = [
  { name: "line-quadratic", args: { kind: "line", y: "margin", x: "size", stat: "none", fit: "quadratic" }, all: true, narrow: true },
  { name: "line-means", args: { kind: "line", y: "resilience", x: "year", stat: "mean", over: "soe" } },
  { name: "line-spline", args: { kind: "line", y: "margin", x: "size", fit: { method: "spline", knots: 4 } } },
  { name: "line-lpoly", args: { kind: "line", y: "margin", x: "size", fit: "lpoly" } },
  { name: "density", args: { kind: "density", y: "size", over: "soe", options: { normal: false } } },
  { name: "bar", args: { kind: "bar", y: "resilience", over: "industry", options: { ci: true } }, narrow: true },
  { name: "histogram", args: { kind: "histogram", y: "size", options: { normal: true } } },
  { name: "scatter-fit", args: { kind: "scatter", y: "margin", x: "size", fit: "lowess" } },
  { name: "coefplot", args: { kind: "point_interval", estimates: ["m1", "m2", "m3"], options: { keep: ["size", "lev", "roa", "slack"] } }, all: true, narrow: true },
  { name: "means", args: { kind: "point_interval", y: ["resilience", "slack"], over: "soe", options: { source: "data" } } },
];

test("Chart Kit A batch: six kinds, panel re-runs, view switches, export (real Stata, browser page)", async ({ browser }) => {
  const mcp = new StdioMcp(REPO, join(OUT, "chartkit-server.log"));
  try {
    await mcp.init();
    const run = await mcp.tool("stata_run", { code: CK_SETUP });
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
        if (c.args.fit === "quadratic") await expect(page.getByTestId("ck-fit")).toContainText(lang === "zh" ? "转折点" : "turning point");
        await shot(page, `${c.name}-${lang}-${dark ? "dark" : "light"}`);
        if (c.narrow && lang === "en" && !dark && SHOTS) {
          await page.setViewportSize({ width: 360, height: 1000 });
          await page.waitForTimeout(300);
          const sw = await page.evaluate(() => document.documentElement.scrollWidth);
          expect(sw).toBeLessThanOrEqual(362);
          await shot(page, `${c.name}-en-light-360`);
        }
        await page.context().close();
      }
    }

    // ---------------------------------------------- panel re-runs (no model) and view switches (no Stata) ----
    let r = await mcp.tool("stata_chart", { kind: "histogram", y: "size", mode: "browser" });
    let page = await open(browser, r.sc.browser.url);
    const d0 = await apiCalls(page, "data");
    await page.getByTestId("ck-bins-20").check();
    await expect(page.getByTestId("ck-notes")).toContainText("20 bins");
    expect(await apiCalls(page, "data")).toBe(d0 + 1);
    await page.getByTestId("ck-scale-frequency").check();
    await expect.poll(() => apiCalls(page, "data")).toBe(d0 + 2);
    await expect(page.getByTestId("ck-scale-frequency")).toBeChecked();
    await expect(page.getByTestId("ck-notes")).toContainText("20 bins");
    await page.context().close();

    r = await mcp.tool("stata_chart", { kind: "line", y: "margin", x: "size", fit: "quadratic", mode: "browser" });
    page = await open(browser, r.sc.browser.url);
    const d1 = await apiCalls(page, "data");
    await page.getByTestId("ck-show-ci").uncheck();
    await page.getByTestId("ck-show-data").uncheck();
    await page.getByTestId("ck-show-ci").check();
    expect(await apiCalls(page, "data")).toBe(d1);  // view-only: nothing ran
    await page.getByTestId("ck-fit-method-spline").check();
    await expect(page.getByTestId("ck-fit")).toContainText("spline");
    await page.getByTestId("ck-knots-5").check();
    await expect(page.getByTestId("ck-notes")).toContainText("5 knots");
    await expect.poll(() => apiCalls(page, "data")).toBe(d1 + 2);

    // export through the shared dialog: SVG (panel drawing), PDF (Stata), do-file
    const dir = join(OUT, "chart-export");
    if (existsSync(dir)) rmSync(dir, { recursive: true });
    mkdirSync(dir, { recursive: true });
    for (const fmt of ["svg", "pdf", "do"]) {
      await page.getByTestId("kit-export").click();
      await expect(page.getByTestId("kit-export-dialog")).toBeVisible();
      await page.getByTestId(`export-fmt-${fmt}`).check();
      if (await page.getByTestId("export-type-folder").isVisible()) await page.getByTestId("export-type-folder").click();
      await page.getByTestId("export-dir").fill(dir);
      await page.getByTestId("export-name").fill(`ck_spline`);
      if (fmt === "svg") await shot(page, "export-dialog-en-light");
      await page.getByTestId("export-save").click();
      await expect(page.getByTestId("kit-saved")).toContainText(`ck_spline.${fmt}`, { timeout: 120_000 });
      expect(existsSync(join(dir, `ck_spline.${fmt}`))).toBe(true);
    }
    expect(readFileSync(join(dir, "ck_spline.svg"), "utf-8")).toContain('data-role="band"');
    expect(readFileSync(join(dir, "ck_spline.pdf")).subarray(0, 4).toString()).toBe("%PDF");
    expect(readFileSync(join(dir, "ck_spline.do"), "utf-8")).toContain("mkspline __s");
    await page.context().close();

    // coefficient plot: read-only, sample warning always visible, orientation is a view switch
    r = await mcp.tool("stata_chart", { kind: "point_interval", estimates: ["m1", "m2"], mode: "browser" });
    page = await open(browser, r.sc.browser.url);
    await expect(page.getByTestId("kit-warn-sample_differs")).toBeVisible();
    const d2 = await apiCalls(page, "data");
    await page.getByTestId("ck-orient-v").check();
    await page.getByTestId("ck-show-ci").uncheck();
    expect(await apiCalls(page, "data")).toBe(d2);
    await page.getByTestId("ck-model-m3").check();
    await expect(page.getByTestId("ck-legend")).toContainText("m3");
    await expect.poll(() => apiCalls(page, "data")).toBe(d2 + 1);
    await page.context().close();

    // stale notice: the data changes while a chart is open; Refresh re-runs the recipe
    r = await mcp.tool("stata_chart", { kind: "bar", y: "resilience", over: "industry", mode: "browser" });
    page = await open(browser, r.sc.browser.url);
    await expect(page.getByTestId("kit-stale")).toHaveCount(0);
    const ch = await mcp.tool("stata_run", { code: "quietly replace resilience = resilience + 0.01 if industry == 1" });
    expect(ch.isError, ch.text).toBe(false);
    await expect(page.getByTestId("kit-stale")).toBeVisible({ timeout: 15_000 });
    await shot(page, "stale-en-light");
    await page.getByTestId("kit-refresh").click();
    await expect(page.getByTestId("kit-stale")).toHaveCount(0, { timeout: 30_000 });
    await page.context().close();

    // a big scatter: Stata samples 20,000 points; the label is on the plot and stays visible (also at 360 px)
    const big = await mcp.tool("stata_run", { code: "quietly expand 12" });
    expect(big.isError, big.text).toBe(false);
    for (const [locale, lang, dark] of (SHOTS ? [["en-US", "en", false], ["zh-CN", "zh", true], ["zh-CN", "zh", false]] : [["en-US", "en", false]]) as [string, "en" | "zh", boolean][]) {
      r = await mcp.tool("stata_chart", { kind: "scatter", y: "margin", x: "size", fit: "linear", mode: "browser" });
      expect(r.sc.spec.sampling.shown).toBe(20000);
      page = await open(browser, r.sc.browser.url, { locale, dark });
      await expect(page.getByTestId("ck-sampled")).toBeVisible();
      await expect(page.getByTestId("ck-sampled")).toContainText(lang === "zh" ? "20,000 / 23,040" : "20,000 of 23,040");
      await expect(page.getByTestId("kit-warn-sampled")).toBeVisible();
      await page.getByTestId("ck-show-ci").uncheck();
      await expect(page.getByTestId("ck-sampled")).toBeVisible();
      await page.getByTestId("ck-show-ci").check();
      await shot(page, `scatter-sampled-${lang}-${dark ? "dark" : "light"}`);
      if (lang === "en") {
        await page.setViewportSize({ width: 360, height: 1000 });
        await page.waitForTimeout(300);
        await expect(page.getByTestId("ck-sampled")).toBeVisible();
        await shot(page, "scatter-sampled-en-light-360");
      }
      await page.context().close();
    }
  } finally {
    mcp.close();
  }
});

// a panel re-run keeps the chart (same ECharts instance, no blank frame, no
// jump; only a corner label while Stata works; the controls stay usable); variable buttons keep their order and
// list only measured variables; one variable cannot take two roles; the row-% heatmap says it is rounded.
async function watchCanvas(page: Page) {
  await page.evaluate(() => {
    const w = window as any;
    w.__ck = [];
    const tick = () => {
      const el = document.querySelector('[data-testid=ck-canvas]') as HTMLElement | null;
      const cv = el?.querySelector("canvas") as HTMLCanvasElement | null;
      let ink = 0;
      if (cv && cv.width) { const d = cv.getContext("2d")!.getImageData(0, 0, cv.width, cv.height).data; for (let i = 3; i < d.length; i += 256) if (d[i] > 0) ink++; }
      const up = document.querySelector('[data-testid=ck-updating]');
      const anyDisabled = [...document.querySelectorAll('[data-testid=ck-controls] input[type=radio]')].filter((x) => (x as HTMLInputElement).disabled).length;
      w.__ck.push({ inst: el?.getAttribute("_echarts_instance_") ?? null, ink, top: Math.round(el?.getBoundingClientRect().top ?? -1), on: !!up?.classList.contains("on"), dis: anyDisabled });
      if (!w.__ckStop) requestAnimationFrame(tick);
    };
    tick();
  });
}
async function stopWatch(page: Page) {
  return page.evaluate(() => { (window as any).__ckStop = true; return (window as any).__ck as { inst: string | null; ink: number; top: number; on: boolean; dis: number }[]; });
}
const order = (page: Page, testid: string) =>
  page.locator(`[data-testid=${testid}] input[type=radio]`).evaluateAll((xs) => xs.map((x) => (x as HTMLInputElement).dataset.testid));

test("re-runs keep the chart in place; fixed variable order; no variable in two roles; rounding note (real Stata)", async ({ browser }) => {
  const mcp = new StdioMcp(REPO, join(OUT, "chartkit-27-server.log"));
  try {
    await mcp.init();
    const run = await mcp.tool("stata_run", { code: `${CK_SETUP}
do "${DATA}/ck_b_setup.do"` });
    expect(run.isError, run.text).toBe(false);

    // scatter + quadratic fit (#4): change the fit three times while watching every frame
    let r = await mcp.tool("stata_chart", { kind: "scatter", y: "margin", x: "size", fit: "quadratic", mode: "browser" });
    let page = await open(browser, r.sc.browser.url);
    const disabledBefore = await page.locator("[data-testid=ck-controls] input[type=radio]:disabled").count();
    await watchCanvas(page);
    for (const m of ["spline", "linear", "lowess"]) {
      await page.getByTestId(`ck-fit-method-${m}`).check();
      await expect(page.getByTestId("ck-fit")).toContainText(new RegExp(m, "i"));
    }
    let frames = await stopWatch(page);
    expect(new Set(frames.map((f) => f.inst)).size, "one ECharts instance for the whole session").toBe(1);
    expect(frames[0].inst).not.toBeNull();
    expect(Math.min(...frames.map((f) => f.ink)), "never a blank frame").toBeGreaterThan(20);
    expect(new Set(frames.map((f) => f.top)).size, "the chart never moves").toBe(1);
    expect(frames.some((f) => f.on), "the corner label shows while Stata works").toBe(true);
    expect(Math.max(...frames.map((f) => f.dis)), "controls are not greyed out while Stata works").toBe(disabledBefore);
    await expect(page.getByTestId("ck-updating")).not.toHaveClass(/\bon\b/);
    // x and y cannot be the same variable: the y variable is disabled in the x picker
    await expect(page.getByTestId("ck-x-margin")).toBeDisabled();
    await page.context().close();

    // a B-batch chart with one canvas (row-% heatmap, #15): same instance across a re-run; rounding note
    r = await mcp.tool("stata_chart", { kind: "heatmap", options: { source: "table", rows: "industry", cols: "region", stat: "row_pct" }, mode: "browser" });
    page = await open(browser, r.sc.browser.url);
    await expect(page.getByTestId("ck-heat-rounding")).toContainText("may not add up to exactly 100");
    expect(r.sc.spec.notes.map((n: any) => n.zh).join(" ")).toContain("每行合计可能不是正好 100");
    await watchCanvas(page);
    await page.getByTestId("ck-hstat-col_pct").check();
    await expect(page.getByTestId("kit-title")).toContainText("Column %");
    await expect(page.getByTestId("ck-heat-rounding")).toContainText("a column");
    frames = await stopWatch(page);
    expect(new Set(frames.map((f) => f.inst)).size).toBe(1);
    expect(Math.min(...frames.map((f) => f.ink))).toBeGreaterThan(20);
    await page.context().close();

    // histogram (#5): the variable buttons keep their order; only measured variables are offered
    r = await mcp.tool("stata_chart", { kind: "histogram", y: "size", mode: "browser" });
    page = await open(browser, r.sc.browser.url);
    const o1 = await order(page, "ck-y");
    for (const id of ["firm", "year", "industry", "soe"]) expect(o1).not.toContain(`ck-y-${id}`);
    expect(o1).toContain("ck-y-size");
    const other = o1.find((x) => x !== "ck-y-size")!;
    await page.getByTestId(other).check();
    await expect(page.getByTestId("kit-title")).not.toContainText("size", { timeout: 60_000 });
    expect(await order(page, "ck-y"), "choosing a variable does not move its button").toEqual(o1);
    await expect(page.getByTestId(other)).toBeChecked();
    await page.context().close();

    // bar chart (#6): value picker without ID / group variables; soe as the group is fine, never as the value
    r = await mcp.tool("stata_chart", { kind: "bar", y: "resilience", over: "industry", mode: "browser", options: { ci: true } });
    page = await open(browser, r.sc.browser.url);
    const yb = await order(page, "ck-y");
    for (const id of ["firm", "year", "industry", "soe"]) expect(yb).not.toContain(`ck-y-${id}`);
    const ob = await order(page, "ck-over");
    expect(ob).toContain("ck-over-soe");
    const db = await apiCalls(page, "data");
    await page.getByTestId("ck-over-soe").check();
    await expect.poll(() => apiCalls(page, "data")).toBe(db + 1);
    await expect(page.locator(".app.is-busy")).toHaveCount(0, { timeout: 60_000 });
    await expect(page.getByTestId("kit-error")).toHaveCount(0);
    await expect(page.getByTestId("ck-over-soe")).toBeChecked();
    expect(await order(page, "ck-over")).toEqual(ob);
    await page.context().close();
    // the same request from the model is refused with a plain message (no Stata error)
    const bad = await mcp.tool("stata_chart", { kind: "bar", y: "soe", over: "soe", mode: "browser" });
    expect(bad.isError).toBe(true);
    expect(bad.text).not.toContain("r(198)");
    expect(bad.sc.message_zh).toContain("不能是同一个变量");

    // Table Kit summary: the group buttons keep their order too
    const t = await mcp.tool("stata_table", { kind: "summary", vars: ["size", "lev"], by: "soe", mode: "browser" });
    page = await browser.newContext({ viewport: { width: 760, height: 1000 } }).then((c) => c.newPage());
    await page.goto(t.sc.browser.url);
    await expect(page.getByTestId("tk-by")).toBeVisible({ timeout: 30_000 });
    const tb = await order(page, "tk-by");
    const pickBy = tb.find((x) => x && x !== "tk-by-soe" && x !== "tk-by-")!;
    await page.getByTestId(pickBy).click();
    await expect(page.getByTestId(pickBy)).toBeChecked({ timeout: 60_000 });
    await expect(page.locator(".app.is-busy")).toHaveCount(0, { timeout: 60_000 });
    expect(await order(page, "tk-by")).toEqual(tb);
    await page.context().close();
  } finally {
    mcp.close();
  }
});

// Graph Viewer: a graph drawn by Stata, shown as an <img> (SVG data URL), zoom / drag, switch graphs, export through
// the shared dialog (PNG / SVG / PDF by Stata's graph export). Nothing calls the model; r() is checked in pytest.
test("Graph Viewer: show, zoom, switch and export a Stata graph (real Stata, browser page)", async ({ browser }) => {
  const mcp = new StdioMcp(REPO, join(OUT, "graphview-server.log"));
  try {
    await mcp.init();
    const run = await mcp.tool("stata_run", { code: `${CK_SETUP}
graph drop _all
twoway (scatter margin size, msize(vsmall)) (qfit margin size), name(gv_fit) title("营业利润率与企业规模 Margin vs size")
histogram size, name(gv_hist)` });
    expect(run.isError, run.text).toBe(false);
    const combos: [string, "en" | "zh", boolean][] = SHOTS ? [["en-US", "en", false], ["zh-CN", "zh", true], ["en-US", "en", true], ["zh-CN", "zh", false]] : [["en-US", "en", false]];
    for (const [locale, lang, dark] of combos) {
      const r = await mcp.tool("stata_graph_view", { name: "gv_fit", mode: "browser" });
      expect(r.isError, r.text).toBe(false);
      const ctx = await browser.newContext({ locale, viewport: { width: 760, height: 1000 }, deviceScaleFactor: 2, colorScheme: dark ? "dark" : "light" });
      const page = await ctx.newPage();
      await page.goto(r.sc.browser.url, { timeout: 30_000 });
      await expect(page.getByTestId("gv-img")).toBeVisible({ timeout: 30_000 });
      await expect(page.getByTestId("gv-img")).toHaveAttribute("data-format", "svg");
      expect(await page.locator("svg text").count()).toBe(0);  // the Stata SVG is never put into the page
      await expect(page.getByTestId("kit-title")).toHaveText(lang === "zh" ? "图 gv_fit" : "Graph gv_fit");
      await page.waitForTimeout(300);
      await shot(page, `graphview-${lang}-${dark ? "dark" : "light"}`);
      if (lang === "en" && !dark) {
        const w0 = await page.getByTestId("gv-img").evaluate((e) => (e as HTMLImageElement).getBoundingClientRect().width);
        await page.getByTestId("gv-200").check();
        const w2 = await page.getByTestId("gv-img").evaluate((e) => (e as HTMLImageElement).getBoundingClientRect().width);
        expect(w2).toBeGreaterThan(w0 * 1.5);
        const box = page.getByTestId("gv-box");
        const bb = (await box.boundingBox())!;
        await page.mouse.move(bb.x + bb.width / 2, bb.y + 100);
        await page.mouse.down();
        await page.mouse.move(bb.x + bb.width / 2 - 200, bb.y + 60, { steps: 5 });
        await page.mouse.up();
        expect(await box.evaluate((e) => e.scrollLeft)).toBeGreaterThan(100);
        await page.getByTestId("gv-fit").check();
        // switching graphs re-exports from Stata (kit_data), the model is not involved
        await page.getByTestId("gv-switch-gv_hist").click();
        await expect(page.getByTestId("kit-title")).toHaveText("Graph gv_hist");
        await expect(page.getByTestId("gv-img")).toBeVisible();
        // 360 px: no horizontal page scroll
        await page.setViewportSize({ width: 360, height: 1000 });
        await page.waitForTimeout(300);
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(362);
        await shot(page, "graphview-en-light-360");
        await page.setViewportSize({ width: 760, height: 1000 });
        const dir = join(OUT, "graph-export");
        if (existsSync(dir)) rmSync(dir, { recursive: true });
        mkdirSync(dir, { recursive: true });
        for (const fmt of ["png", "svg", "pdf"]) {
          await page.getByTestId("kit-export").click();
          await expect(page.getByTestId("kit-export-dialog")).toBeVisible();
          await page.getByTestId(`export-fmt-${fmt}`).check();
          if (await page.getByTestId("export-type-folder").isVisible()) await page.getByTestId("export-type-folder").click();
          await page.getByTestId("export-dir").fill(dir);
          await page.getByTestId("export-name").fill("gv_hist");
          if (fmt === "png") await shot(page, "graphview-export-en-light");
          await page.getByTestId("export-save").click();
          await expect(page.getByTestId("kit-saved")).toContainText(`gv_hist.${fmt}`, { timeout: 120_000 });
        }
        expect(readFileSync(join(dir, "gv_hist.png")).subarray(1, 4).toString()).toBe("PNG");
        expect(readFileSync(join(dir, "gv_hist.svg"), "utf-8")).toContain("<svg");
        expect(readFileSync(join(dir, "gv_hist.pdf")).subarray(0, 4).toString()).toBe("%PDF");
      }
      await ctx.close();
    }
    // no graph in memory: a plain message, no error
    await mcp.tool("stata_run", { code: "graph drop _all" });
    const r = await mcp.tool("stata_graph_view", { mode: "browser" });
    expect(r.isError, r.text).toBe(false);
    const ctx = await browser.newContext({ viewport: { width: 760, height: 800 } });
    const page = await ctx.newPage();
    await page.goto(r.sc.browser.url, { timeout: 30_000 });
    await expect(page.getByTestId("gv-none")).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId("kit-export")).toBeDisabled();
    await ctx.close();
  } finally {
    mcp.close();
  }
});

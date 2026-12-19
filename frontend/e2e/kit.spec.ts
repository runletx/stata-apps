// Table Kit e2e + screenshots (real Stata, companion browser page /kit). `npm run e2e:kit`
//   - functional checks: the three table kinds render; view options change only the formatting (no Stata call);
//     recipe options (method / sample / statistics) re-run Stata; paper mode has exactly three rules; the heatmap
//     colours follow the tokens; export writes a .docx through the shared export dialog (typed folder).
//   - KIT_SHOTS=1 also writes the review screenshots docs/img/tk-*.png: 2 modes x light/dark x en/zh, 360 px,
//     correlation table + heatmap (both palettes), summary statistics (plain and grouped).
import { expect, test, type Browser, type Page } from "@playwright/test";
import { mkdirSync, existsSync, rmSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { StdioMcp } from "./stdio";

const REPO = process.env.E2E_REPO ?? resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const DATA = join(REPO, "tests", "data").replace(/\\/g, "/");
const OUT = join(REPO, "frontend", "e2e", "_out");
const IMG = join(REPO, "docs", "img");
const SHOTS = process.env.KIT_SHOTS === "1";
mkdirSync(OUT, { recursive: true });

export const SETUP = `clear all
import delimited using "${DATA}/tk_firms.csv", clear asdouble
do "${DATA}/tk_firms_setup.do"
generate double treat_post = treat * post
label variable treat_post "Treat × Post"
quietly reghdfe resilience treat_post, absorb(firm year) vce(cluster firm)
estimates store baseline
quietly reghdfe resilience treat_post size lev roa, absorb(firm year) vce(cluster firm)
estimates store controls
quietly reghdfe resilience treat_post size lev roa slack, absorb(firm year) vce(cluster firm)
estimates store full`;

async function openKit(browser: Browser, url: string, o: { locale?: string; width?: number; dark?: boolean } = {}) {
  const ctx = await browser.newContext({ locale: o.locale ?? "zh-CN", viewport: { width: o.width ?? 760, height: 1000 },
    deviceScaleFactor: 2, colorScheme: o.dark ? "dark" : "light" });
  const page = await ctx.newPage();
  await page.goto(url, { timeout: 30_000 });
  await expect(page.getByTestId("tk-table")).toBeVisible({ timeout: 30_000 });
  return page;
}
const shot = async (page: Page, name: string) => {
  if (!SHOTS) return;
  mkdirSync(IMG, { recursive: true });
  await page.locator(".chat").screenshot({ path: join(IMG, `tk-${name}.png`) });
};
const cell = (page: Page, key: string, col: number) => page.getByTestId(`cell-${key}-${col}`);

test("Table Kit: regression, correlation, summary (real Stata, browser page)", async ({ browser }) => {
  const mcp = new StdioMcp(REPO, join(OUT, "kit-server.log"));
  try {
    await mcp.init();
    const run = await mcp.tool("stata_run", { code: SETUP });
    expect(run.isError, run.text).toBe(false);

    const equal = await mcp.tool("stata_table", { kind: "correlation", vars: ["firm", "year"], mode: "browser" });
    const equalPage = await openKit(browser, equal.sc.browser.url);
    await expect(equalPage.getByTestId("kit-prov")).toContainText("N = 1,920");
    await equalPage.context().close();

    // ------------------------------------------------------------------ regression ----
    let r = await mcp.tool("stata_table", { kind: "regression", estimates: ["baseline", "controls", "full"],
      model_labels: ["Baseline", "Controls", "Full model"], mode: "browser" });
    expect(r.isError, r.text).toBe(false);
    const spec = r.sc.spec;
    const b1 = spec.rows.find((x: any) => x.key === "treat_post").est.m1;
    for (const [locale, lang] of [["en-US", "en"], ["zh-CN", "zh"]] as const) {
      for (const dark of [false, true]) {
        if (!SHOTS && (lang === "zh" || dark)) continue;
        if (lang !== "en" || dark) r = await mcp.tool("stata_table", { kind: "regression", estimates: ["baseline", "controls", "full"],
          model_labels: ["Baseline", "Controls", "Full model"], mode: "browser" });
        const page = await openKit(browser, r.sc.browser.url, { locale, dark });
        await expect(page.getByTestId("kit-warn-version_unknown")).toHaveCount(0);
        await expect(page.locator("details.hint")).toContainText(lang === "zh" ? "已核对" : "verified");
        // the focus row is the first coefficient; numbers are Stata's, formatted with 3 decimals + stars
        await expect(page.locator("tr.focus").first()).toContainText(lang === "zh" ? "Treat × Post" : "Treat × Post");
        const txt = await cell(page, "treat_post", 1).textContent();
        expect(txt!.replace(/\*+$/, "")).toBe(b1.b.toFixed(3).replace("-", "−"));
        await expect(page.getByTestId("kit-prov")).toContainText("estimates");
        await shot(page, `regression-browse-${lang}-${dark ? "dark" : "light"}`);
        await page.getByTestId("tk-mode-paper").check();
        await expect(page.locator(".tk-sheet.paper")).toBeVisible();
        await shot(page, `regression-paper-${lang}-${dark ? "dark" : "light"}`);
        if (lang === "en" && !dark) {
          // view-only switches: brackets and decimals change the text, never call Stata
          const calls = await page.evaluate(() => performance.getEntriesByType("resource").filter((e) => e.name.includes("/api/kit/data")).length);
          await page.getByTestId("tk-mode-browse").check();
          await page.getByTestId("tk-paren-t").check();
          await expect(cell(page, "treat_post#paren", 1)).toHaveText(`(${b1.stat.toFixed(3)})`);
          await page.getByTestId("tk-dec-2").check();
          await expect(cell(page, "treat_post", 1)).toContainText(b1.b.toFixed(2));
          const calls2 = await page.evaluate(() => performance.getEntriesByType("resource").filter((e) => e.name.includes("/api/kit/data")).length);
          expect(calls2).toBe(calls);
          // paper mode: three rules on the sheet (top of the header, under the header, bottom)
          await page.getByTestId("tk-mode-paper").check();
          const rules = await page.evaluate(() => {
            const t = document.querySelector("table.tk-paper")!;
            const w = (el: Element, side: string) => parseFloat(getComputedStyle(el).getPropertyValue(`border-${side}-width`));
            const head = t.querySelectorAll("thead tr");
            const body = t.querySelectorAll("tbody tr");
            const vertical = [...t.querySelectorAll("th,td")].some((c) => w(c, "left") > 0 || w(c, "right") > 0);
            const inner = [...body].slice(0, -1).some((tr) => [...tr.children].some((c) => w(c, "bottom") > 0));
            return { top: w(head[0].children[0], "top"), mid: w(head[head.length - 1].children[0], "bottom"),
                     bottom: w(body[body.length - 1].children[0], "bottom"), vertical, inner };
          });
          expect(rules.top).toBeGreaterThan(1);
          expect(rules.mid).toBeGreaterThan(0);
          expect(rules.bottom).toBeGreaterThan(1);
          expect(rules.vertical).toBe(false);
          expect(rules.inner).toBe(false);
          await page.getByTestId("tk-more").click();
          await page.getByTestId("tk-audit").click();
          await expect(page.getByTestId("tk-notes")).toContainText("Common N =");
          await expect(page.getByTestId("tk-notes")).toContainText("Clusters by column");
          // export: Word file through the shared dialog (typed folder; the native picker is off in tests)
          const dir = join(OUT, "kit-export");
          if (existsSync(dir)) rmSync(dir, { recursive: true });
          mkdirSync(dir, { recursive: true });
          await page.getByTestId("kit-export").click();
          await expect(page.getByTestId("kit-export-dialog")).toBeVisible();
          await page.getByTestId("export-fmt-docx").check();
          await page.getByTestId("export-also-do").check();
          await expect(page.getByTestId("export-snapshot")).toBeChecked();
          if (await page.getByTestId("export-type-folder").isVisible()) await page.getByTestId("export-type-folder").click();
          await page.getByTestId("export-dir").fill(dir);
          await page.getByTestId("export-name").fill("tk_regression");
          await shot(page, "export-dialog-en-light");
          await page.getByTestId("export-save").click();
          await expect(page.getByTestId("kit-saved")).toContainText("tk_regression.docx");
          expect(existsSync(join(dir, "tk_regression.docx"))).toBe(true);
          expect(existsSync(join(dir, "tk_regression.do"))).toBe(true);
          expect(existsSync(join(dir, "tk_regression_data.dta"))).toBe(true);
        }
        if (lang === "en" && !dark && SHOTS) {
          await page.setViewportSize({ width: 360, height: 1000 });
          await page.getByTestId("tk-mode-browse").check();
          await shot(page, "regression-browse-en-light-360");
          await page.getByTestId("tk-mode-paper").check();
          await shot(page, "regression-paper-en-light-360");
        }
        if (lang === "zh" && !dark && SHOTS) {
          await page.setViewportSize({ width: 360, height: 1000 });
          await page.getByTestId("tk-mode-browse").check();
          await shot(page, "regression-browse-zh-light-360");
        }
        await page.context().close();
      }
    }

    // ----------------------------------------------------------------- correlation ----
    r = await mcp.tool("stata_table", { kind: "correlation", vars: ["resilience", "slack", "size", "lev", "roa", "kz"], mode: "browser" });
    expect(r.isError, r.text).toBe(false);
    for (const [locale, lang] of [["en-US", "en"], ["zh-CN", "zh"]] as const) {
      for (const dark of [false, true]) {
        if (!SHOTS && (lang === "zh" || dark)) continue;
        const rr = await mcp.tool("stata_table", { kind: "correlation", vars: ["resilience", "slack", "size", "lev", "roa", "kz"], mode: "browser" });
        const page = await openKit(browser, rr.sc.browser.url, { locale, dark });
        const tag = `${lang}-${dark ? "dark" : "light"}`;
        await shot(page, `correlation-table-${tag}`);
        await page.getByTestId("tk-mv-heatmap").check();
        await expect(page.getByTestId("heat-legend")).toBeVisible();
        const bg = await page.locator("td.hc").first().evaluate((el) => getComputedStyle(el).backgroundColor);
        expect(bg).not.toBe("rgba(0, 0, 0, 0)");
        await shot(page, `correlation-heatmap-${tag}`);
        await page.getByTestId("tk-mv-table").check();
        await page.getByTestId("tk-mode-paper").check();
        await shot(page, `correlation-paper-${tag}`);
        if (lang === "en" && !dark) {
          // recipe options re-run Stata: Spearman listwise, p-values and N shown
          await page.getByTestId("tk-mode-browse").check();
          await page.getByTestId("tk-method-spearman").click();
          await expect(page.getByTestId("kit-title")).toBeVisible();
          await expect(page.locator(".subtitle")).toContainText("Spearman");
          await page.getByTestId("tk-sample-listwise").click();
          await expect(page.locator(".subtitle")).toContainText("listwise");
          await page.getByTestId("tk-show-p").check();
          await page.getByTestId("tk-show-n").check();
          await page.getByTestId("tk-stars").check();
          await expect(page.getByTestId("tk-notes")).toContainText("Listwise");
          await shot(page, "correlation-spearman-listwise-en-light");
          if (SHOTS) {
            await page.setViewportSize({ width: 360, height: 1000 });
            await page.getByTestId("tk-mv-heatmap").check();
            await shot(page, "correlation-heatmap-en-light-360");
          }
        }
        await page.context().close();
      }
    }

    // --------------------------------------------------------------------- summary ----
    for (const [locale, lang] of [["en-US", "en"], ["zh-CN", "zh"]] as const) {
      for (const dark of [false, true]) {
        if (!SHOTS && (lang === "zh" || dark)) continue;
        const rr = await mcp.tool("stata_table", { kind: "summary", vars: ["resilience", "slack", "size", "lev", "roa", "kz"], mode: "browser" });
        expect(rr.isError, rr.text).toBe(false);
        const page = await openKit(browser, rr.sc.browser.url, { locale, dark });
        const tag = `${lang}-${dark ? "dark" : "light"}`;
        await shot(page, `summary-browse-${tag}`);
        await page.getByTestId("tk-mode-paper").check();
        await shot(page, `summary-paper-${tag}`);
        if (lang === "en" && !dark) {
          await page.getByTestId("tk-mode-browse").check();
          await page.getByTestId("tk-by-soe").click();
          await expect(page.locator("table.tk thead tr").first()).toContainText("Non-SOE");
          await page.getByTestId("tk-mode-paper").check();
          await shot(page, "summary-grouped-paper-en-light");
          if (SHOTS) {
            await page.setViewportSize({ width: 360, height: 1000 });
            await page.getByTestId("tk-mode-browse").check();
            await shot(page, "summary-grouped-browse-en-light-360");
          }
        }
        await page.context().close();
      }
    }
  } finally {
    mcp.close();
  }
});

test("Table Kit: Mock engine (no Stata): recorded tables, banner, view switches, recipe switch", async ({ browser }) => {
  const mcp = new StdioMcp(REPO, join(OUT, "kit-mock-server.log"), { STATA_APPS_ENGINE: "mock", STATA_APPS_MOCK_DELAY_MS: "50" });
  try {
    await mcp.init();
    const r = await mcp.tool("stata_table", { kind: "correlation", vars: ["resilience", "slack", "size", "lev", "roa", "kz"], mode: "browser" });
    expect(r.isError, r.text).toBe(false);
    const page = await openKit(browser, r.sc.browser.url, { locale: "zh-CN" });
    await expect(page.locator(".mock-banner")).toBeVisible();
    await expect(page.getByTestId("kit-warn-mock")).toBeVisible();
    await page.getByTestId("tk-mv-heatmap").check();
    await expect(page.locator("td.hc").first()).toBeVisible();
    await page.getByTestId("tk-mv-table").check();
    await page.getByTestId("tk-method-spearman").click();
    await expect(page.locator(".subtitle")).toContainText("Spearman");
    // a request that was not recorded is refused with a clear message, the table stays
    await page.getByTestId("tk-more").click();
    await page.getByTestId("tk-corr-bonferroni").click({ force: true, timeout: 30_000 });
    await expect(page.getByTestId("kit-error")).toContainText("not recorded");
    await expect(page.getByTestId("tk-table")).toBeVisible();
    await page.context().close();
  } finally {
    mcp.close();
  }
});

test("issued links keep each result in reverse order and on reload", async ({ browser }) => {
  const mcp = new StdioMcp(REPO, join(OUT, "links.log"));
  const ctx = await browser.newContext({locale: "en-US"});
  try {
    await mcp.init();
    await mcp.tool("stata_run", {code: SETUP});
    const results = [];
    for (const [kind, vars] of [["summary", ["size"]], ["summary", ["lev"]], ["correlation", ["size", "lev"]]] as const) {
      const r = await mcp.tool("stata_table", {kind, vars, mode: "browser"});
      expect(r.isError, r.text).toBe(false);
      results.push(r.sc);
    }
    const tabs = [];
    for (const r of results.reverse()) {
      const page = await ctx.newPage();
      await page.goto(r.browser.url);
      tabs.push({page, r});
    }
    for (const {page, r} of tabs) {
      await page.reload();
      expect(new URL(page.url()).searchParams.get("spec_id")).toBe(r.spec.id);
      await expect(page.getByTestId("tk-table")).toBeVisible();
      if (r.spec.recipe === "summary") {
        const response = page.waitForResponse(res => res.url().endsWith("/api/kit/spec"));
        await page.reload();
        expect((await response).request().postDataJSON().spec_id).toBe(r.spec.id);
      }
    }
    const edited = tabs[1].page;
    await edited.getByTestId("tk-by-soe").click();
    await expect(edited.locator("table.tk thead tr").first()).toContainText("Non-SOE");
    expect(new URL(edited.url()).searchParams.get("spec_id")).not.toBe(tabs[1].r.spec.id);
    await edited.reload();
    await expect(edited.locator("table.tk thead tr").first()).toContainText("Non-SOE");
    await tabs[2].page.reload();
    await expect(tabs[2].page.getByTestId("tk-table")).toBeVisible();
    await expect(tabs[2].page.getByTestId("tk-table")).not.toContainText("Non-SOE");
    await tabs[2].page.goto(new URL("/kit?spec_id=evicted", edited.url()).href);
    await expect(tabs[2].page.getByTestId("kit-error")).toContainText("Result expired");
  } finally { await ctx.close(); await mcp.close(); }
});

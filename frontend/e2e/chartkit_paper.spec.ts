// Chart Kit paper mode, e2e with real Stata on the companion browser page /kit.   npm run e2e:chart
//   - every node-and-edge diagram (mediation, gsem / sem path, network) in paper mode shows the pubfig SVG -- a white
//     sheet on a grey desk at the figure's actual size, grayscale only, the paper font -- byte for byte the SVG the
//     export writes; the editing controls fold away and come back in interactive mode;
//   - after the switch the figure is in the viewport (bounding box), also when the page was scrolled to the footer;
//   - the mediation variables fold into one summary line; opened, the four groups are the same pills (font, radius,
//     height, selected state) and no checkbox chips;
//   - the diagram / chart of every kind starts on the first screen (760 x 1000) in interactive mode.
//   - CK_SHOTS=1 also writes docs/img/chartkit-paper-*.png.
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

const VH = 1000;
async function open(browser: Browser, url: string, o: { locale?: string; width?: number; height?: number; dark?: boolean } = {}) {
  const ctx = await browser.newContext({ locale: o.locale ?? "en-US", viewport: { width: o.width ?? 760, height: o.height ?? VH },
    deviceScaleFactor: 2, colorScheme: o.dark ? "dark" : "light" });
  const page = await ctx.newPage();
  await page.goto(url, { timeout: 30_000 });
  await expect(page.getByTestId("ck-canvas").first()).toBeVisible({ timeout: 30_000 });
  await page.waitForTimeout(500);
  return page;
}
const shot = async (page: Page, name: string, full = true) => {
  if (!SHOTS) return;
  mkdirSync(IMG, { recursive: true });
  await page.waitForTimeout(300);
  if (full) await page.locator(".chat").screenshot({ path: join(IMG, `chartkit-paper-${name}.png`) });
  else await page.screenshot({ path: join(IMG, `chartkit-paper-${name}.png`) });   // what a user sees on the first screen
};
const apiCalls = (page: Page, op: string) =>
  page.evaluate((o) => performance.getEntriesByType("resource").filter((e) => e.name.includes(`/api/kit/${o}`)).length, op);
const previewSvg = (page: Page) => page.getByTestId("ck-paper-img").evaluate((img) => decodeURIComponent((img as HTMLImageElement).src.split(",").slice(1).join(",")));

async function exportSvg(page: Page, dir: string, name: string): Promise<string> {
  await page.getByTestId("kit-export").click();
  await expect(page.getByTestId("kit-export-dialog")).toBeVisible();
  await page.getByTestId("export-fmt-svg").check();
  if (await page.getByTestId("export-type-folder").isVisible()) await page.getByTestId("export-type-folder").click();
  await page.getByTestId("export-dir").fill(dir);
  await page.getByTestId("export-name").fill(name);
  await page.getByTestId("export-save").click();
  await expect(page.getByTestId("kit-saved")).toContainText(`${name}.svg`, { timeout: 60_000 });
  const svg = readFileSync(join(dir, `${name}.svg`), "utf-8");
  return svg;
}

/** Visible part of an element in the viewport: [top, fraction of its height visible]. */
const inView = (page: Page, testid: string) => page.getByTestId(testid).first().evaluate((el) => {
  const r = el.getBoundingClientRect();
  const vis = Math.max(0, Math.min(r.bottom, window.innerHeight) - Math.max(r.top, 0));
  return { top: Math.round(r.top), bottom: Math.round(r.bottom), frac: vis / Math.min(r.height, window.innerHeight) };
});

const DIAGRAMS: [string, Record<string, unknown>][] = [
  ["mediation", { kind: "mediation", y: "perf", x: "size", options: { mediators: ["dig", "inno"] } }],
  ["path-gsem", { kind: "path", estimates: "gsem1" }],
  ["path-sem", { kind: "path", estimates: "sem1" }],
  ["network", { kind: "network", options: { from: "ego", to: "alter", weight: "tie" } }],
];

// the kinds with the most controls plus the ones checked in the layout review
const FIRST_SCREEN: [string, Record<string, unknown>][] = [
  ...DIAGRAMS,
  ["line", { kind: "line", y: "margin", x: "size", fit: "quadratic" }],
  ["scatter", { kind: "scatter", y: "margin", x: "size", fit: "spline" }],
  ["facet", { kind: "facet", y: "margin", x: "size", fit: "quadratic", options: { of: "scatter", by: "region" } }],
  ["heatmap", { kind: "heatmap", options: { source: "table", rows: "industry", cols: "region", stat: "row_pct" } }],
  ["box", { kind: "box", y: "size", over: "industry" }],
  ["km", { kind: "step", over: "soe", options: { source: "km" } }],
  ["density", { kind: "density", y: "size", over: "soe" }],
  ["histogram", { kind: "histogram", y: "size", options: { normal: true } }],
  ["bar", { kind: "bar", y: "resilience", over: "industry", options: { ci: true } }],
];

test("paper mode of diagrams, figure in view, folded mediation controls, uniform pickers (real Stata)", async ({ browser }) => {
  test.setTimeout(900_000);
  const mcp = new StdioMcp(REPO, join(OUT, "chartkit-paper-server.log"));
  try {
    await mcp.init();
    const run = await mcp.tool("stata_run", { code: SETUP });
    expect(run.isError, run.text).toBe(false);
    const chart = async (args: Record<string, unknown>) => {
      const r = await mcp.tool("stata_chart", { ...args, mode: "browser" });
      expect(r.isError, r.text).toBe(false);
      return r;
    };

    // ------------------------------------------- first screen: the chart starts in view ----
    const tops: Record<string, number> = {};
    for (const [name, args] of FIRST_SCREEN) {
      const r = await chart(args);
      const page = await open(browser, r.sc.browser.url);
      const v = await inView(page, "ck-canvas");
      tops[name] = v.top;
      expect(v.top, `${name}: the chart starts on the first screen`).toBeLessThan(VH * 0.6);
      expect(v.bottom, `${name}: the whole chart is on the first screen`).toBeLessThanOrEqual(VH);
      await page.context().close();
    }
    console.log("first-screen canvas tops (760 x 1000):", JSON.stringify(tops));

    // ---------------------------------------- mediation: one summary line, uniform pickers ----
    for (const [locale, lang, dark] of [["zh-CN", "zh", false], ["en-US", "en", true]] as [string, string, boolean][]) {
      const r = await chart(DIAGRAMS[0][1]);
      const page = await open(browser, r.sc.browser.url, { locale, dark });
      await expect(page.getByTestId("ck-med-line")).toContainText("size → dig, inno → perf");
      await expect(page.getByTestId("ck-med-line")).toContainText(lang === "zh" ? "控制 0 个" : "0 controls");
      await expect(page.getByTestId("ck-med-mediators")).toHaveCount(0);
      const folded = await page.getByTestId("ck-controls").evaluate((e) => e.getBoundingClientRect().height);
      expect(folded, "folded controls: summary + level + interval switch").toBeLessThan(170);
      if (lang === "zh" && !dark) await shot(page, "mediation-browse-zh-light", false);
      await page.getByTestId("ck-med-edit").click();
      await expect(page.getByTestId("ck-med-edit")).toHaveAttribute("aria-expanded", "true");
      for (const t of ["ck-x", "ck-med-mediators", "ck-y", "ck-med-controls"]) await expect(page.getByTestId(t)).toBeVisible();
      // style snapshot: every pill in the four groups looks the same (font, size, radius); selected = the same accent
      const styles = await page.evaluate(() => {
        const out: Record<string, { font: string[]; radius: string[]; height: string[]; size: string[]; on: string[]; chips: number }> = {};
        for (const t of ["ck-x", "ck-med-mediators", "ck-y", "ck-med-controls"]) {
          const g = document.querySelector(`[data-testid=${t}]`)!;
          const spans = [...g.querySelectorAll(".choice-item > span")] as HTMLElement[];
          const cs = spans.map((s) => getComputedStyle(s));
          const on = spans.filter((s) => (s.previousElementSibling as HTMLInputElement).checked).map((s) => { const c = getComputedStyle(s); return `${c.backgroundColor}|${c.borderTopColor}|${c.fontWeight}`; });
          out[t] = { font: [...new Set(cs.map((c) => c.fontFamily))], radius: [...new Set(cs.map((c) => c.borderTopLeftRadius))],
            height: [...new Set(cs.map((c) => c.height))], size: [...new Set(cs.map((c) => c.fontSize))], on: [...new Set(on)],
            chips: g.querySelectorAll(".chip, .mono").length };
        }
        return out;
      });
      const ref = styles["ck-x"];
      for (const [t, s] of Object.entries(styles)) {
        expect(s.chips, `${t}: no checkbox chips / monospace`).toBe(0);
        expect(s.font.length, t).toBe(1);
        expect(s.radius.length, t).toBe(1);
        expect({ font: s.font, radius: s.radius, height: s.height, size: s.size }, `${t} looks like the independent-variable pills`)
          .toEqual({ font: ref.font, radius: ref.radius, height: ref.height, size: ref.size });
        if (t !== "ck-med-controls") expect(s.on, `${t}: selected state`).toEqual(ref.on);
      }
      expect(await page.locator("[data-testid=ck-controls] .chip").count()).toBe(0);
      expect(await page.locator("[data-testid=ck-controls] input[type=checkbox]:not(.switch)").evaluateAll((xs) => xs.every((x) => getComputedStyle(x).opacity === "0"))).toBe(true);
      if (lang === "zh" && !dark) await shot(page, "mediation-edit-zh-light");
      // a re-fit from the opened pickers keeps them open and updates the summary
      const d0 = await apiCalls(page, "data");
      await page.getByTestId("ck-controls-lev").check();
      await expect.poll(() => apiCalls(page, "data")).toBe(d0 + 1);
      await expect(page.locator(".app.is-busy")).toHaveCount(0, { timeout: 120_000 });
      await expect(page.getByTestId("ck-med-line")).toContainText(lang === "zh" ? "控制 1 个: lev" : "1 control: lev");
      await expect(page.getByTestId("ck-controls-lev")).toBeChecked();
      await page.getByTestId("ck-med-edit").click();
      await expect(page.getByTestId("ck-med-controls")).toHaveCount(0);
      await page.context().close();
    }

    // ------------------------ paper mode of every diagram = exported pubfig SVG, in view ----
    const dir = join(OUT, "chartkit-paper-paper");
    if (existsSync(dir)) rmSync(dir, { recursive: true });
    mkdirSync(dir, { recursive: true });
    for (const [name, args] of DIAGRAMS) {
      const r = await chart(args);
      const page = await open(browser, r.sc.browser.url, { locale: name === "mediation" ? "zh-CN" : "en-US" });
      const d = await apiCalls(page, "data");
      await page.getByTestId("ck-mode-paper").check();
      await expect(page.getByTestId("ck-paper-img")).toBeVisible();
      // the editing controls fold away; mode, width and export stay
      await expect(page.getByTestId("ck-controls")).toHaveCount(0);
      for (const t of ["ck-mode", "ck-psize", "kit-export"]) await expect(page.getByTestId(t)).toBeVisible();
      await expect(page.getByTestId("ck-canvas")).toHaveCount(0);     // no ECharts (no interaction) in paper mode
      const v = await inView(page, "ck-paper-desk");
      expect(v.top, `${name}: paper sheet starts in view`).toBeGreaterThanOrEqual(0);
      expect(v.frac, `${name}: paper sheet visible`).toBeGreaterThan(0.6);
      if (name === "mediation") await shot(page, "mediation-paper-zh-light", false);
      for (const size of ["single", "double"] as const) {
        await page.getByTestId(`ck-psize-${size}`).check();
        const svg = await previewSvg(page);
        expect(svg.startsWith("<svg"), name).toBe(true);
        // pubfig: black / white / grays only, the paper font, sized in inches
        const cols = [...new Set([...svg.matchAll(/#([0-9a-f]{6})\b/gi)].map((m) => m[1].toLowerCase()))];
        for (const c of cols) expect(c.slice(0, 2) === c.slice(2, 4) && c.slice(2, 4) === c.slice(4, 6), `${name}: grayscale #${c}`).toBe(true);
        expect(svg).toMatch(/font-family="[^"]+"/);
        const wIn = Number(/width="([\d.]+)in"/.exec(svg)![1]);
        expect(wIn).toBe(size === "single" ? 3.5 : 7);
        // shown at its actual size (1 in = 96 CSS px) unless the card is narrower; on a white sheet with a grey desk
        const sheet = await page.locator(".ck-paper-sheet").evaluate((e) => ({ w: e.getBoundingClientRect().width, bg: getComputedStyle(e).backgroundColor,
          desk: getComputedStyle(e.parentElement!).backgroundColor, card: e.parentElement!.clientWidth }));
        expect(sheet.bg).toBe("rgb(255, 255, 255)");
        expect(sheet.desk).not.toBe("rgb(255, 255, 255)");
        expect(Math.abs(sheet.w - Math.min(wIn * 96, sheet.card - 32)), `${name} ${size}: actual size`).toBeLessThan(2);
        await expect(page.getByTestId("ck-paper-tag")).toContainText(size === "single" ? (name === "mediation" ? "单栏" : "single column") : (name === "mediation" ? "双栏" : "double column"));
        await expect(page.getByTestId("ck-paper-tag")).not.toContainText(/黑白|白纸|black and white/);   // size only
        expect(await exportSvg(page, dir, `${name}-${size}`), `${name}: preview = exported SVG (${size})`).toBe(svg);
      }
      await page.getByTestId("ck-psize-single").check();
      expect(await apiCalls(page, "data"), "switching to the paper figure does not call Stata").toBe(d);
      // back to interactive: the controls come back, the chart is in view
      await page.getByTestId("ck-mode-browse").check();
      await expect(page.getByTestId("ck-controls")).toBeVisible();
      await expect(page.getByTestId("ck-canvas").first()).toBeVisible();
      const b = await inView(page, "ck-canvas");
      expect(b.frac, `${name}: interactive chart visible after switching back`).toBeGreaterThan(0.5);
      await page.context().close();
    }

    // ------------------------ switching from far down the page brings the figure into view ----
    {
      const r = await chart(DIAGRAMS[0][1]);
      const page = await open(browser, r.sc.browser.url, { locale: "zh-CN", height: 560 });
      await page.getByTestId("ck-med-edit").click();
      await page.getByTestId("ck-notes").locator("summary").click();
      await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
      await page.getByTestId("ck-mode-paper").check();
      await page.waitForTimeout(200);
      const v = await inView(page, "ck-paper-desk");
      expect(v.top).toBeGreaterThanOrEqual(0);
      expect(v.frac, "paper sheet visible after switching from the bottom of the page").toBeGreaterThan(0.6);
      await page.getByTestId("ck-mode-browse").check();
      await page.waitForTimeout(200);
      const b = await inView(page, "ck-canvas");
      expect(b.frac, "chart visible after switching back").toBeGreaterThan(0.5);
      await page.context().close();
    }

    // ------------------------ comparison screenshots (interactive / paper), dark paper stays white ----
    {
      const r = await chart(DIAGRAMS[1][1]);
      const page = await open(browser, r.sc.browser.url, { locale: "zh-CN", dark: true });
      await page.getByTestId("ck-mode-paper").check();
      expect(await page.locator(".ck-paper-sheet").evaluate((e) => getComputedStyle(e).backgroundColor)).toBe("rgb(255, 255, 255)");
      await shot(page, "path-gsem-paper-zh-dark", false);
      await page.context().close();
    }
  } finally {
    mcp.close();
  }
});

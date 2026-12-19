// End-to-end: `stata-apps demo` (Mock engine, no Stata) in the browser. Runs in CI.
import { expect, test, type Page } from "@playwright/test";
import { spawn, type ChildProcess } from "node:child_process";
import { createWriteStream, mkdirSync, readFileSync, rmSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { lab, settled } from "./labkit";
import { repoPython } from "./stdio";

const REPO = process.env.E2E_REPO ?? resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const OUT = join(REPO, "frontend", "e2e", "_out");
// screenshots refresh the docs only on request (E2E_DOC_IMAGES=1), so regression runs leave the tree clean
const IMG = process.env.E2E_DOC_IMAGES === "1" ? join(REPO, "docs", "img") : join(REPO, "frontend", "e2e", "_out", "img");
mkdirSync(OUT, { recursive: true });
mkdirSync(IMG, { recursive: true });
const MOCK_TEXT = "模拟数据 / Mock，不是真实 Stata 结果";

let demo: ChildProcess;
let out = "";
const links: string[] = [];

async function nextLink(): Promise<string> {
  const n = links.length;
  if (n > 0) demo.stdin!.write("\n"); // Enter: the demo prints a new single-use link
  await expect.poll(() => links.length, { timeout: 30_000 }).toBeGreaterThan(n);
  return links[n];
}

// user preferences (C3.1): a fresh test file, never the real one
const PREFS = join(OUT, "prefs-mock.json");
// export dialog: "Browse…" answers this folder instead of showing the native folder window
const EXPORT_DIR = join(OUT, "export-mock");

test.beforeAll(async () => {
  rmSync(PREFS, { force: true });
  rmSync(EXPORT_DIR, { recursive: true, force: true });
  mkdirSync(EXPORT_DIR, { recursive: true });
  demo = spawn(repoPython(REPO), ["-m", "stata_apps", "demo"], {
    cwd: REPO, stdio: ["pipe", "pipe", "pipe"], windowsHide: true,
    env: { ...process.env, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8", STATA_APPS_MOCK_DELAY_MS: "120", STATA_APPS_PREFS_FILE: PREFS,
           STATA_APPS_PICKER: `fake:${EXPORT_DIR}` },
  });
  demo.stderr!.pipe(createWriteStream(join(OUT, "mock-demo-stderr.log")));
  demo.stdout!.setEncoding("utf8");
  demo.stdout!.on("data", (d: string) => {
    out += d;
    for (const m of d.matchAll(/http:\/\/127\.0\.0\.1:\d+\/lab\?t=[A-Za-z0-9_-]+/g)) links.push(m[0]);
  });
});

test.afterAll(() => {
  if (demo?.exitCode == null) {
    if (process.platform === "win32") spawn("taskkill", ["/F", "/T", "/PID", String(demo.pid)], { stdio: "ignore" });
    else demo.kill();
  }
});

async function mockBannerAlwaysVisible(page: Page) {
  const b = page.getByTestId("mock-banner");
  await expect(b).toBeVisible();
  await expect(b).toContainText(MOCK_TEXT);
}

test("demo: Mock workbench, always-visible notice, same panel, recorded real numbers", async ({ page }) => {
  const url = await nextLink();
  expect(out).toContain(MOCK_TEXT);
  await page.goto(url);
  await expect(page).toHaveURL(/\/lab$/);
  await expect(page).toHaveTitle(/\[Mock\]/);
  await mockBannerAlwaysVisible(page);
  const f = page.mainFrame();
  let s = await settled(f, []);
  expect(s.cfg.engine).toBe("mock");
  expect(s.shown.N).toBe(3388); // same as real Stata on es_main.csv (recorded)
  await expect(page.getByTestId("mock-banner")).toContainText("tests/data/es_main.csv");

  // same interactions as the real panel
  await page.getByTestId("ctl-x").check();
  s = await settled(f, ["x"], 2);
  expect(s.shown.N).toBe(3161);
  // quick clicks: debounced into one request, Latest-Wins
  const before = (await lab(f)).calls.submit ?? 0;
  for (let i = 0; i < 5; i++) await page.getByTestId("ctl-z").click();
  s = await settled(f, ["x", "z"]);
  expect(s.shown.N).toBe(3034);
  expect(((await lab(f)).calls.submit ?? 0) - before).toBe(1);

  // banner stays on screen while scrolling (sticky)
  await page.mouse.wheel(0, 2000);
  await page.waitForTimeout(300);
  const box = await page.getByTestId("mock-banner").boundingBox();
  expect(box && box.y).toBe(0);
  await page.mouse.wheel(0, -2000);

  // baseline + fixed sample (recorded combinations of control sets)
  await page.getByTestId("ctl-z").uncheck();
  await settled(f, ["x"]);
  await page.getByTestId("pin").click();
  await expect(page.getByTestId("baseline-info")).toBeVisible();
  await page.getByTestId("ctl-z").check();
  await settled(f, ["x", "z"]);
  await expect(page.getByTestId("sample-change")).toContainText("和基准相比样本变了：多 0 个、少 127 个观测");
  await page.getByTestId("sm-fixed").check();
  await expect(page.getByTestId("fixed-info")).toContainText("固定样本已实现：共同样本 N = 3034", { timeout: 30_000 });
  await page.screenshot({ path: join(IMG, "mock-demo.png") });
  // do-file export works in demo mode too (real Stata code; the data must be loaded by hand)
  await page.getByTestId("copy-do").click();
  await expect(page.getByTestId("do-code")).toHaveValue(/请在此加载你的数据/, { timeout: 30_000 });
  await expect(page.getByTestId("do-code")).toHaveValue(/forvalues es_it/);

  // demo mode offers only recorded specifications: no base other than -1, no unrecorded window values
  await page.getByTestId("sm-dynamic").check();
  await settled(f, ["x", "z"]);
  await expect(page.getByTestId("mock-grid-note")).toContainText("演示模式只录制了部分规格");
  await expect(page.locator('[data-testid=base] option[value="-3"]')).toBeDisabled();
  await expect(page.locator('[data-testid=lead-min] option[value="-4"]')).toHaveCount(0);
  await expect(page.locator('[data-testid=cluster] option[value="state"]')).toBeEnabled();

  // still landing off the grid (history restore of a fixed-sample entry after pinning another baseline):
  // a neutral one-line notice with a way back, never a red error and never a made-up number
  await page.getByTestId("lead-min").selectOption("-3");
  await expect.poll(async () => (await lab(f)).shown?.spec.lead_min, { timeout: 30_000 }).toBe(-3);
  await page.getByTestId("pin").click();
  await expect(page.getByTestId("baseline-info")).toContainText("-3..5");
  await page.locator("details.history").evaluate((d) => { (d as HTMLDetailsElement).open = true; });
  await page.getByTestId("history").locator("li", { hasText: "[固定样本]" }).first().getByRole("button", { name: "恢复" })
    .click({ timeout: 10_000 });
  const nr = page.getByTestId("banner-not-recorded");
  await expect(nr).toContainText("演示模式没有录制这个组合", { timeout: 30_000 });
  await expect(page.getByTestId("banner-error")).toHaveCount(0);
  await page.screenshot({ path: join(IMG, "mock-not-recorded.png") });
  await page.getByTestId("to-recorded").click();
  s = await settled(f, ["x", "z"]);
  await expect(nr).toHaveCount(0);
  expect(s.spec).toMatchObject({ lead_min: -5, lag_max: 5, sampleMode: "dynamic" });
  await mockBannerAlwaysVisible(page);

  // re-mount (reload): the panel restores its last spec
  await page.reload();
  s = await settled(f, ["x", "z"]);
  expect(s.restored).not.toBeNull();
  await mockBannerAlwaysVisible(page);

  // preset datasets: known true effects
  await page.getByTestId("mock-dataset").selectOption("dgp");
  await expect.poll(async () => (await lab(f)).cfg?.N, { timeout: 30_000 }).toBe(18000);
  s = await settled(f, []);
  const pts = s.points as { rel_time: number; coef: number }[];
  const at = (k: number) => pts.find((p) => p.rel_time === k)!.coef;
  // DGP: effect 1.0 at rel 0, 1.4 at rel 2 — the recorded TWFE estimates are close to the truth
  expect(Math.abs(at(0) - 1.0)).toBeLessThan(0.15);
  expect(Math.abs(at(2) - 1.4)).toBeLessThan(0.15);
  await mockBannerAlwaysVisible(page);

  // the paper figure works without Stata as SVG / PNG; PDF needs real Stata, so it is not offered
  await page.getByTestId("fig-toggle").click();
  await expect(page.getByTestId("fig-save-pdf")).toBeDisabled();
  await expect(page.getByTestId("fig-pdf-mock-note")).toContainText("演示模式没有运行 Stata");
  const ev = page.waitForEvent("download");
  await page.getByTestId("fig-dl-svg").click();
  const svgFile = join(OUT, "mock-fig.svg");
  await (await ev).saveAs(svgFile);
  expect(readFileSync(svgFile, "utf8")).toMatch(/^<svg [^>]*width="3.5in" height="2.5in"/);
  await page.getByTestId("fig-toggle").click();

  // no never-treated units: identified only by binning at the default window; under-identified when widened
  await page.getByTestId("mock-dataset").selectOption("no_never");
  await expect.poll(async () => (await lab(f)).cfg?.N, { timeout: 30_000 }).toBe(1800);
  await settled(f, []);
  await expect(page.locator("[data-code=NO_NEVER_TREATED]")).toBeVisible();
  await page.getByTestId("lead-min").selectOption("-9");
  await page.getByTestId("lag-max").selectOption("8");
  await expect(page.getByTestId("underidentified")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("es-chart")).toHaveCount(0);
  await mockBannerAlwaysVisible(page);
});

// ---------------------------------------------------------------- every option the panel offers ----
type Move = { id: string; kind: "check" | "select" | "radio"; value?: string; patch: Record<string, unknown> };

const keyOf = (sp: any) => JSON.stringify([[...sp.controls].sort(), [...sp.absorb].sort(), [...sp.cluster].sort(),
  sp.lead_min, sp.lag_max, sp.base, sp.endpoints, sp.sampleMode]);

/** All enabled options of the spec controls (read from the page), with the spec change each one makes. */
const enabledMoves = (page: Page) => page.evaluate((): Move[] => {
  const s = (window as any).__esLab.spec;
  const tog = (l: string[], v: string) => (l.includes(v) ? l.filter((x) => x !== v) : [...l, v]);
  const out: Move[] = [];
  document.querySelectorAll<HTMLInputElement>('input[data-testid^="ctl-"], input[data-testid^="fe-"]').forEach((el) => {
    if (el.disabled) return;
    const id = el.dataset.testid!, v = id.slice(id.indexOf("-") + 1);
    out.push({ id, kind: "check", patch: id.startsWith("ctl-") ? { controls: tog(s.controls, v) } : { absorb: tog(s.absorb, v) } });
  });
  const field: Record<string, string> = { cluster: "cluster", "lead-min": "lead_min", "lag-max": "lag_max", base: "base" };
  for (const [id, f] of Object.entries(field)) {
    document.querySelectorAll<HTMLOptionElement>(`[data-testid="${id}"] option`).forEach((o) => {
      const cur = f === "cluster" ? s.cluster[0] : String(s[f]);
      if (o.disabled || o.value === cur) return;
      out.push({ id, kind: "select", value: o.value, patch: { [f]: f === "cluster" ? [o.value] : Number(o.value) } });
    });
  }
  for (const ep of ["bin", "trim"]) {
    const el = document.querySelector<HTMLInputElement>(`[data-testid="ep-${ep}"]`)!;
    if (!el.disabled && !el.checked) out.push({ id: `ep-${ep}`, kind: "radio", patch: { endpoints: ep } });
  }
  return out;
});

async function apply(page: Page, m: Move) {
  const el = page.getByTestId(m.id);
  if (m.kind === "select") await el.selectOption(m.value!);
  else await el.click();
}

/** Wait for an accepted result of exactly this spec; any error (incl. "not recorded") fails at once. */
async function reach(page: Page, want: string) {
  await expect.poll(async () => {
    const r = await page.evaluate(() => {
      const l = (window as any).__esLab;
      return { shown: l.shown?.spec ?? null, spec: l.spec, pending: l.pending,
               errors: l.outcomes.filter((o: any) => o.type === "error" || o.type === "session_reset") };
    });
    if (r.errors.length) throw new Error(`not recorded / error: ${JSON.stringify(r.errors)} at ${want}`);
    return r.pending == null && !!r.shown && keyOf({ ...r.shown, sampleMode: r.spec.sampleMode }) === want && keyOf(r.spec) === want;
  }, { timeout: 30_000, intervals: [60] }).toBe(true);
}

/** Depth-first walk over every spec the panel lets the user click to; each one is really estimated. */
async function walk(page: Page): Promise<{ states: number; edges: number }> {
  const start = (await lab(page.mainFrame())).spec;
  const seen = new Set([keyOf(start)]);
  let edges = 0;
  async function dfs(here: any) {
    for (const m of await enabledMoves(page)) {
      edges++;
      const target = { ...here, ...m.patch };
      if (seen.has(keyOf(target))) continue;
      seen.add(keyOf(target));
      await apply(page, m);
      await reach(page, keyOf(target));
      await dfs(target);
      // back to `here` through the reverse of the same option (enabled: `here` is recorded)
      if (m.kind === "check") await apply(page, m);
      else if (m.kind === "radio") await page.getByTestId(`ep-${here.endpoints}`).click();
      else {
        const f = Object.keys(m.patch)[0];
        await page.getByTestId(m.id).selectOption(f === "cluster" ? here.cluster[0] : String(here[f]));
      }
      await reach(page, keyOf(here));
    }
  }
  await dfs(start);
  await expect(page.getByTestId("banner-not-recorded")).toHaveCount(0);
  await expect(page.getByTestId("banner-error")).toHaveCount(0);
  return { states: seen.size, edges };
}

test("demo: every option the panel offers is recorded (no \"not recorded\" by clicking)", async ({ page }) => {
  const url = await nextLink();
  await page.goto(url);
  const f = page.mainFrame();
  for (const [ds, N] of [["main", 3390], ["dgp", 18000], ["no_never", 1800]] as const) {
    await page.getByTestId("mock-dataset").selectOption(ds); // the demo session keeps the dataset of the previous test
    await expect.poll(async () => (await lab(f)).cfg?.N, { timeout: 30_000 }).toBe(N);
    await expect.poll(async () => (await lab(f)).cfg?.n_recorded ?? 0, { timeout: 30_000 }).toBeGreaterThan(0);
    await page.waitForTimeout(300);
    const s0 = await settled(f, []);
    const { states, edges } = await walk(page);
    // every recorded spec is reachable by clicking, and nothing else is
    expect(states, `${ds}: ${edges} options checked`).toBe(s0.cfg.n_recorded);
    console.log(`[mock walk] ${ds}: ${states} specs reached, ${edges} enabled options checked`);
    // fixed sample: every control set the panel offers against the pinned default baseline
    const def = (await lab(f)).spec; // the walk ends where it started: the defaults
    await page.getByTestId("pin").click();
    await expect(page.getByTestId("baseline-info")).toBeVisible();
    await page.getByTestId("sm-fixed").check();
    await reach(page, keyOf({ ...def, sampleMode: "fixed" }));
    const fx = await walk(page);
    console.log(`[mock walk] ${ds} fixed sample: ${fx.states} specs reached, ${fx.edges} enabled options checked`);
    expect(fx.states).toBeGreaterThan(1);
    await page.getByTestId("sm-dynamic").check();
  }
});

test("demo: links are single-use; a second browser gets its own session", async ({ browser }) => {
  const url = await nextLink();
  const a = await browser.newContext();
  const pa = await a.newPage();
  await pa.goto(url);
  await mockBannerAlwaysVisible(pa);
  const b = await browser.newContext();
  const pb = await b.newPage();
  const r = await pb.goto(url);
  expect(r!.status()).toBe(403);
  const url2 = await nextLink();
  await pb.goto(url2);
  await mockBannerAlwaysVisible(pb);
  await a.close();
  await b.close();
});

// ---------------------------------------------------------------------------- preferences
const h1 = (p: Page) => p.locator("h1").first();
async function chooseLang(p: Page, opt: "auto" | "en" | "zh") {
  await p.getByTestId("lang").click();
  await expect(p.getByRole("menu")).toBeVisible();
  await p.getByTestId(`lang-${opt}`).click();
}
/** Elements that stick out to the right of the viewport (empty = no horizontal page scroll). */
const overflowing = (p: Page) => p.evaluate(() => {
  const w = window.innerWidth;
  const out: string[] = [];
  for (const el of Array.from(document.querySelectorAll("body *"))) {
    const r = el.getBoundingClientRect();
    // inside a horizontal scroller (e.g. the coefficient table) is fine: only the page must not scroll
    let sc = el.parentElement, inScroller = false;
    for (; sc && sc !== document.body; sc = sc.parentElement) if (/(auto|scroll|hidden)/.test(getComputedStyle(sc).overflowX)) { inScroller = true; break; }
    if (r.width > 0 && r.right > w + 0.5 && !inScroller && !el.closest(".chart, canvas, svg"))
      out.push(`${el.tagName.toLowerCase()}.${(el as HTMLElement).className} < ${el.parentElement?.className} "${(el.textContent ?? "").slice(0, 30)}"`.slice(0, 140) + ` right=${Math.round(r.right)}`);
  }
  if (document.documentElement.scrollWidth > w) out.unshift(`scrollWidth=${document.documentElement.scrollWidth}`);
  return out.slice(0, 12);
});

test("C3.1: manual language (Auto / English / 简体中文) wins, is saved by the backend, never re-runs Stata", async ({ browser }) => {
  // panel 1 (workbench, zh-CN browser): Auto = Chinese
  const ctx1 = await browser.newContext({ locale: "zh-CN", viewport: { width: 1280, height: 1000 } });
  const page = await ctx1.newPage();
  await page.goto(await nextLink());
  const f = page.mainFrame();
  await expect.poll(async () => !!(await lab(f)).shown && (await lab(f)).pending == null, { timeout: 30_000 }).toBe(true);
  await expect(h1(page)).toHaveText("事件研究");
  // earlier tests in this demo session may leave a fixed-sample spec (no Pin there): back to the dynamic sample
  if (await page.getByTestId("sm-fixed").isChecked()) {
    await page.getByTestId("sm-dynamic").check();
    await expect.poll(async () => { const l = await lab(f); return !!l.shown && l.pending == null && l.spec.sampleMode === "dynamic"; },
      { timeout: 30_000 }).toBe(true);
  }
  await expect(page.getByTestId("pin")).toBeEnabled({ timeout: 30_000 });
  await page.getByTestId("pin").click();
  await expect(page.getByTestId("baseline-info")).toBeVisible();
  await page.waitForTimeout(800);
  const c0 = (await lab(f)).calls;
  const acc0 = (await lab(f)).accepted.length;

  // the menu offers exactly three options; the manual choice wins over the browser language
  await page.getByTestId("lang").click();
  await expect(page.getByRole("menuitemradio")).toHaveCount(3);
  await expect(page.getByTestId("lang-auto")).toHaveAttribute("aria-checked", "true");
  await page.screenshot({ path: join(IMG, "stageC31-language-menu.png") });
  await page.keyboard.press("Escape");
  await chooseLang(page, "en");
  await expect(h1(page)).toHaveText("Event study");
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  await expect(page.getByTestId("facts")).toContainText("Pre-trend p");
  await chooseLang(page, "zh");
  await expect(h1(page)).toHaveText("事件研究");
  await chooseLang(page, "auto");
  await expect(h1(page)).toHaveText("事件研究");

  // paper-figure language is its own setting: pick 中文 there, then English for the interface
  await page.getByTestId("fig-toggle").click();
  await page.getByTestId("fig-lang-zh").check();
  await chooseLang(page, "en");
  await expect(h1(page)).toHaveText("Event study");
  await expect(page.getByTestId("fig-lang-zh")).toBeChecked();
  await page.waitForTimeout(1000);

  // switching re-renders only: no submit / job / figure request, no new result
  const c1 = (await lab(f)).calls;
  for (const op of ["submit", "submit_fixed", "job", "figure", "critical_value", "export", "baseline"]) expect(c1[op] ?? 0, op).toBe(c0[op] ?? 0);
  expect(c1.prefs ?? 0).toBeGreaterThan(c0.prefs ?? 0);
  expect((await lab(f)).accepted.length).toBe(acc0);

  // baseline line: short (key differences only), the full specification behind the disclosure
  const bl = page.getByTestId("baseline-info");
  await expect(bl.locator(".baseline-short")).toHaveText("same specification");
  await expect(bl.locator(".baseline-full")).toBeHidden();
  await bl.locator("summary").click();
  await expect(bl.locator(".baseline-full")).toBeVisible();
  await expect(bl.locator(".baseline-full")).toContainText("Full baseline specification");
  await bl.locator("summary").click();

  // workbench left column: confidence level as a segmented control, colour choice with swatches
  await expect(page.getByTestId("level").getByRole("radio")).toHaveCount(3);
  await expect(page.locator('[data-testid=palette] .swatch')).toHaveCount(3);
  await expect(page.locator("select[data-testid=cluster]")).toBeVisible();
  await expect(page.locator("select[data-testid=base]")).toBeVisible();
  await page.getByTestId("fig-toggle").click();
  await page.locator(".sidebar").screenshot({ path: join(IMG, "stageC31-workbench-sidebar.png") });
  await page.screenshot({ path: join(IMG, "stageC31-workbench-light-en.png") });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.screenshot({ path: join(IMG, "stageC31-workbench-dark-en.png") });
  await page.emulateMedia({ colorScheme: "light" });
  await ctx1.close();

  // panel 2: reopened in a fresh browser context (empty localStorage), zh-CN browser: the saved English wins
  const ctx2 = await browser.newContext({ locale: "zh-CN", viewport: { width: 360, height: 900 } });
  const p2 = await ctx2.newPage();
  await p2.goto(await nextLink());
  await expect(h1(p2)).toHaveText("Event study", { timeout: 30_000 });
  await expect.poll(async () => !!(await lab(p2.mainFrame())).shown, { timeout: 30_000 }).toBe(true);
  // 360 px: no horizontal scroll, the Mock badge is on screen, the baseline line truncates instead of wrapping
  await mockBannerAlwaysVisible(p2);
  await expect(p2.locator(".mock-tag")).toBeVisible();
  expect(await overflowing(p2)).toEqual([]);
  const short = p2.getByTestId("baseline-info").locator(".baseline-short");
  await expect(short).toBeVisible();
  const sb = await short.boundingBox();
  expect(sb && sb.x + sb.width).toBeLessThanOrEqual(360);
  await p2.screenshot({ path: join(IMG, "stageC31-narrow-360-en.png") });
  // card view at 360 too
  await p2.getByTestId("more").click();
  await p2.getByTestId("card-view").click();
  await expect(p2.locator(".chat-title h1")).toHaveText("Event study");
  expect(await overflowing(p2)).toEqual([]);
  await p2.getByTestId("fig-toggle").click();
  await expect(p2.getByTestId("fig-lang-zh")).toBeChecked(); // figure language saved separately
  await p2.getByTestId("fig-toggle").click();
  await p2.setViewportSize({ width: 360, height: 1500 });
  await p2.screenshot({ path: join(IMG, "stageC31-chat-360-en.png") });
  await ctx2.close();

  // server restart: a second demo process on the same preferences file still opens in English
  const demo2 = spawn(repoPython(REPO), ["-m", "stata_apps", "demo"], {
    cwd: REPO, stdio: ["pipe", "pipe", "pipe"], windowsHide: true,
    env: { ...process.env, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8", STATA_APPS_PREFS_FILE: PREFS },
  });
  try {
    let link2 = "";
    demo2.stdout!.setEncoding("utf8");
    demo2.stdout!.on("data", (d: string) => { const m = d.match(/http:\/\/127\.0\.0\.1:\d+\/lab\?t=[A-Za-z0-9_-]+/); if (m && !link2) link2 = m[0]; });
    await expect.poll(() => link2, { timeout: 30_000 }).not.toBe("");
    const ctx3 = await browser.newContext({ locale: "zh-CN", viewport: { width: 1280, height: 1000 } });
    const p3 = await ctx3.newPage();
    await p3.goto(link2);
    await expect(h1(p3)).toHaveText("Event study", { timeout: 30_000 });
    await mockBannerAlwaysVisible(p3);
    await p3.locator(".mock-banner").screenshot({ path: join(IMG, "stageC31-mock-badge.png") });
    // card view in light / dark (Chinese) for the docs, then back to Auto
    await chooseLang(p3, "zh");
    await p3.getByTestId("more").click();
    await p3.getByTestId("card-view").click();
    await expect.poll(async () => !!(await lab(p3.mainFrame())).shown, { timeout: 30_000 }).toBe(true);
    await p3.setViewportSize({ width: 760, height: 1300 });
    await p3.waitForTimeout(500);
    await p3.screenshot({ path: join(IMG, "stageC31-chat-light-zh.png") });
    await p3.emulateMedia({ colorScheme: "dark" });
    await p3.waitForTimeout(300);
    await p3.screenshot({ path: join(IMG, "stageC31-chat-dark-zh.png") });
    await chooseLang(p3, "auto");
    await ctx3.close();
  } finally {
    if (process.platform === "win32") spawn("taskkill", ["/F", "/T", "/PID", String(demo2.pid)], { stdio: "ignore" });
    else demo2.kill();
  }
  expect(JSON.parse(readFileSync(PREFS, "utf8"))).toEqual({ ui_lang: "auto", figure_lang: "zh" });
});

test("export dialog: folder window, name checks, conflict, remembered folder, narrow, dark", async ({ browser }) => {
  const url = await nextLink();
  const ctx = await browser.newContext({ locale: "zh-CN", viewport: { width: 1280, height: 1000 }, colorScheme: "light" });
  const page = await ctx.newPage();
  await page.goto(url);
  const f = page.mainFrame();
  await settled(f, []);
  await chooseLang(page, "zh");

  // from the paper figure tray: SVG preselected; PDF needs Stata (disabled with Mock); .do is there too
  await page.getByTestId("fig-toggle").click();
  await page.getByTestId("fig-save-svg").click();
  const dlg = page.getByTestId("export-dialog");
  await expect(dlg).toBeVisible();
  await expect(dlg.getByRole("heading")).toHaveText("导出研究文件");
  await expect(page.getByTestId("export-fmt-svg")).toBeChecked();
  await expect(page.getByTestId("export-fmt-pdf")).toBeDisabled();
  await expect(page.getByTestId("export-fmt-do")).toBeEnabled();
  await expect(page.getByTestId("export-ext")).toHaveText(".svg");
  await expect(page.getByTestId("export-name")).toBeFocused();
  // illegal names are explained on the spot and cannot be saved
  await page.getByTestId("export-name").fill("a/b");
  await expect(page.getByTestId("export-name-problem")).toBeVisible();
  await expect(page.getByTestId("export-save")).toBeDisabled();
  await page.getByTestId("export-name").fill("mock_fig");
  await expect(page.getByTestId("export-name-problem")).toHaveCount(0);
  // "Browse…": the folder window of this computer (test stand-in), the label shows the last two levels
  await page.getByTestId("export-browse").click();
  await expect(page.getByTestId("export-dir-label")).toHaveAttribute("title", EXPORT_DIR);
  await expect(page.getByTestId("export-dir-label")).toHaveText("_out / export-mock");
  await dlg.screenshot({ path: join(IMG, "fix1-export-dialog-light.png") });
  await page.getByTestId("export-save").click();
  await expect(page.getByTestId("fig-done")).toContainText(join(EXPORT_DIR, "mock_fig.svg"));
  await expect(dlg).toHaveCount(0);
  expect(readFileSync(join(EXPORT_DIR, "mock_fig.svg"), "utf8")).toMatch(/^<svg /);
  await expect(page.getByTestId("fig-done-reveal")).toBeVisible();

  // reopen: the folder is remembered; the same name is refused (never overwritten), shown as a conflict
  await page.getByTestId("fig-save-svg").click();
  await expect(page.getByTestId("export-dir-label")).toHaveAttribute("title", EXPORT_DIR);
  await page.getByTestId("export-name").fill("mock_fig");
  await page.getByTestId("export-save").click();
  await expect(page.getByTestId("export-conflict")).toContainText("已存在同名文件");
  // .do: the extension follows the format; Mock data needs no snapshot choice
  await page.getByTestId("export-fmt-do").check();
  await expect(page.getByTestId("export-ext")).toHaveText(".do");
  await expect(page.getByTestId("export-snapshot")).toHaveCount(0);
  await page.getByTestId("export-name").fill("mock_es");
  await page.getByTestId("export-save").click();
  await expect(page.getByTestId("save-done")).toContainText(join(EXPORT_DIR, "mock_es.do"));
  expect(readFileSync(join(EXPORT_DIR, "mock_es.do"), "utf8")).toContain("reghdfe");
  // typed folder (the fallback when there is no folder window): relative paths are refused
  await page.getByTestId("save-do").first().click();
  await page.getByTestId("export-type-folder").click();
  await page.getByTestId("export-dir").fill("relative/folder");
  await expect(page.getByTestId("export-save")).toBeDisabled();
  await page.getByTestId("export-dir").fill(EXPORT_DIR);
  await expect(page.getByTestId("export-save")).toBeEnabled();
  await page.getByTestId("export-cancel").click();
  await expect(dlg).toHaveCount(0);

  // dark theme
  await page.emulateMedia({ colorScheme: "dark" });
  await page.getByTestId("fig-save-png").click();
  await expect(page.getByTestId("export-fmt-png")).toBeChecked();
  await page.waitForTimeout(200);
  await dlg.screenshot({ path: join(IMG, "fix1-export-dialog-dark.png") });
  await page.keyboard.press("Escape");
  await expect(dlg).toHaveCount(0);
  await page.emulateMedia({ colorScheme: "light" });

  // card view at 360 px: one column, no horizontal scroll
  await page.getByTestId("more").click();
  await page.getByTestId("card-view").click();
  await page.setViewportSize({ width: 360, height: 1400 });
  await page.getByTestId("save-do").click();
  await expect(dlg).toBeVisible();
  expect(await overflowing(page)).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  const save = await page.getByTestId("export-save").boundingBox();
  const cancel = await page.getByTestId("export-cancel").boundingBox();
  expect(save!.width).toBeGreaterThan(250); // buttons take the full row
  expect(cancel!.y).toBeLessThan(save!.y);
  await dlg.screenshot({ path: join(IMG, "fix1-export-dialog-narrow.png") });
  await ctx.close();
});

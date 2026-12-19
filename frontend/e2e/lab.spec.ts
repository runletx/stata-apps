// End-to-end: ext-apps basic-host (HTTP) + stata-apps + real Stata 18, driven by Playwright (Edge).
import { expect, test, type Frame, type Page } from "@playwright/test";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { basename, join } from "node:path";
import { DirectClient } from "./direct";

const PORT = Number(process.env.E2E_PORT ?? 3091);
const MCP_URL = `http://127.0.0.1:${PORT}/mcp`;
const REPO = process.env.E2E_REPO!;
const DATA = join(REPO, "tests", "data").replace(/\\/g, "/");
// screenshots refresh the docs only on request (E2E_DOC_IMAGES=1), so regression runs leave the tree clean
const IMG = process.env.E2E_DOC_IMAGES === "1" ? join(REPO, "docs", "img") : join(REPO, "frontend", "e2e", "_out", "img");
const OUT = join(REPO, "frontend", "e2e", "_out");
mkdirSync(IMG, { recursive: true });

const ROLES = { outcome: "y", id: "id", time: "year", first_treat: "g" };
const log: Record<string, unknown> = {};

/** tools/call requests sent by the browser (host on behalf of the panel), by tool name. */
const browserCalls: Record<string, number> = {};

async function hostCall(page: Page, tool: string, args: Record<string, unknown>) {
  const sel = page.locator("label:has-text('Tool') select");
  await expect(sel.locator(`option[value='${tool}']`)).toHaveCount(1);
  await sel.selectOption(tool);
  await page.locator("textarea").fill(JSON.stringify(args));
  await page.getByRole("button", { name: "Call Tool" }).click();
}

async function labFrames(page: Page): Promise<Frame[]> {
  const out: Frame[] = [];
  for (const f of page.frames()) {
    try {
      if (await f.evaluate(() => typeof (window as any).__esLab !== "undefined")) out.push(f);
    } catch { /* detached / not ready */ }
  }
  return out;
}

async function newLabFrame(page: Page, known: Frame[]): Promise<Frame> {
  for (let i = 0; i < 120; i++) {
    const fs = (await labFrames(page)).filter((f) => !known.includes(f));
    if (fs.length) return fs[fs.length - 1];
    await page.waitForTimeout(500);
  }
  throw new Error("panel frame did not appear");
}

const lab = (f: Frame) => f.evaluate(() => {
  const l = (window as any).__esLab;
  return { accepted: l.accepted, outcomes: l.outcomes, calls: { ...l.calls }, stats: { ...l.stats }, shown: l.shown, points: l.points, pending: l.pending, ctx: l.ctx };
});

/** Wait until the panel shows an accepted result for exactly these controls and nothing is pending. */
async function settled(f: Frame, controls: string[], minAccepted = 1) {
  await expect.poll(async () => {
    const s = await lab(f);
    const ok = s.shown && s.pending == null && s.accepted.length >= minAccepted &&
      JSON.stringify([...s.shown.spec.controls].sort()) === JSON.stringify([...controls].sort());
    return ok;
  }, { timeout: 180_000, intervals: [300] }).toBe(true);
  return lab(f);
}

/** Stage C3: inside an MCP Apps host the panel is the chat card (layout A): the specification controls live
 *  in "Model settings" (expanded inside the card), small option sets are radio pills, and "copy code" is in
 *  the "…" menu. Only how the controls are reached changed; every assertion below is the same as before. */
async function openSettings(f: Frame) {
  const t = f.getByTestId("settings-toggle");
  if ((await t.getAttribute("aria-expanded")) !== "true") await t.click();
  await expect(f.locator("#settings")).toBeVisible();
}
async function menuItem(f: Frame, id: string) {
  await f.getByTestId("more").click();
  await f.getByTestId(id).click();
}

function close(a: number | null, b: number | null, tol = 1e-10) {
  if (a == null || b == null) return a === b;
  return Math.abs(a - b) <= tol * Math.max(1, Math.abs(b));
}

test("Event Study Lab in basic-host with real Stata", async ({ page }) => {
  page.context().on("request", (req) => {
    if (req.method() !== "POST" || !req.url().startsWith(MCP_URL)) return;
    try {
      const b = JSON.parse(req.postData() ?? "{}");
      if (b.method === "tools/call") browserCalls[b.params.name] = (browserCalls[b.params.name] ?? 0) + 1;
    } catch { /* ignore */ }
  });
  const direct = new DirectClient(MCP_URL);
  await direct.init();

  await page.goto("http://localhost:8080/index.html");
  // app-only tools are hidden from the host's tool list; the opener is visible
  await expect(page.locator("label:has-text('Tool') select option[value='stata_event_study']")).toHaveCount(1);
  const opts = await page.locator("label:has-text('Tool') select option").allTextContents();
  log.host_tools = opts;
  expect(opts).toContain("stata_event_study");
  expect(opts).not.toContain("es_submit");
  expect(opts).not.toContain("es_job");

  // ------------------------------------------------------------ open on es_main.csv
  await hostCall(page, "stata_run", { code: `clear all\nimport delimited using "${DATA}/es_main.csv", clear asdouble\nsort id` });
  await page.waitForTimeout(4000);
  await hostCall(page, "stata_event_study", { ...ROLES, controls: ["x", "z"], cluster_candidates: ["state"] });
  const f1 = await newLabFrame(page, []);
  let s = await settled(f1, []);
  expect(await f1.evaluate(() => (window as any).__esLab.layout)).toBe("chat");

  // : the card shrinks back. basic-host sets the iframe to the reported height,
  // like Claude Desktop. Model settings open / closed 5 times, session details 2 times: back to H0 ± 4 px.
  const frameH = async () => Math.round((await (await f1.frameElement()).boundingBox())!.height);
  await page.waitForTimeout(1000);
  const h0 = await frameH();
  const afterClose: number[] = [];
  const backToH0 = async () => {
    await expect.poll(frameH, { timeout: 10_000 }).toBeLessThanOrEqual(h0 + 4);
    const h = await frameH();
    expect(h).toBeGreaterThanOrEqual(h0 - 4);
    afterClose.push(h);
  };
  for (let i = 0; i < 5; i++) {
    await f1.getByTestId("settings-toggle").click();
    await expect(f1.locator("#settings")).toBeVisible();
    await expect.poll(frameH, { timeout: 10_000 }).toBeGreaterThan(h0 + 100);
    await f1.getByTestId("settings-toggle").click();
    await expect(f1.locator("#settings")).toHaveCount(0);
    await backToH0();
  }
  for (let i = 0; i < 2; i++) {
    await menuItem(f1, "menu-details");
    await expect(f1.getByTestId("panel-height")).toBeVisible();
    await expect.poll(frameH, { timeout: 10_000 }).toBeGreaterThan(h0 + 40);
    await menuItem(f1, "menu-details");
    await expect(f1.getByTestId("panel-height")).toHaveCount(0);
    await backToH0();
  }
  log.card_height = { h0, after_close: afterClose };
  await (await f1.frameElement()).screenshot({ path: join(IMG, "fix1-card-collapsed.png") });
  await openSettings(f1);
  const t0 = Date.now();
  log.default = { N: s.shown.N };

  // ------------------------------------------------ tick x: chart refreshes, numbers == es_estimate
  await f1.getByTestId("ctl-x").check();
  s = await settled(f1, ["x"], 2);
  log.tick_x_ms = Date.now() - t0;
  const d95 = (await direct.tool("es_estimate", { ...ROLES, controls: ["x"] })).sc;
  expect(s.shown.N).toBe(d95.N);
  await expect(f1.getByTestId("fact-n")).toHaveText(String(d95.N));
  const coefs = d95.coefficients.filter((c: any) => !c.omitted);
  for (const c of coefs) {
    const p = s.points.find((q: any) => q.rel_time === c.rel_time);
    expect(close(p.coef, c.coef) && close(p.lo, c.ci_low) && close(p.hi, c.ci_high), `rel ${c.rel_time}`).toBe(true);
  }
  log.match_es_estimate = { n_coefs: coefs.length, N: d95.N };
  await expect(f1.getByTestId("es-chart")).toBeVisible();
  await f1.locator(".lab").screenshot({ path: join(IMG, "lab-panel-controls-x.png") });

  // ------------------------------------------- display-only: level / range / palette => no backend call
  const before = { ...browserCalls };
  await f1.getByTestId("level-90").check();
  await f1.getByTestId("range-min").fill("-3");
  await f1.getByTestId("palette-green").check();
  await page.waitForTimeout(2500);
  const after = { ...browserCalls };
  log.display_only_calls = { before, after };
  expect(after).toEqual(before);
  const s90 = await lab(f1);
  const d90 = (await direct.tool("es_estimate", { ...ROLES, controls: ["x"], level: 90 })).sc;
  for (const c of d90.coefficients.filter((c: any) => !c.omitted)) {
    const p = s90.points.find((q: any) => q.rel_time === c.rel_time);
    expect(close(p.lo, c.ci_low, 1e-9) && close(p.hi, c.ci_high, 1e-9), `90% rel ${c.rel_time}`).toBe(true);
  }
  await f1.getByTestId("level-95").check();
  await f1.getByTestId("range-min").fill("-5");
  await f1.getByTestId("palette-blue").check();

  // ---------------- C3.1 manual language (chat card, MCP Apps): re-renders only, no Stata call, saved by es_prefs
  await page.waitForTimeout(1000);
  const lc0 = { ...browserCalls };
  const accLang = (await lab(f1)).accepted.length;
  await expect(f1.locator(".chat-title h1")).toHaveText("事件研究");
  for (const [opt, h1] of [["en", "Event study"], ["zh", "事件研究"], ["auto", "事件研究"]] as const) {
    await f1.getByTestId("lang").click();
    await f1.getByTestId(`lang-${opt}`).click();
    await expect(f1.locator(".chat-title h1")).toHaveText(h1);
    await expect(f1.getByTestId("lang")).toHaveAttribute("aria-label", new RegExp(opt === "auto" ? "自动" : opt === "zh" ? "中" : "EN"));
  }
  await page.waitForTimeout(1500);
  const lc1 = { ...browserCalls };
  log.lang_switch_calls = { before: lc0, after: lc1 };
  expect((lc1["es_prefs"] ?? 0) - (lc0["es_prefs"] ?? 0)).toBe(3);
  expect({ ...lc1, es_prefs: 0 }).toEqual({ ...lc0, es_prefs: 0 });
  expect((await lab(f1)).accepted.length).toBe(accLang);

  // -------------------------------------- 5 rapid clicks: only the last state is ever shown
  const acc0 = (await lab(f1)).accepted.length;
  const submits0 = browserCalls["es_submit"] ?? 0;
  for (let i = 0; i < 5; i++) await f1.getByTestId("ctl-z").click(); // z: on off on off on
  s = await settled(f1, ["x", "z"], acc0 + 1);
  await page.waitForTimeout(1500);
  s = await lab(f1);
  log.rapid_debounced = { accepted_new: s.accepted.length - acc0, submits: (browserCalls["es_submit"] ?? 0) - submits0 };
  expect(s.accepted.length - acc0).toBe(1);
  expect(s.accepted.at(-1).controls.sort()).toEqual(["x", "z"]);

  // the same with gaps longer than the debounce: several requests in flight, still only the last is shown
  const acc1 = s.accepted.length;
  const submits1 = browserCalls["es_submit"] ?? 0;
  for (let i = 0; i < 5; i++) {
    await f1.getByTestId("ctl-z").click(); // off on off on off
    await page.waitForTimeout(450);
  }
  s = await settled(f1, ["x"], acc1 + 1);
  await page.waitForTimeout(2500);
  s = await lab(f1);
  const newAcc = s.accepted.slice(acc1);
  const newOutcomes = s.outcomes.slice(-((browserCalls["es_submit"] ?? 0) - submits1));
  log.rapid_spaced = { submits: (browserCalls["es_submit"] ?? 0) - submits1, accepted: newAcc, outcomes: newOutcomes };
  expect((browserCalls["es_submit"] ?? 0) - submits1).toBeGreaterThan(1);
  // Gaps longer than the debounce: a request may finish before the next click (an estimate takes ~0.1 s),
  // and then showing it is right (it was the latest at that moment). The invariant is Latest-Wins: accepted
  // versions only increase, never more than one per click, and the last accepted one is the final UI state.
  expect(newAcc.length).toBeGreaterThanOrEqual(1);
  expect(newAcc.length).toBeLessThanOrEqual(5);
  for (let i = 1; i < newAcc.length; i++) expect(newAcc[i].version).toBeGreaterThan(newAcc[i - 1].version);
  expect(newAcc.at(-1).controls).toEqual(["x"]);
  expect(s.shown.spec.controls).toEqual(["x"]);

  // ------------------------------------------------------- Pin baseline, then add z (overlay)
  await f1.getByTestId("pin").click();
  await expect(f1.getByTestId("baseline-info")).toBeVisible();
  await f1.getByTestId("ctl-z").check();
  s = await settled(f1, ["x", "z"]);
  await expect(f1.getByTestId("sample-change")).toBeVisible();
  await f1.locator(".lab").screenshot({ path: join(IMG, "lab-panel-baseline-overlay.png") });

  // fixed sample against the baseline
  await f1.getByTestId("sm-fixed").check();
  await expect(f1.getByTestId("fixed-info")).toContainText("固定样本已实现", { timeout: 180_000 });
  log.fixed_text = await f1.getByTestId("fixed-info").textContent();
  await f1.locator(".lab").screenshot({ path: join(IMG, "lab-panel-fixed-sample.png") });
  // do-file export of the fixed-sample result: copy (code shown) and save after confirming the path
  await menuItem(f1, "copy-do");
  await expect(f1.getByTestId("do-code")).toHaveValue(/reghdfe y _es2_m5/, { timeout: 60_000 });
  const doCode = await f1.getByTestId("do-code").inputValue();
  expect(doCode).toContain("estimates store es_baseline");
  expect(doCode).toContain("forvalues es_it");
  const doPath = join(OUT, "export", `lab-fixed-${Date.now()}.do`);
  mkdirSync(join(OUT, "export"), { recursive: true });
  // shared export dialog: .do preselected, name focused, "Browse…" = native folder window
  // (stood in for by STATA_APPS_PICKER=fake:<export dir>), snapshot ticked, save
  const stem = basename(doPath, ".do");
  await f1.getByTestId("save-do").click();
  await expect(f1.getByTestId("export-dialog")).toBeVisible();
  await expect(f1.getByTestId("export-fmt-do")).toBeChecked();
  await expect(f1.getByTestId("export-ext")).toHaveText(".do");
  await expect(f1.getByTestId("export-name")).toHaveValue("event_study_y");
  await expect(f1.getByTestId("export-name")).toBeFocused();
  await f1.getByTestId("export-browse").click();
  await expect(f1.getByTestId("export-dir-label")).toHaveAttribute("title", join(OUT, "export"));
  await f1.getByTestId("export-name").fill(stem);
  await expect(f1.getByTestId("export-snapshot")).toBeChecked();
  await expect(f1.getByTestId("export-dialog")).toContainText("数据快照");
  await expect(f1.getByTestId("export-snapshot-detail")).toContainText(`${stem}_data.dta`);
  await f1.getByTestId("export-dialog").screenshot({ path: join(IMG, "fix1-export-dialog-do.png") });
  await f1.getByTestId("export-save").click();
  await expect(f1.getByTestId("save-done")).toContainText(doPath, { timeout: 60_000 });
  expect(existsSync(doPath)).toBe(true);
  expect(existsSync(doPath.replace(/\.do$/, "_data.dta"))).toBe(true);
  // again with the same name: the folder is remembered, nothing is overwritten (shown as a name conflict)
  const doBefore = readFileSync(doPath, "utf8");
  await f1.getByTestId("save-do").click();
  await expect(f1.getByTestId("export-dir-label")).toHaveAttribute("title", join(OUT, "export"));
  await f1.getByTestId("export-name").fill(stem);
  await f1.getByTestId("export-save").click();
  await expect(f1.getByTestId("export-conflict")).toBeVisible({ timeout: 60_000 });
  expect(readFileSync(doPath, "utf8")).toBe(doBefore);
  await f1.getByTestId("export-name").press("Escape");
  await expect(f1.getByTestId("export-dialog")).toHaveCount(0);
  log.export = { path: doPath, lines: doCode.split(String.fromCharCode(10)).length };
  await f1.getByTestId("sm-dynamic").check();
  await settled(f1, ["x", "z"]);

  // updateModelContext reached the host
  const ctx = (await lab(f1)).ctx;
  expect(ctx.length).toBeGreaterThan(0);
  expect(ctx.at(-1)).toContain("[Stata Event Study Lab");
  log.model_context_last = ctx.at(-1);
  await expect(page.getByText("Model Context").first()).toBeVisible();

  // ------------------------------------------- under-identified data: no plot, reasons + remedies
  const known = await labFrames(page);
  await hostCall(page, "stata_run", { code: `clear all\nimport delimited using "${DATA}/es_no_never.csv", clear asdouble\nsort id` });
  await page.waitForTimeout(3000);
  await hostCall(page, "stata_event_study", { ...ROLES, time: "time", controls: ["x"] });
  const f2 = await newLabFrame(page, known);
  s = await settled(f2, []);
  await openSettings(f2);
  // default window: identified only through the endpoint bins -> plotted with a prominent caution
  await expect(f2.getByTestId("es-chart")).toBeVisible();
  await expect(f2.locator("[data-code='IDENTIFIED_BY_BINNING']")).toBeVisible();
  await f2.locator(".lab").screenshot({ path: join(IMG, "lab-panel-no-never-binned.png") });
  const accU = (await lab(f2)).accepted.length;
  await f2.getByTestId("lead-min").fill("-9");
  await f2.getByTestId("lag-max").fill("8");
  await expect.poll(async () => (await lab(f2)).accepted.length, { timeout: 180_000 }).toBeGreaterThan(accU);
  await expect.poll(async () => (await lab(f2)).pending, { timeout: 60_000 }).toBe(null);
  await expect(f2.getByTestId("underidentified")).toBeVisible();
  await expect(f2.getByTestId("es-chart")).toHaveCount(0);
  log.underidentified_text = await f2.getByTestId("underidentified").textContent();
  await f2.locator(".lab").screenshot({ path: join(IMG, "lab-panel-underidentified.png") });
  // advanced switch: exploratory table, still no chart
  await f2.locator("details:has(summary:text('高级')) summary").click();
  await f2.getByTestId("allow-under").check();
  await expect(f2.getByTestId("exploratory")).toBeVisible({ timeout: 180_000 });
  await expect(f2.getByTestId("es-chart")).toHaveCount(0);

  // -------------------------------------------------------- session reset -> explicit banner
  await hostCall(page, "stata_session", { action: "reset" });
  await page.waitForTimeout(4000);
  await f2.getByTestId("ctl-x").check();
  await expect(f2.getByTestId("banner-reset")).toBeVisible({ timeout: 60_000 });
  await expect(f2.getByTestId("banner-reset")).toContainText("会话已重置，请重新打开");
  await f2.locator(".lab").screenshot({ path: join(IMG, "lab-panel-session-reset.png") });

  log.browser_calls = browserCalls;
  writeFileSync(join(OUT, "e2e-log.json"), JSON.stringify(log, null, 1));
});

// Chart Kit in the companion browser workbench, real Stata (docs/demo/chart-kit.{mp4,gif,png}).
//   node scripts/demo/chart_kit_browser.mjs          (from the repository root; needs a local Stata, the .venv, ffmpeg)
// Data: sysuse auto. Flow: mileage against weight with a quadratic fit, switched to a linear fit and to lowess (each
// fitted by Stata), then the black-and-white paper figure. Headless Edge (Playwright recordVideo, 1440 x 960) with a
// drawn pointer; only the page-loading frames are cut.
import { mkdirSync, readdirSync, rmSync } from "node:fs";
import { join } from "node:path";
import { chromium, encodeDemo, glideClick, kitIdle, log, Mcp, POINTER_SCRIPT, REPO, sleep } from "./lib.mjs";

const TMP = join(REPO, "frontend", "e2e", "_out", "chart-kit-browser");
const OUT = join(REPO, "docs", "demo", "chart-kit");
const W = 1440, H = 960;
rmSync(TMP, { recursive: true, force: true });
mkdirSync(TMP, { recursive: true });

const mcp = new Mcp(TMP);
const browser = await chromium.launch({ channel: "msedge", headless: true });
try {
  await mcp.init();
  await mcp.run("sysuse auto, clear");
  const r = await mcp.tool("stata_chart", { kind: "scatter", y: "mpg", x: "weight", fit: "quadratic", mode: "browser" });
  const ctx = await browser.newContext({ locale: "en-US", colorScheme: "light", viewport: { width: W, height: H },
    recordVideo: { dir: TMP, size: { width: W, height: H } } });
  await ctx.addInitScript(POINTER_SCRIPT);
  const p = await ctx.newPage();
  const t0 = Date.now();
  await p.goto(r.sc.browser.url);
  await p.getByTestId("ck-canvas").first().waitFor({ timeout: 120_000 });
  await kitIdle(p);
  await p.mouse.move(W * 0.6, H * 0.25);
  const from = (Date.now() - t0) / 1000 - 0.2;
  await sleep(2600);
  await glideClick(p, p.getByTestId("ck-fit-method-linear").first(), { check: true });
  await kitIdle(p);
  await sleep(1200);
  await p.screenshot({ path: `${OUT}.png` });   // cover: the fitted line clearly visible, mid-video
  await sleep(1400);
  await glideClick(p, p.getByTestId("ck-fit-method-lowess").first(), { check: true });
  await kitIdle(p);
  await sleep(2800);
  await glideClick(p, p.getByTestId("ck-mode-paper").first(), { check: true });
  await p.getByTestId("ck-paper-img").first().waitFor({ timeout: 60_000 });
  await sleep(1200);
  await p.mouse.move(W * 0.85, H * 0.2, { steps: 12 });
  await sleep(3600);
  const to = (Date.now() - t0) / 1000;
  await ctx.close();
  const webm = join(TMP, readdirSync(TMP).find((x) => x.endsWith(".webm")));
  encodeDemo(webm, Math.max(0, from), to, OUT);
  log("kept", (to - from).toFixed(1), "s");
} finally {
  await browser.close();
  mcp.close();
}

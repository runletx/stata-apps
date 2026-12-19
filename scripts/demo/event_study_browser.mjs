// Event Study Lab in the companion browser workbench, real Stata (docs/demo/event-study-browser.{mp4,gif,png}).
//   node scripts/demo/event_study_browser.mjs        (from the repository root; needs a local Stata, the .venv, ffmpeg)
// Data: the synthetic staggered-adoption panel tests/data/es_main.csv. Flow: the panel estimates the default
// specification, the baseline is pinned, then the controls x and z are added; Stata re-estimates each time and the
// sample-change notice appears. Headless Edge (Playwright recordVideo, 1440 x 960) with a drawn pointer; only the
// page-loading frames before the first result are cut.
import { mkdirSync, readdirSync, rmSync } from "node:fs";
import { join } from "node:path";
import { chromium, DATA, encodeDemo, esSettled, glideClick, log, Mcp, POINTER_SCRIPT, REPO, sleep } from "./lib.mjs";

const TMP = join(REPO, "frontend", "e2e", "_out", "event-study-browser");
const OUT = join(REPO, "docs", "demo", "event-study-browser");
const W = 1440, H = 960;
rmSync(TMP, { recursive: true, force: true });
mkdirSync(TMP, { recursive: true });

const mcp = new Mcp(TMP);
const browser = await chromium.launch({ channel: "msedge", headless: true });
try {
  await mcp.init();
  await mcp.run(`clear all\nimport delimited using "${DATA}/es_main.csv", clear asdouble`);
  const r = await mcp.tool("stata_event_study", { outcome: "y", id: "id", time: "year", first_treat: "g",
    controls: ["x", "z"], cluster_candidates: ["state"] });
  const ctx = await browser.newContext({ locale: "en-US", colorScheme: "light", viewport: { width: W, height: H },
    recordVideo: { dir: TMP, size: { width: W, height: H } } });
  await ctx.addInitScript(POINTER_SCRIPT);
  const p = await ctx.newPage();
  const t0 = Date.now();
  await p.goto(r.sc.browser.url);
  const f = p.mainFrame();
  await esSettled(f, [], 1);
  await p.mouse.move(W * 0.62, H * 0.32);
  const from = (Date.now() - t0) / 1000 - 0.2;
  await sleep(2600);
  await glideClick(p, p.getByTestId("pin").first());
  await sleep(1800);
  await glideClick(p, p.getByTestId("ctl-x").first(), { check: true });
  await esSettled(f, ["x"], 2);
  await sleep(3600);
  await glideClick(p, p.getByTestId("ctl-z").first(), { check: true });
  await esSettled(f, ["x", "z"], 3);
  await p.mouse.move(W * 0.42, H * 0.07, { steps: 15 });   // park the pointer on a blank strip (no tooltip)
  await sleep(4200);
  await p.screenshot({ path: `${OUT}.png` });
  const to = (Date.now() - t0) / 1000;
  const n = await f.evaluate(() => window.__esLab.accepted.map((a) => a.N));
  await ctx.close();
  const webm = join(TMP, readdirSync(TMP).find((x) => x.endsWith(".webm")));
  encodeDemo(webm, Math.max(0, from), to, OUT);
  log("N", JSON.stringify(n), "kept", (to - from).toFixed(1), "s");
} finally {
  await browser.close();
  mcp.close();
}

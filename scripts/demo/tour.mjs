// README tour video (~70 s, English): Event Study Lab -> Chart Kit -> Table Kit -> Graph Viewer, real Stata.
//   node scripts/demo/tour.mjs        (from the repository root; needs a local Stata, the .venv and ffmpeg)
// Every clip is a headless Edge page (Playwright recordVideo, 1280 x 1000) on the companion browser workbench; the
// tools are called by a stdio MCP client (no AI model). Only the page-loading frames before each panel is ready
// are cut; re-estimations, their busy state and every click stay in. Chapter titles are drawn with ffmpeg drawtext.
// Exports go to a neutral folder (STATA_APPS_PROJECT_DIR = C:\stata-demo\exports, created and removed here), so
// no user path appears on screen. Output: docs/demo/tour.mp4 (H.264, <= 10 MB) and docs/demo/tour.png.
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { chromium, ES_ARGS, ES_DGP, esSettled, FIRMS, kitIdle, log, Mcp, REPO, sleep } from "./lib.mjs";

const TMP = join(REPO, "frontend", "e2e", "_out", "tour");
const ASSEMBLE_ONLY = process.argv.includes("--assemble");   // re-encode the last recording only
const EXPORT_DIR = "C:\\stata-demo\\exports";
const W = 1280, H = 1000;
let clips = [];   // { file, from, to, chapter? }
if (ASSEMBLE_ONLY) clips = JSON.parse(readFileSync(join(TMP, "clips.json"), "utf8")).clips;
else await record();

async function record() {
rmSync(TMP, { recursive: true, force: true });
mkdirSync(TMP, { recursive: true });
mkdirSync(EXPORT_DIR, { recursive: true });
process.env.STATA_APPS_PROJECT_DIR = EXPORT_DIR;   // export dialog default folder (inherited by the server)

const mcp = new Mcp(TMP);
const browser = await chromium.launch({ channel: "msedge", headless: true });

/** Open a URL in a fresh recorded page; `ready` waits for the panel; `act` performs the clip. */
async function clip(name, url, ready, act, chapter) {
  const dir = join(TMP, name);
  const ctx = await browser.newContext({ locale: "en-US", colorScheme: "light", viewport: { width: W, height: H },
                                         recordVideo: { dir, size: { width: W, height: H } } });
  const page = await ctx.newPage();
  const t0 = Date.now();
  await page.goto(url, { timeout: 60_000 });
  await ready(page);
  const from = (Date.now() - t0) / 1000 - 0.15;
  await act(page);
  const to = (Date.now() - t0) / 1000;
  await ctx.close();
  const file = join(dir, readdirSync(dir).find((f) => f.endsWith(".webm")));
  clips.push({ name, file, from: Math.max(0, from), to, chapter });
  log(name, (to - from).toFixed(1), "s");
}
const kitReady = (id = "ck-canvas") => async (p) => {
  await p.getByTestId(id).first().waitFor({ state: "visible", timeout: 120_000 });
  await kitIdle(p);
  await sleep(300);
};
const chart = async (args) => (await mcp.tool("stata_chart", { ...args, mode: "browser" })).sc.browser.url;
const tid = (p, id) => p.getByTestId(id).first();

try {
  await mcp.init();

  // ------------------------------------------------------------------ Event Study Lab (synthetic panel)
  await mcp.run(ES_DGP);
  const es = await mcp.tool("stata_event_study", ES_ARGS);
  await clip("es", es.sc.browser.url, async (p) => { await esSettled(p.mainFrame(), [], 1); await sleep(300); }, async (p) => {
    await sleep(2200);
    await tid(p, "pin").click();
    await sleep(1500);
    await tid(p, "ctl-x").check();
    await esSettled(p.mainFrame(), ["x"], 2);
    await tid(p, "sample-change").scrollIntoViewIfNeeded().catch(() => {});
    await sleep(2500);
    await tid(p, "ctl-z").check();
    await esSettled(p.mainFrame(), ["x", "z"], 3);
    await sleep(3200);
  }, "Event Study Lab  ·  change the model, Stata re-estimates");

  // ------------------------------------------------------------------ Chart Kit (synthetic firm panel)
  await mcp.run(FIRMS);
  await mcp.run(`quietly regress resilience size lev, vce(cluster firm)
estimates store m1
quietly regress resilience size lev roa slack, vce(cluster firm)
estimates store m2
quietly reghdfe resilience size lev roa slack, absorb(firm year) vce(cluster firm)
estimates store m3`);
  await clip("fit", await chart({ kind: "line", y: "margin", x: "size", stat: "none", fit: "quadratic" }), kitReady(), async (p) => {
    await sleep(2600);
    await tid(p, "ck-fit-method-spline").check();
    await kitIdle(p);
    await sleep(2000);
    await tid(p, "ck-fit-method-lowess").check();
    await kitIdle(p);
    await sleep(2200);
  }, "Chart Kit  ·  every number computed by Stata");
  await clip("coef", await chart({ kind: "point_interval", estimates: ["m1", "m2", "m3"], options: { keep: ["size", "lev", "roa", "slack"] } }),
    kitReady(), async (p) => {
      await tid(p, "ck-canvas").scrollIntoViewIfNeeded();
      await sleep(2200);
      const v = p.getByTestId("ck-level-90");
      if (await v.count()) { await v.first().check(); await kitIdle(p); }
      await sleep(2000);
    });
  await clip("med", await chart({ kind: "mediation", y: "perf", x: "size", options: { mediators: ["dig", "inno"] } }), kitReady(), async (p) => {
    await sleep(2200);
    await tid(p, "ck-med-edit").click();
    await sleep(1000);
    await tid(p, "ck-mediators-inno").uncheck();
    await kitIdle(p);
    await tid(p, "ck-canvas").scrollIntoViewIfNeeded();
    await sleep(2800);
  });
  await clip("net", await chart({ kind: "network", options: { from: "ego", to: "alter", weight: "tie" } }), kitReady(), async (p) => {
    await sleep(2200);
    await tid(p, "ck-directed").uncheck();
    await kitIdle(p);
    await sleep(2000);
  });
  await clip("sem", await chart({ kind: "path", estimates: "sem1" }), kitReady(), async (p) => {
    await tid(p, "ck-canvas").scrollIntoViewIfNeeded();
    await sleep(2400);
    await tid(p, "ck-std").check();
    await kitIdle(p);
    await sleep(2200);
  });
  await mcp.run(`sysuse cancer, clear
generate byte treated = drug > 1
label define treated 0 "Placebo" 1 "Active drug"
label values treated treated
label variable treated "Treatment"
stset studytime, failure(died)`);
  await clip("km", await chart({ kind: "step", over: "treated", options: { source: "km" } }), kitReady(), async (p) => {
    await sleep(2200);
    await tid(p, "ck-level-90").check();
    await kitIdle(p);
    await sleep(2000);
  });
  await mcp.run("sysuse nlsw88, clear");
  await clip("box", await chart({ kind: "box", y: "wage", over: "occupation" }), kitReady(), async (p) => {
    await sleep(1800);
    await tid(p, "ck-orient-h").check();
    await kitIdle(p);
    await tid(p, "ck-canvas").scrollIntoViewIfNeeded();
    await sleep(2400);
  });
  await mcp.run("sysuse auto, clear");
  await clip("heat", await chart({ kind: "heatmap", y: ["price", "mpg", "weight", "length", "turn", "displacement"] }), kitReady(), async () => {
    await sleep(3000);
  });

  // ------------------------------------------------------------------ Table Kit (sysuse auto)
  // graphs first, estimates last: any command after the table opens would (rightly) flag it as possibly out of date
  await mcp.run(`graph drop _all
twoway (scatter mpg weight, msize(small)) (qfit mpg weight), name(fuel) title("Fuel economy and weight") ytitle("Mileage (mpg)") legend(off)
histogram price, name(prices) title("Price distribution")`);
  await mcp.run(`quietly regress price mpg
estimates store Base
quietly regress price mpg weight
estimates store WeightAdj
quietly regress price mpg weight foreign
estimates store Full`);
  const tk = await mcp.tool("stata_table", { kind: "regression", estimates: ["Base", "WeightAdj", "Full"], mode: "browser" });
  await clip("table", tk.sc.browser.url, kitReady("tk-mode-paper"), async (p) => {
    await sleep(2000);
    await tid(p, "tk-paren-t").check();
    await kitIdle(p);
    await sleep(1600);
    await tid(p, "tk-mode-paper").check();
    await sleep(2400);
    await tid(p, "kit-export").click();
    await tid(p, "kit-export-dialog").waitFor();
    await sleep(800);
    await tid(p, "export-fmt-docx").check();
    const folder = p.getByTestId("export-type-folder");
    if (await folder.isVisible()) await folder.click();
    await tid(p, "export-dir").fill(EXPORT_DIR);
    await tid(p, "export-name").fill("price_models");
    await sleep(900);
    await tid(p, "export-save").click();
    await p.getByTestId("kit-saved").first().waitFor({ timeout: 180_000 });
    await tid(p, "kit-saved").scrollIntoViewIfNeeded().catch(() => {});
    await sleep(2600);
  }, "Table Kit  ·  paper tables, editable Word export");

  // ------------------------------------------------------------------ Graph Viewer
  const gv = await mcp.tool("stata_graph_view", { name: "fuel", mode: "browser" });
  await clip("gv", gv.sc.browser.url, kitReady("gv-img"), async (p) => {
    await sleep(2400);
    await tid(p, "gv-switch-prices").click();
    await p.waitForTimeout(400);
    await kitIdle(p);
    await sleep(2400);
  }, "Graph Viewer  ·  native Stata graphs, as Stata drew them");
} finally {
  await browser.close();
  mcp.close();
  rmSync(dirname(EXPORT_DIR), { recursive: true, force: true });
}
writeFileSync(join(TMP, "clips.json"), JSON.stringify({ clips }, null, 1));
}

// ---------------------------------------------------------------------------------------------- assemble
const FONT = "C\\:/Windows/Fonts/seguisb.ttf";
const parts = [], titles = [];
let t = 0;
clips.forEach((c, i) => {
  parts.push(`[${i}:v]trim=start=${c.from.toFixed(2)}:end=${c.to.toFixed(2)},setpts=PTS-STARTPTS,fps=30[v${i}]`);
  if (c.chapter) titles.push({ text: c.chapter, at: t });
  t += c.to - c.from;
});
const esc = (s) => s.replace(/\\/g, "\\\\").replace(/:/g, "\\:").replace(/'/g, "\u2019");
const draw = titles.map(({ text, at }) => {
  const on = `between(t,${at.toFixed(2)},${(at + 3.2).toFixed(2)})`;
  return `drawtext=fontfile='${FONT}':text='${esc(text)}':fontsize=26:fontcolor=white:x=(w-text_w)/2:y=h-text_h-44:` +
         `box=1:boxcolor=0x111326@0.88:boxborderw=16:enable='${on}'`;
}).join(",");
const fc = `${parts.join(";")};${clips.map((_, i) => `[v${i}]`).join("")}concat=n=${clips.length}:v=1:a=0[c];[c]${draw}[o]`;
writeFileSync(join(TMP, "filter.txt"), fc);
const mp4 = join(REPO, "docs", "demo", "tour.mp4");
execFileSync("ffmpeg", ["-v", "error", "-y", ...clips.flatMap((c) => ["-i", c.file]), "-/filter_complex", join(TMP, "filter.txt"),
  "-map", "[o]", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "26", "-preset", "slow", "-movflags", "+faststart", "-an", mp4],
  { stdio: "inherit" });
// cover: the quadratic fit with its turning point, 1 s after that panel is ready (raw clip, no chapter title)
const fit = clips.find((c) => c.name === "fit");
execFileSync("ffmpeg", ["-v", "error", "-y", "-ss", (fit.from + 1.0).toFixed(2), "-i", fit.file, "-frames:v", "1",
  join(REPO, "docs", "demo", "tour.png")]);
log("tour", t.toFixed(1), "s", (statSync(mp4).size / 1048576).toFixed(2), "MB");

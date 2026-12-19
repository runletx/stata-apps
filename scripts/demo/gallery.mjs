// README chart gallery: 12 stills of the panels, every number computed by a local Stata (no Mock engine).
//   node scripts/demo/gallery.mjs            (from the repository root; needs a local Stata and the .venv)
// Writes docs/demo/gallery/<name>.png: the panel element only (`.chat`), English, light theme, 1000 px wide at
// deviceScaleFactor 2, then quantised to a 256-colour PNG with ffmpeg (palettegen, no dithering) to stay small.
// Data: Stata's own example datasets (sysuse auto / nlsw88 / cancer) and the repository's synthetic data
// (tests/data/tk_firms.csv + setup do-files; a staggered-adoption panel generated in Stata).
import { execFileSync } from "node:child_process";
import { mkdirSync, rmSync, statSync } from "node:fs";
import { join } from "node:path";
import { chromium, ES_ARGS, ES_DGP, esSettled, FIRMS, kitIdle, log, Mcp, REPO, sleep } from "./lib.mjs";

const OUT = join(REPO, "docs", "demo", "gallery");
const TMP = join(REPO, "frontend", "e2e", "_out", "gallery");
const ONLY = process.argv[2] ? process.argv[2].split(",") : null;
mkdirSync(OUT, { recursive: true });
rmSync(TMP, { recursive: true, force: true });
mkdirSync(TMP, { recursive: true });

const mcp = new Mcp(TMP);
const browser = await chromium.launch({ channel: "msedge", headless: true });

async function page(url, waitFor) {
  const ctx = await browser.newContext({ locale: "en-US", colorScheme: "light", viewport: { width: 1000, height: 1000 }, deviceScaleFactor: 2 });
  const p = await ctx.newPage();
  await p.goto(url, { timeout: 60_000 });
  await p.getByTestId(waitFor).first().waitFor({ state: "visible", timeout: 120_000 });
  await kitIdle(p);
  await sleep(600);
  return p;
}
async function shot(p, name) {
  const raw = join(TMP, `${name}.png`), out = join(OUT, `${name}.png`);
  await p.locator(".chat").first().screenshot({ path: raw });
  execFileSync("ffmpeg", ["-v", "error", "-y", "-i", raw, "-vf",
    "split[a][b];[a]palettegen=max_colors=256:stats_mode=full[p];[b][p]paletteuse=dither=none", "-pix_fmt", "pal8", out]);
  log(name, (statSync(out).size / 1024).toFixed(0), "KB");
  await p.context().close();
}
const want = (n) => !ONLY || ONLY.includes(n);
async function chart(name, args, prep) {
  if (!want(name)) return;
  const r = await mcp.tool("stata_chart", { ...args, mode: "browser" });
  const p = await page(r.sc.browser.url, "ck-canvas");
  if (prep) { await prep(p); await kitIdle(p); await sleep(500); }
  await shot(p, name);
}

try {
  await mcp.init();

  // ---- repository synthetic firm panel
  await mcp.run(FIRMS);
  // re-estimate the three stored models on the final data, so the panels can verify the data at estimation time
  await mcp.run(`quietly regress resilience size lev, vce(cluster firm)
estimates store m1
quietly regress resilience size lev roa slack, vce(cluster firm)
estimates store m2
quietly reghdfe resilience size lev roa slack, absorb(firm year) vce(cluster firm)
estimates store m3`);
  await chart("fit-quadratic", { kind: "line", y: "margin", x: "size", stat: "none", fit: "quadratic" });
  await chart("coefplot", { kind: "point_interval", estimates: ["m1", "m2", "m3"], options: { keep: ["size", "lev", "roa", "slack"] } });
  await chart("mediation", { kind: "mediation", y: "perf", x: "size", options: { mediators: ["dig", "inno"] } });
  await chart("sem-path", { kind: "path", estimates: "sem1" });
  await chart("network", { kind: "network", options: { from: "ego", to: "alter", weight: "tie" } });

  // ---- sysuse auto
  await mcp.run("sysuse auto, clear");
  await chart("heatmap-corr", { kind: "heatmap", y: ["price", "mpg", "weight", "length", "turn", "displacement"] });
  await chart("scatter-matrix", { kind: "facet", y: ["price", "mpg", "weight"], options: { of: "matrix" } });
  if (want("regression-table")) {
    await mcp.run(`quietly regress price mpg
estimates store Base
quietly regress price mpg weight
estimates store WeightAdj
quietly regress price mpg weight foreign
estimates store Full`);
    const r = await mcp.tool("stata_table", { kind: "regression", estimates: ["Base", "WeightAdj", "Full"], mode: "browser" });
    const p = await page(r.sc.browser.url, "tk-mode-paper");
    await p.getByTestId("tk-mode-paper").check();
    await sleep(600);
    await shot(p, "regression-table");
  }
  if (want("graph-viewer")) {
    await mcp.run(`graph drop _all
twoway (scatter mpg weight, msize(small)) (qfit mpg weight), name(fuel) title("Fuel economy and weight") ytitle("Mileage (mpg)") legend(off)`);
    const r = await mcp.tool("stata_graph_view", { name: "fuel", mode: "browser" });
    const p = await page(r.sc.browser.url, "gv-img");
    await shot(p, "graph-viewer");
  }

  // ---- sysuse nlsw88
  await mcp.run("sysuse nlsw88, clear");
  await chart("box", { kind: "box", y: "wage", over: "occupation" }, async (p) => {
    const h = p.getByTestId("ck-orient-h");
    if (await h.count()) await h.check();
  });

  // ---- sysuse cancer (Kaplan-Meier)
  await mcp.run(`sysuse cancer, clear
generate byte treated = drug > 1
label define treated 0 "Placebo" 1 "Active drug"
label values treated treated
label variable treated "Treatment"
stset studytime, failure(died)`);
  await chart("kaplan-meier", { kind: "step", over: "treated", options: { source: "km" } });

  // ---- synthetic staggered-adoption panel: Event Study Lab
  if (want("event-study")) {
    await mcp.run(ES_DGP);
    const r = await mcp.tool("stata_event_study", ES_ARGS);
    const ctx = await browser.newContext({ locale: "en-US", colorScheme: "light", viewport: { width: 1000, height: 1000 }, deviceScaleFactor: 2 });
    const p = await ctx.newPage();
    await p.goto(r.sc.browser.url);
    const f = p.mainFrame();
    await esSettled(f, [], 1);
    await p.getByTestId("more").click();
    await p.getByTestId("card-view").click();
    await p.locator(".chat").waitFor();
    await p.getByTestId("pin").click();
    await p.getByTestId("settings-toggle").click();
    await p.getByTestId("ctl-x").check();
    await esSettled(f, ["x"], 2);
    await p.getByTestId("settings-toggle").click();   // fold the settings again: chart + notices only
    await sleep(800);
    await shot(p, "event-study");
  }
} finally {
  await browser.close();
  mcp.close();
}

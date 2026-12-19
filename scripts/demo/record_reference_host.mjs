// Record Event Study Lab inside the MCP Apps reference host (ext-apps examples/basic-host) with real Stata.
// No AI model is involved: this script calls the tools from basic-host's own "Call Tool" form, the panel then runs
// re-estimations itself (app.callServerTool), exactly as it does in an MCP Apps chat host.
//
// Setup (outside this repository, e.g. in %TEMP%; recorded with ext-apps commit 26ea01ca, basic-host 2.2.0):
//   git clone --depth 1 https://github.com/modelcontextprotocol/ext-apps <EXTAPPS_DIR>
//   cd <EXTAPPS_DIR>; npm install --ignore-scripts; npm rebuild bun; npm run build
//   cd examples/basic-host; npm run build
// Run (from the repository root, needs a local Stata; uses frontend/node_modules and the installed Edge):
//   $env:EXTAPPS_DIR = "<EXTAPPS_DIR>"; node scripts/demo/record_reference_host.mjs [out-dir]
// It starts `stata-apps serve --http 3091` (developer HTTP mode for basic-host: loopback only, STATA_APPS_DEV=1)
// and basic-host on localhost:8080 / 8081, records a headless Edge page (Playwright recordVideo), and writes
// video.webm + marks.json (seconds from the start of the video) to out-dir; make_reference_host.ps1 cuts it.
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import { createWriteStream, mkdirSync, readdirSync, rmSync, writeFileSync, renameSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { tmpdir } from "node:os";

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const require = createRequire(join(REPO, "frontend", "package.json"));
const { chromium } = require("playwright-core");

const OUT = resolve(process.argv[2] ?? join(REPO, "frontend", "e2e", "_out", "reference-host"));
const EXTAPPS = process.env.EXTAPPS_DIR;
if (!EXTAPPS) { console.error("set EXTAPPS_DIR to the ext-apps clone"); process.exit(2); }
const HOST_DIR = join(EXTAPPS, "examples", "basic-host");
const PORT = 3091;
const W = 1280, H = 1200;

// synthetic staggered-adoption panel (simulated; same code as the chat prompt used for rehearsals)
const DGP = `clear
set seed 20261219
set obs 242
generate id = _n
generate state = mod(id, 12) + 1
generate g = cond(id <= 62, ., cond(id <= 122, 2004, cond(id <= 182, 2008, 2011)))
expand 14
bysort id: generate year = 2000 + _n
sort id year
generate x = rnormal()
generate z = rnormal()
generate y = 0.4*x - 0.3*z + id/500 + 0.05*(year - 2000) + cond(!missing(g) & year >= g, 0.5 + 0.1*(year - g), 0) + rnormal()
replace x = . if runiform() < 0.06
replace z = . if runiform() < 0.04`;
const ES_ARGS = { outcome: "y", id: "id", time: "year", first_treat: "g", controls: ["x", "z"], cluster_candidates: ["state"] };

rmSync(OUT, { recursive: true, force: true });
mkdirSync(OUT, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);

function start(name, cmd, args, opts) {
  const f = createWriteStream(join(OUT, `${name}.log`));
  const p = spawn(cmd, args, { ...opts, stdio: ["ignore", "pipe", "pipe"], windowsHide: true });
  p.stdout.pipe(f); p.stderr.pipe(f);
  return p;
}
async function waitHttp(url, ms) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    try { if ((await fetch(url)).status < 500) return; } catch { /* not up */ }
    await sleep(300);
  }
  throw new Error(`timeout waiting for ${url}`);
}

const py = join(REPO, ".venv", "Scripts", "python.exe");
const server = start("server", py, ["-m", "stata_apps", "serve", "--http", String(PORT)], {
  cwd: REPO,
  env: { ...process.env, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8", STATA_APPS_DEV: "1", STATA_APPS_AUTO_OPEN: "off",
         STATA_APPS_TEST_ORIGINS: "http://localhost:8080", STATA_APPS_CLIENT_LOG: join(OUT, "clients.log"),
         STATA_APPS_PREFS_FILE: join(OUT, "prefs.json") },
});
const tsx = join(EXTAPPS, "node_modules", ".bin", process.platform === "win32" ? "tsx.cmd" : "tsx");
const host = start("basic-host", tsx, ["serve.ts"], {
  cwd: HOST_DIR, shell: process.platform === "win32",
  env: { ...process.env, SERVERS: JSON.stringify([`http://127.0.0.1:${PORT}/mcp`]) },
});

const marks = [];
let t0 = 0;
const mark = (name) => { marks.push({ name, t: (Date.now() - t0) / 1000 }); log("mark", name); };

async function labFrame(page, timeout = 120_000) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    for (const f of page.frames()) {
      try { if (await f.evaluate(() => typeof window.__esLab !== "undefined")) return f; } catch { /* not ready */ }
    }
    await sleep(400);
  }
  throw new Error("panel frame did not appear");
}
async function settled(f, controls, minAccepted) {
  const want = JSON.stringify([...controls].sort());
  const end = Date.now() + 180_000;
  while (Date.now() < end) {
    const ok = await f.evaluate(([w, m]) => {
      const l = window.__esLab;
      return !!l.shown && l.pending == null && l.accepted.length >= m && JSON.stringify([...l.shown.spec.controls].sort()) === w;
    }, [want, minAccepted]).catch(() => false);
    if (ok) return;
    await sleep(250);
  }
  throw new Error(`not settled on [${controls}]`);
}
async function callTool(page, tool, args) {
  const sel = page.locator("label:has-text('Tool') select");
  await sel.locator(`option[value='${tool}']`).waitFor({ state: "attached", timeout: 30_000 });
  await sel.selectOption(tool);
  await sleep(500);
  await page.locator("textarea").fill(JSON.stringify(args, null, 1));
  await sleep(1200);
  await page.getByRole("button", { name: "Call Tool" }).click();
}

let browser, code = 1;
try {
  await waitHttp(`http://127.0.0.1:${PORT}/mcp`, 60_000);
  await waitHttp("http://localhost:8080/api/servers", 60_000);
  browser = await chromium.launch({ channel: "msedge", headless: true });
  const ctx = await browser.newContext({ locale: "en-US", colorScheme: "light", viewport: { width: W, height: H },
                                         recordVideo: { dir: OUT, size: { width: W, height: H } } });
  const page = await ctx.newPage();
  t0 = Date.now();
  await page.goto("http://localhost:8080/");
  await page.locator("label:has-text('Tool') select").waitFor({ timeout: 60_000 });
  await sleep(1500);
  mark("host");

  await callTool(page, "stata_run", { code: DGP });
  mark("run");
  await sleep(4000);  // stata_run returns quickly; let its text result show
  await page.screenshot({ path: join(OUT, "after-run.png") });

  await callTool(page, "stata_event_study", ES_ARGS);
  mark("es-call");
  const f = await labFrame(page);
  const frameEl = page.locator("iframe").first();
  // scroll the host page so that an element of the panel sits at a given height of the viewport (smooth)
  const scrollTo = async (loc, at) => {
    const b = await loc.boundingBox();
    if (!b) return;
    const y = await page.evaluate(([top, at]) => { const y = Math.max(0, window.scrollY + top - at);
      window.scrollTo({ top: y, behavior: "smooth" }); return y; }, [b.y, at]);
    await sleep(900);
    return y;
  };
  await settled(f, [], 1);
  await sleep(500);
  await scrollTo(frameEl, 70);           // card header "stata-apps:stata_event_study" stays in view
  mark("panel");
  await page.screenshot({ path: join(OUT, "panel.png") });
  await sleep(2500);

  await f.locator('[data-testid="lang"]').click();
  await sleep(700);
  await f.locator('[data-testid="lang-en"]').click();
  await sleep(1200);
  mark("en");
  await scrollTo(f.locator('[data-testid="pin"]'), H - 90);
  await sleep(800);
  await f.locator('[data-testid="pin"]').click();
  await sleep(2000);
  mark("pinned");
  await scrollTo(frameEl, 70);
  await f.locator('[data-testid="settings-toggle"]').click();
  await sleep(1800);
  await f.locator('[data-testid="ctl-x"]').click();
  mark("x");
  await settled(f, ["x"], 2);
  mark("x-done");
  await sleep(1200);
  await scrollTo(f.locator('[data-testid="sample-change"]'), H - 120);
  await sleep(3500);
  await scrollTo(f.locator('[data-testid="ctl-z"]'), 260);
  await sleep(600);
  await f.locator('[data-testid="ctl-z"]').click();
  mark("z");
  await settled(f, ["x", "z"], 3);
  mark("z-done");
  await sleep(1000);
  await scrollTo(f.locator('[data-testid="sample-change"]'), H - 120);
  await sleep(5000);
  await page.screenshot({ path: join(OUT, "last.png") });
  mark("end");
  const n = await f.evaluate(() => window.__esLab.accepted.map((a) => a.N ?? a.n ?? a.nobs ?? null));
  log("N", JSON.stringify(n));
  writeFileSync(join(OUT, "marks.json"), JSON.stringify({ marks, n }, null, 1));
  await ctx.close();
  const webm = readdirSync(OUT).find((x) => x.endsWith(".webm") && x !== "video.webm");
  if (webm) renameSync(join(OUT, webm), join(OUT, "video.webm"));
  code = 0;
} catch (e) {
  console.error(e);
} finally {
  if (browser) await browser.close();
  for (const p of [host, server]) {
    if (process.platform === "win32") spawn("taskkill", ["/pid", String(p.pid), "/t", "/f"], { windowsHide: true });
    else p.kill();
  }
  await sleep(1000);
  process.exit(code);
}

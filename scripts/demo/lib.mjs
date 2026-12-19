// Shared helpers for the demo scripts in scripts/demo (gallery stills and the tour video).
// A minimal stdio MCP client plays the AI client: it starts `python -m stata_apps serve` from the repository's
// .venv, calls tools with mode "browser", and the companion browser page is driven by Playwright (installed Edge).
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import { createWriteStream, existsSync, mkdirSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

export const REPO = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const require = createRequire(join(REPO, "frontend", "package.json"));
export const { chromium } = require("playwright-core");
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
export const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
export const DATA = join(REPO, "tests", "data").replace(/\\/g, "/");

export class Mcp {
  constructor(outDir) {
    mkdirSync(outDir, { recursive: true });
    const win = join(REPO, ".venv", "Scripts", "python.exe");
    const py = existsSync(win) ? win : join(REPO, ".venv", "bin", "python");
    this.p = spawn(py, ["-m", "stata_apps", "serve"], {
      cwd: REPO, stdio: ["pipe", "pipe", "pipe"], windowsHide: true,
      env: { ...process.env, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8", STATA_APPS_AUTO_OPEN: "off",
             STATA_APPS_CLIENT_LOG: join(outDir, "clients.log"), STATA_APPS_PREFS_FILE: join(outDir, "prefs.json") },
    });
    this.p.stderr.pipe(createWriteStream(join(outDir, "server.log")));
    this.buf = ""; this.id = 0; this.waiting = new Map();
    this.p.stdout.setEncoding("utf8");
    this.p.stdout.on("data", (d) => {
      this.buf += d;
      let i;
      while ((i = this.buf.indexOf("\n")) >= 0) {
        const line = this.buf.slice(0, i); this.buf = this.buf.slice(i + 1);
        if (!line.trim()) continue;
        const m = JSON.parse(line);
        if (m.id != null && this.waiting.has(m.id)) { this.waiting.get(m.id)(m); this.waiting.delete(m.id); }
      }
    });
  }
  request(method, params) {
    const id = ++this.id;
    return new Promise((r) => { this.waiting.set(id, r); this.p.stdin.write(JSON.stringify({ jsonrpc: "2.0", id, method, params }) + "\n"); });
  }
  async init() {
    await this.request("initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "demo-script", version: "0" } });
    this.p.stdin.write(JSON.stringify({ jsonrpc: "2.0", method: "notifications/initialized" }) + "\n");
  }
  async tool(name, args) {
    const r = await this.request("tools/call", { name, arguments: args });
    if (r.error) throw new Error(JSON.stringify(r.error));
    const text = (r.result.content ?? []).map((c) => c.text ?? "").join("");
    if (r.result.isError) throw new Error(`${name} failed: ${text.slice(0, 400)}`);
    return { sc: r.result.structuredContent, text };
  }
  async run(code) { return this.tool("stata_run", { code }); }
  close() {
    try { this.p.stdin.end(); } catch { /* ignore */ }
    const p = this.p;
    setTimeout(() => { if (p.exitCode == null) spawn("taskkill", ["/F", "/T", "/PID", String(p.pid)], { stdio: "ignore" }); }, 4000);
  }
}

/** Synthetic firm panel shipped with the repository (tests/data: tk_firms.csv + setup do-files, fixed seeds). */
export const FIRMS = `clear all
quietly cd "${DATA}"
import delimited using "tk_firms.csv", clear asdouble
do "tk_firms_setup.do"
do "ck_setup.do"
do "ck_b_setup.do"`;

/** Synthetic staggered-adoption panel built in Stata (same code as the reference-host demo). */
export const ES_DGP = `clear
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
export const ES_ARGS = { outcome: "y", id: "id", time: "year", first_treat: "g", controls: ["x", "z"], cluster_candidates: ["state"] };

/** Wait until Event Study Lab shows an accepted result for exactly these controls and nothing is pending. */
export async function esSettled(f, controls, minAccepted, timeout = 180_000) {
  const want = JSON.stringify([...controls].sort());
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    const ok = await f.evaluate(([w, m]) => {
      const l = window.__esLab;
      return !!l && !!l.shown && l.pending == null && l.accepted.length >= m && JSON.stringify([...l.shown.spec.controls].sort()) === w;
    }, [want, minAccepted]).catch(() => false);
    if (ok) return;
    await sleep(250);
  }
  throw new Error(`Event Study Lab did not settle on [${controls}]`);
}

/** Wait until a Kit page is idle (no busy state) after a re-run. */
export async function kitIdle(page, timeout = 120_000) {
  await page.waitForTimeout(250);
  await page.locator(".app.is-busy").first().waitFor({ state: "detached", timeout }).catch(() => {});
  await page.waitForFunction(() => !document.querySelector(".app.is-busy"), null, { timeout });
}

/** A visible pointer for recordings (headless pages draw none): a small arrow that follows real mouse events. */
export const POINTER_SCRIPT = () => {
  const add = () => {
    if (document.getElementById("__demo_pointer")) return;
    const d = document.createElement("div");
    d.id = "__demo_pointer";
    d.innerHTML = '<svg width="22" height="22" viewBox="0 0 22 22"><path d="M3 2 L3 18 L7.5 13.8 L10.6 20.4 L13.4 19.1 L10.3 12.6 L16.5 12.4 Z" fill="#17171a" stroke="#fff" stroke-width="1.4" stroke-linejoin="round"/></svg>';
    d.setAttribute("style", "position:fixed;left:0;top:0;width:22px;height:22px;z-index:2147483647;pointer-events:none;transform:translate(-100px,-100px)");
    document.documentElement.appendChild(d);
    window.addEventListener("mousemove", (e) => { d.style.transform = `translate(${e.clientX - 3}px,${e.clientY - 2}px)`; }, true);
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", add); else add();
};

/** Move the mouse to an element's centre in visible steps, pause, then click it (or check a checkbox). */
export async function glideClick(page, locator, { check = false, pause = 350 } = {}) {
  await locator.scrollIntoViewIfNeeded();
  const b = await locator.boundingBox();
  if (b) await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 18 });
  await sleep(pause);
  if (check) await locator.check(); else await locator.click();
}

/** MP4 (H.264, 30 fps, no metadata) and a looping GIF from a recorded WebM, cutting [from, to] seconds. */
export function encodeDemo(webm, from, to, base, { gifWidth = 1280, gifFps = 12, colours = 128 } = {}) {
  const { execFileSync } = require("node:child_process");
  const ff = (args) => execFileSync("ffmpeg", ["-v", "error", "-y", ...args], { stdio: "inherit" });
  const trim = ["-ss", from.toFixed(2), "-to", to.toFixed(2), "-i", webm];
  ff([...trim, "-vf", "fps=30", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "24", "-preset", "slow", "-an",
      "-map_metadata", "-1", "-fflags", "+bitexact", "-flags:v", "+bitexact", "-movflags", "+faststart", `${base}.mp4`]);
  // re-mux without any metadata (the encoder tags survive the first pass)
  ff(["-i", `${base}.mp4`, "-map", "0", "-c", "copy", "-map_metadata", "-1", "-map_metadata:s", "-1", "-fflags", "+bitexact",
      "-flags:v", "+bitexact", "-movflags", "+faststart", `${base}.clean.mp4`]);
  require("node:fs").renameSync(`${base}.clean.mp4`, `${base}.mp4`);
  ff(["-i", `${base}.mp4`, "-vf", `fps=${gifFps},scale=${gifWidth}:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=${colours}:stats_mode=diff[p];` +
      "[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle", "-loop", "0", `${base}.gif`]);
}

// End-to-end runner: real Stata + stata-apps (HTTP test mode) + ext-apps basic-host + Playwright (Edge).
//
//   EXTAPPS_DIR   clone of modelcontextprotocol/ext-apps with examples/basic-host built
//                 (default: %TEMP%/stata-apps-g5b-extapps; never inside this repository)
//   E2E_PORT      MCP HTTP port (default 3091)
//
// Usage (from frontend/):  npm run build && npm run e2e
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, createWriteStream, rmSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { tmpdir } from "node:os";

const here = dirname(fileURLToPath(import.meta.url));
const repo = resolve(here, "../..");
const out = join(here, "_out");
mkdirSync(out, { recursive: true });
const extapps = process.env.EXTAPPS_DIR ?? join(process.env.TEMP ?? tmpdir(), "stata-apps-g5b-extapps");
const hostDir = join(extapps, "examples", "basic-host");
if (!existsSync(join(hostDir, "dist", "index.html"))) {
  console.error(`basic-host is not built in ${hostDir} (clone modelcontextprotocol/ext-apps, npm install and build there, then npm run build in examples/basic-host)`);
  process.exit(2);
}
const port = Number(process.env.E2E_PORT ?? 3091);
const py = join(repo, ".venv", "Scripts", "python.exe");

function start(name, cmd, args, opts) {
  const log = createWriteStream(join(out, `${name}.log`));
  const p = spawn(cmd, args, { ...opts, stdio: ["ignore", "pipe", "pipe"], windowsHide: true });
  p.stdout.pipe(log);
  p.stderr.pipe(log);
  p.on("exit", (code) => log.write(`\n[exit ${code}]\n`));
  return p;
}

async function waitHttp(url, ms) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    try {
      const r = await fetch(url, { method: "GET" });
      if (r.status < 500) return;
    } catch { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 300));
  }
  throw new Error(`timeout waiting for ${url}`);
}

const prefsFile = join(repo, "frontend", "e2e", "_out", "prefs-basic-host.json");
const exportDir = join(repo, "frontend", "e2e", "_out", "export");
mkdirSync(exportDir, { recursive: true });
rmSync(prefsFile, { force: true });
const server = start("server", py, ["-m", "stata_apps", "serve", "--http", String(port)], {
  cwd: repo,
  env: { ...process.env, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8", STATA_APPS_LOG_LEVEL: "INFO", STATA_APPS_DEV: "1",
         STATA_APPS_AUTO_OPEN: "off", STATA_APPS_CLIENT_LOG: join(out, "clients.log"),
         STATA_APPS_TEST_ORIGINS: "http://localhost:8080",
         // export dialog: "Browse…" answers this folder instead of showing the native folder window
         STATA_APPS_PICKER: `fake:${exportDir}`,
         // user preferences (C3.1) in a fresh test file, never the real %APPDATA%\stata-apps\prefs.json
         STATA_APPS_PREFS_FILE: prefsFile },
});
const tsx = join(extapps, "node_modules", ".bin", process.platform === "win32" ? "tsx.cmd" : "tsx");
const host = start("basic-host", tsx, ["serve.ts"], {
  cwd: hostDir, shell: process.platform === "win32",
  env: { ...process.env, SERVERS: JSON.stringify([`http://127.0.0.1:${port}/mcp`]) },
});

let code = 1;
try {
  await waitHttp(`http://127.0.0.1:${port}/mcp`, 30000);
  await waitHttp("http://localhost:8080/api/servers", 30000);
  const pw = spawn(process.platform === "win32" ? "npx.cmd" : "npx", ["playwright", "test", "-c", "e2e/playwright.config.ts", "e2e/lab.spec.ts"], {
    cwd: resolve(here, ".."), stdio: "inherit", shell: process.platform === "win32",
    env: { ...process.env, E2E_PORT: String(port), E2E_REPO: repo },
  });
  code = await new Promise((r) => pw.on("exit", r));
} catch (e) {
  console.error(e);
} finally {
  for (const p of [host, server]) {
    try {
      if (process.platform === "win32") spawn("taskkill", ["/F", "/T", "/PID", String(p.pid)], { stdio: "ignore" });
      else p.kill();
    } catch { /* ignore */ }
  }
}
process.exit(code ?? 1);

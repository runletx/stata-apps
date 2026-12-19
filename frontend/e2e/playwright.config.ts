import { defineConfig } from "@playwright/test";

// The specs compare panel numbers with the developer-only es_estimate tool and start test servers:
// both need STATA_APPS_DEV=1 (a normal install does not register them; see tests/test_release_surface.py).
process.env.STATA_APPS_DEV = "1";
// servers started by the specs never open a real browser nor write the user's clients.log
process.env.STATA_APPS_AUTO_OPEN = "off";
process.env.STATA_APPS_CLIENT_LOG ??= new URL("./_out/clients.log", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");

export default defineConfig({
  testDir: ".",
  testMatch: /.*\.spec\.ts/,
  timeout: 600_000,
  expect: { timeout: 60_000 },
  workers: 1,
  reporter: [["list"]],
  outputDir: "_out/test-results",
  // locally the installed Edge; in CI (E2E_CHANNEL unset there) Playwright's bundled Chromium
  // the panel follows the browser / host language; the regression specs assert the Chinese copy,
  // so they run in a Chinese locale (screens.spec.ts sets English per page for the reference comparisons)
  use: { channel: process.env.CI ? undefined : (process.env.E2E_CHANNEL ?? "msedge"), headless: true,
         viewport: { width: 1280, height: 1000 }, locale: "zh-CN" },
});

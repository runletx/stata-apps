// Copy the single-file builds into the Python package and report their sizes.
import { copyFileSync, mkdirSync, readFileSync, statSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
for (const name of ["event_study.html", "chart.html"]) {
  const src = resolve(here, "../dist", name);
  const dst = resolve(here, "../../src/stata_apps/ui", name);
  mkdirSync(dirname(dst), { recursive: true });
  copyFileSync(src, dst);
  const size = statSync(dst).size;
  const gz = gzipSync(readFileSync(dst)).length;
  console.log(`${name} -> ${dst}
  size ${(size / 1024).toFixed(1)} KB, gzip ${(gz / 1024).toFixed(1)} KB`);
}
// the panels embed an Inter subset (SIL OFL 1.1); its license text ships in the package next to them
const ofl = resolve(here, "../src/design/fonts/OFL-Inter.txt");
const oflDst = resolve(here, "../../src/stata_apps/licenses/OFL-1.1-Inter.txt");
mkdirSync(dirname(oflDst), { recursive: true });
copyFileSync(ofl, oflDst);
console.log(`OFL-Inter.txt -> ${oflDst}`);
// third-party license texts for the inlined libraries, from the installed versions
await import("./third-party-notices.mjs");

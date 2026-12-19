// Cut the recording of record_reference_host.mjs into docs/demo/main-reference-host.{mp4,gif,png}.
//   node scripts/demo/cut_reference_host.mjs [rec-dir]      (ffmpeg on PATH)
// Keeps every action and the panel's own "Estimating…" state; only pauses written into the script (waiting for a
// tool result, the language menu, scrolling back to the next control) are shortened. Segments are relative to the
// marks the recorder wrote (seconds from the start of video.webm).
import { execFileSync } from "node:child_process";
import { copyFileSync, readFileSync, statSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const REC = resolve(process.argv[2] ?? join(REPO, "frontend", "e2e", "_out", "reference-host"));
const OUT = join(REPO, "docs", "demo");
const m = Object.fromEntries(JSON.parse(readFileSync(join(REC, "marks.json"), "utf8")).marks.map((x) => [x.name, x.t]));

const seg = [
  [m.run - 1.4, m.run + 0.2],        // fill stata_run (synthetic panel code) and call it
  [m.run + 0.2, m.run + 2.4],        // its result card appears
  [m["es-call"] - 1.5, m.panel],     // call stata_event_study; the panel opens and Stata estimates
  [m.panel, m.panel + 2.0],          // first result
  [m.en + 0.3, m.pinned],                  // scroll to the actions, pin the baseline
  [m.pinned, m["x-done"]],           // open model settings, tick x: Stata re-estimates
  [m["x-done"], m["x-done"] + 3.5],  // sample-change notice against the baseline
  [m.z - 1.7, m["z-done"] + 0.6],    // tick z: Stata re-estimates again
  [m["z-done"] + 0.6, m["z-done"] + 5.2],  // second sample-change notice
];
const parts = seg.map(([a, b], i) => `[0:v]trim=start=${a.toFixed(2)}:end=${b.toFixed(2)},setpts=PTS-STARTPTS[v${i}]`);
const cat = `${seg.map((_, i) => `[v${i}]`).join("")}concat=n=${seg.length}:v=1:a=0[c]`;
const total = seg.reduce((s, [a, b]) => s + b - a, 0);
console.log(`segments ${seg.length}, total ${total.toFixed(2)} s`);

const src = join(REC, "video.webm");
const mp4 = join(OUT, "main-reference-host.mp4"), gif = join(OUT, "main-reference-host.gif"), png = join(OUT, "main-reference-host.png");
const ff = (args) => execFileSync("ffmpeg", ["-v", "error", "-y", ...args], { stdio: "inherit" });
ff(["-i", src, "-filter_complex", `${parts.join(";")};${cat};[c]fps=30[o]`, "-map", "[o]", "-c:v", "libx264",
    "-pix_fmt", "yuv420p", "-crf", "24", "-preset", "slow", "-movflags", "+faststart", "-an", mp4]);
ff(["-i", mp4, "-vf", "fps=12,scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];" +
    "[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle", "-loop", "0", gif]);
copyFileSync(join(REC, "last.png"), png);
for (const f of [mp4, gif, png]) console.log(f.split(/[\\/]/).pop(), (statSync(f).size / 1048576).toFixed(2), "MB");

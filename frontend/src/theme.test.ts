// WCAG AA contrast of the design tokens, light and dark.
import { describe, expect, it } from "vitest";
// @ts-ignore node builtin (vitest runs in node; this project has no @types/node). Vitest stubs CSS imports.
import { readFileSync } from "node:fs";

const css: string = readFileSync(new URL("./design/tokens.css", import.meta.url), "utf8");

function block(selector: string): Record<string, string> {
  const i = css.indexOf(selector + " {");
  if (i < 0) throw new Error(`no block ${selector} in ${JSON.stringify(css.slice(0, 120))}`);
  const body = css.slice(i + selector.length + 2, css.indexOf("}", i));
  const out: Record<string, string> = {};
  for (const m of body.matchAll(/--([a-z0-9-]+):\s*(#[0-9a-fA-F]{6})/g)) out[m[1]] = m[2].toLowerCase();
  return out;
}

function lum(hex: string): number {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}

export function contrast(a: string, b: string): number {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}

// [foreground, background, minimum]: 4.5 for text, 3 for control boundaries and large/bold UI marks
const PAIRS: [string, string, number][] = [
  ["text", "bg", 4.5], ["text", "bg-subtle", 4.5], ["text", "bg-raised", 4.5], ["text", "bg-hover", 4.5],
  ["text-2", "bg", 4.5], ["text-2", "bg-subtle", 4.5], ["text-2", "bg-raised", 4.5],
  ["text-3", "bg", 4.5], ["text-3", "bg-subtle", 4.5], ["text-3", "bg-raised", 4.5],
  ["accent", "bg", 4.5], ["accent", "bg-raised", 4.5], ["accent", "accent-weak", 4.5], ["on-primary", "primary", 4.5],
  ["err", "err-bg", 4.5], ["warn", "warn-bg", 4.5], ["info", "info-bg", 4.5], ["ok", "ok-bg", 4.5],
  ["err", "bg", 4.5], ["warn", "bg", 4.5], ["info", "bg", 4.5], ["ok", "bg", 4.5],
  ["mock-ink", "mock", 4.5],
  ["chart-text", "bg-raised", 4.5], ["chart-main", "bg-raised", 3], ["chart-base", "bg-raised", 3],
  ["control-border", "bg", 3], ["control-border", "bg-raised", 3], ["focus", "bg", 3], ["focus", "bg-raised", 3],
  // controls: segmented control (text on the track and on the selected thumb), switch and checkbox
  ["text-2", "seg-track", 4.5], ["text", "seg-thumb", 4.5], ["switch-off", "bg-subtle", 3], ["accent", "bg-subtle", 3],
  ["control-border", "bg-subtle", 3], ["text-3", "bg-hover", 4.5], ["accent", "bg-hover", 4.5],
  // pills, the pre-trend well, chart text on the post-treatment wash, the canvas behind cards
  ["text", "bg-well", 4.5], ["text-2", "bg-well", 4.5], ["text-3", "bg-well", 4.5], ["chart-text", "chart-post", 4.5],
  ["chart-region", "bg-raised", 4.5], ["chart-main", "chart-post", 3], ["chart-base", "chart-post", 3],
  ["text", "canvas", 4.5], ["text-3", "canvas", 4.5], ["warn", "bg-well", 4.5], ["accent", "bg-well", 4.5],
];

describe("design tokens meet WCAG AA", () => {
  for (const [name, sel] of [["light", ":root"], ["dark", ':root[data-theme="dark"]']] as const) {
    it(name, () => {
      const t = block(sel);
      const bad = PAIRS.filter(([f, b]) => t[f] && t[b] ? false : true).map(([f, b]) => `missing ${f}/${b}`);
      expect(bad).toEqual([]);
      const fails = PAIRS.map(([f, b, min]) => ({ pair: `${f} on ${b}`, ratio: Math.round(contrast(t[f], t[b]) * 100) / 100, min }))
        .filter((r) => r.ratio < r.min);
      expect(fails).toEqual([]);
    });
  }

  it("the OS dark block equals the host dark block", () => {
    const host = block(':root[data-theme="dark"]');
    const os = block(':root:not([data-theme="light"])');
    expect(os).toEqual(host);
  });
});

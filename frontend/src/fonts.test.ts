// the panel draws its interface font without the host (embedded Inter subset + complete system stacks),
// and reads the host theme from hostContext.theme or, failing that, from the host's background variable.
import { describe, expect, it } from "vitest";
// @ts-ignore node builtin (vitest runs in node; this project has no @types/node)
import { readFileSync, statSync } from "node:fs";
import { hostTheme } from "./design/theme";

const tokens: string = readFileSync(new URL("./design/tokens.css", import.meta.url), "utf8");
const fonts: string = readFileSync(new URL("./design/fonts.css", import.meta.url), "utf8");
const stack = (name: string) => {
  const m = tokens.match(new RegExp(`\\n\\s*${name}:([^;]+);`));
  if (!m) throw new Error(`no ${name}`);
  return m[1].replace(/\s+/g, " ").trim();
};

describe("interface fonts without the host", () => {
  it("embeds an Inter subset as a local woff2 (inlined by the single-file build), no font URL", () => {
    expect(fonts).toMatch(/font-family: "stata-apps Inter"/);
    expect(fonts).toMatch(/src: url\("\.\/fonts\/inter-sa\.woff2"\) format\("woff2"\)/);
    expect(fonts).toMatch(/font-weight: 400 700/);
    expect(fonts).not.toMatch(/https?:|@import/);
    const size = statSync(new URL("./design/fonts/inter-sa.woff2", import.meta.url)).size;
    expect(size).toBeGreaterThan(60_000);
    expect(size).toBeLessThan(160_000);          // volume budget: the woff2 goes into both panels as base64 (~105 KB)
    const lic: string = readFileSync(new URL("./design/fonts/OFL-Inter.txt", import.meta.url), "utf8");
    expect(lic).toMatch(/SIL Open Font License, Version 1\.1/);
  });
  it("the embedded face covers Latin, Greek, Cyrillic, digits, the true minus and Stata's symbols but never CJK", () => {
    const range = fonts.match(/unicode-range:([^;]+);/)![1];
    const spans = range.split(",").map((r) => r.trim().replace(/^U\+/, "").split("-").map((h) => parseInt(h, 16)));
    const has = (cp: number) => spans.some(([a, b]) => cp >= a && cp <= (b ?? a));
    for (const ch of "Aa09%(),.:;?-–—−±×÷≤≥≈≠√∞∑²³¹⁰₀€£¥αβσΣΩжЖẤệăŁ…‰′″→↑▲●") expect(has(ch.codePointAt(0)!), ch).toBe(true);
    for (const ch of "中文，。：；、（）「」《》　") expect(has(ch.codePointAt(0)!), ch).toBe(false);
    expect(spans.every(([a, b]) => (b ?? a) < 0x2e80)).toBe(true);   // nothing from the CJK blocks
  });
  it("body / display stacks: embedded Inter first, then system Latin, the Chinese faces before system-ui", () => {
    const cjk = stack("--font-cjk");
    for (const f of ['"PingFang SC"', '"Microsoft YaHei"', '"Noto Sans SC"', '"Noto Sans CJK SC"', '"Source Han Sans SC"']) expect(cjk).toContain(f);
    for (const name of ["--font", "--font-display"]) {
      const s = stack(name);
      expect(s.startsWith('"stata-apps Inter", "Inter"')).toBe(true);
      expect(s).toContain('"Segoe UI"');
      expect(s.indexOf("var(--font-cjk)")).toBeGreaterThan(0);
      expect(s.indexOf("var(--font-cjk)")).toBeLessThan(s.indexOf("system-ui"));
      expect(s.endsWith("sans-serif")).toBe(true);
      expect(s).not.toMatch(/var\(--font-sans|var\(--color-/);   // never a host style variable
    }
    const mono = stack("--font-mono");
    expect(mono).toMatch(/Consolas/);
    expect(mono.endsWith("monospace")).toBe(true);
  });
});

describe("hostTheme", () => {
  it("uses hostContext.theme when given", () => {
    expect(hostTheme({ theme: "dark" })).toBe("dark");
    expect(hostTheme({ theme: "light", styles: { variables: { "--color-background-primary": "#000" } } })).toBe("light");
  });
  it("falls back to the host background colour when only style variables come", () => {
    expect(hostTheme({ styles: { variables: { "--color-background-primary": "#1e1e1e" } } })).toBe("dark");
    expect(hostTheme({ styles: { variables: { "--color-background-primary": "#ffffff" } } })).toBe("light");
    expect(hostTheme({ styles: { variables: { "--color-background-primary": "rgb(24, 24, 27)" } } })).toBe("dark");
  });
  it("says nothing when the host says nothing (the OS preference applies)", () => {
    expect(hostTheme(null)).toBeNull();
    expect(hostTheme({})).toBeNull();
    expect(hostTheme({ styles: { variables: { "--color-background-primary": "light-dark(#fff, #000)" } } })).toBeNull();
    expect(hostTheme({ theme: "sepia" })).toBeNull();
  });
});

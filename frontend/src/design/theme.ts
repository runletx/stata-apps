// Theme plumbing for the design tokens in ./tokens.css.
//  - MCP Apps: the host context carries "light" | "dark" -> data-theme on <html> (wins over the OS).
//  - Companion browser: no host theme -> the CSS follows prefers-color-scheme.
// The panel chart (ECharts, canvas) cannot read CSS variables by itself: it asks token() and re-renders on
// onThemeChange().
import { useEffect, useState } from "react";
import "./tokens.css";

export type Theme = "light" | "dark";

/** Apply the host's theme (null: follow the OS again). */
export function applyTheme(theme: Theme | null | undefined): void {
  const el = document.documentElement;
  if (theme === "light" || theme === "dark") el.setAttribute("data-theme", theme);
  else el.removeAttribute("data-theme");
}

export function currentTheme(): Theme {
  const t = document.documentElement.getAttribute("data-theme");
  if (t === "light" || t === "dark") return t;
  return typeof matchMedia === "function" && matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

/** Value of a CSS custom property on <html>, e.g. token("--chart-main"). */
export function token(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/** Calls back on a host theme change (data-theme) or an OS change; returns the unsubscribe function. */
export function onThemeChange(cb: (t: Theme) => void): () => void {
  const fire = () => cb(currentTheme());
  const mo = new MutationObserver(fire);
  mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  const mq = typeof matchMedia === "function" ? matchMedia("(prefers-color-scheme: dark)") : null;
  mq?.addEventListener?.("change", fire);
  return () => {
    mo.disconnect();
    mq?.removeEventListener?.("change", fire);
  };
}

/** Theme from the host context. `ctx.theme` when given; else, when the host only sends its style
 *  variables, the lightness of its background colour (`--color-background-primary`, may be `light-dark(a, b)`);
 *  else null (the panel keeps following the OS). Host fonts and colours are not adopted: the design system
 *  draws the panel the same in every host. */
export function hostTheme(ctx: any): Theme | null {
  if (ctx?.theme === "light" || ctx?.theme === "dark") return ctx.theme;
  const bg = ctx?.styles?.variables?.["--color-background-primary"];
  if (typeof bg !== "string" || /light-dark\(/i.test(bg)) return null;
  const m = bg.trim().match(/^#([0-9a-f]{3}|[0-9a-f]{6})$/i) ?? null;
  let rgb: number[] | null = null;
  if (m) {
    const h = m[1].length === 3 ? m[1].split("").map((c) => c + c).join("") : m[1];
    rgb = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16));
  } else {
    const r = bg.match(/^rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)/i);
    if (r) rgb = [Number(r[1]), Number(r[2]), Number(r[3])];
  }
  if (!rgb) return null;
  const y = (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255;
  return y < 0.5 ? "dark" : "light";
}

/** Apply what the host context says about the theme (see hostTheme); nothing when it says nothing. */
export function applyHostContextTheme(ctx: any): void {
  const t = hostTheme(ctx);
  if (t) applyTheme(t);
}

/** True once the embedded interface font (fonts.css) is ready; canvas charts redraw then, since a canvas
 *  cannot swap fonts by itself. True at once where the Font Loading API is missing. */
export function useFontsReady(): boolean {
  const fonts: any = typeof document !== "undefined" ? (document as any).fonts : null;
  const [ok, setOk] = useState<boolean>(!fonts || fonts.status === "loaded");
  useEffect(() => {
    if (ok || !fonts) return;
    let live = true;
    Promise.resolve(fonts.load?.('14px "stata-apps Inter"')).catch(() => null).then(() => fonts.ready).finally(() => { if (live) setOk(true); });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return ok;
}

/** React hook: the theme in effect now (re-renders on change). */
export function useTheme(): Theme {
  const [t, setT] = useState<Theme>(currentTheme);
  useEffect(() => onThemeChange(setT), []);
  return t;
}

// Chart Kit colours: the panel charts read the design tokens (light / dark), never hard-coded hues.
// Colour tells series apart (brand indigo = the current model, neutral grey = the baseline / comparison);
// it never says whether a result is good or bad (DESIGN_SYSTEM.md).
import { token } from "../design/theme";

export interface ChartColors {
  axis: string;
  grid: string;
  ref: string;
  text: string;
  region: string;
  post: string;
  band: string;
  bg: string;
  tooltipBg: string;
  border: string;
  font: string;
}

export const LIGHT: ChartColors = { axis: "#666b7a", grid: "#e5e7eb", ref: "#9ca3af", text: "#4b4f5c", region: "#6b7080",
  post: "rgba(91, 87, 230, 0.05)", band: "rgba(91, 87, 230, 0.14)", bg: "#ffffff", tooltipBg: "#ffffff", border: "#e5e7eb",
  font: "system-ui, sans-serif" };

/** Colours of a panel chart from the design tokens (theme in effect now). */
export function chartColors(): ChartColors {
  const t = (n: string, d: string) => token(n) || d;
  return { axis: t("--chart-axis", LIGHT.axis), grid: t("--chart-grid", LIGHT.grid), ref: t("--chart-ref", LIGHT.ref),
    text: t("--chart-text", LIGHT.text), region: t("--chart-region", LIGHT.region), post: t("--chart-post-fill", LIGHT.post),
    band: t("--chart-main-band", LIGHT.band), bg: t("--bg-raised", LIGHT.bg), tooltipBg: t("--chart-tooltip-bg", LIGHT.tooltipBg),
    border: t("--border", LIGHT.border), font: t("--font", LIGHT.font) };
}

export type Palette = "blue" | "green" | "mono";
/** Main (current model) and comparison (baseline / other model) colours, current theme. "blue" = brand indigo
 *  (the default); green / mono only re-colour the current series, never by result. */
export function paletteColors(p: Palette): { main: string; base: string; band: string } {
  const main = { blue: token("--chart-main") || "#5b57e6", green: token("--chart-main-green") || "#1d7a4d",
                 mono: token("--chart-main-mono") || "#17171a" }[p];
  const band = p === "blue" ? token("--chart-main-band") || LIGHT.band : `color-mix(in srgb, ${main} 14%, transparent)`;
  return { main, base: token("--chart-base") || "#858b98", band };
}

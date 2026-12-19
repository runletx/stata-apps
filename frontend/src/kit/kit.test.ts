// Heat-cell scale (shared Chart Kit primitive) and Kit copy.
import { describe, expect, it } from "vitest";
import { contrast, HEAT_STOPS, heatColor, inkOn, legendStops } from "../chartkit/heat";
import { KIT_STRINGS } from "./i18n";

describe("heat scale", () => {
  it("is centred on zero: negative brown, zero neutral, positive indigo", () => {
    for (const t of ["light", "dark"] as const) {
      const s = HEAT_STOPS[t];
      expect(heatColor(0, s)).toBe(s[3]);
      expect(heatColor(-1, s)).toBe(s[0]);
      expect(heatColor(1, s)).toBe(s[6]);
      expect(heatColor(2, s)).toBe(s[6]);
      expect(heatColor(null, s)).toBeNull();
    }
  });
  it("every cell colour has readable ink (WCAG AA 4.5:1) in light and dark", () => {
    for (const t of ["light", "dark"] as const) {
      for (let v = -1; v <= 1.0001; v += 0.05) {
        const bg = heatColor(v, HEAT_STOPS[t])!;
        expect(contrast(bg, inkOn(bg)), `${t} ${v.toFixed(2)} ${bg}`).toBeGreaterThanOrEqual(4.5);
      }
    }
  });
  it("legend runs from −1 to +1", () => {
    const l = legendStops(HEAT_STOPS.light, 5);
    expect(l[0]).toBe(HEAT_STOPS.light[0]);
    expect(l[4]).toBe(HEAT_STOPS.light[6]);
  });
});

describe("Kit copy", () => {
  it("has the same keys in English and Chinese", () => {
    expect(Object.keys(KIT_STRINGS.zh).sort()).toEqual(Object.keys(KIT_STRINGS.en).sort());
  });
});

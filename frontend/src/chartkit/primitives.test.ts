// Chart primitives of the Kit base: horizontal point + interval, category axis, four overlay styles,
// in the interactive Chart Kit and in the paper-figure SVG. Two-series behaviour (Event Study) is unchanged.
import { describe, expect, it } from "vitest";
import { categoryAxis, errorBarSeries, lineType, pointSeries, SERIES_STYLES } from "./series";
import { categoryAxisY, errorBarH, FIG_STYLES, figStyle, marker, plotFrame } from "../pubfig";

const c: any = { axis: "#666", text: "#333", font: "sans-serif" };

describe("Chart Kit primitives", () => {
  it("has four overlay styles told apart by line and marker", () => {
    expect(SERIES_STYLES).toHaveLength(4);
    expect(new Set(SERIES_STYLES.map((s) => `${s.line}/${s.symbol}`)).size).toBe(4);
    expect(lineType("dashdot")).toEqual([6, 2, 1.5, 2]);
    expect(FIG_STYLES).toHaveLength(4);
    expect(figStyle(1).marker).toBe("triangle");
    expect(new Set(FIG_STYLES.map((s) => s.marker)).size).toBe(4);
  });
  it("draws horizontal intervals with vertical caps", () => {
    const s: any = errorBarSeries("m", [[0, -1, 2]], "#000", { orientation: "h", cap: 3 });
    const api = { value: (i: number) => [0, -1, 2][i], coord: ([x, y]: number[]) => [x * 10, y * 10] };
    const g = s.renderItem({}, api);
    const [bar, capL, capR] = g.children;
    expect(bar.shape).toEqual({ x1: -10, y1: 0, x2: 20, y2: 0 });
    expect(capL.shape.x1).toBe(capL.shape.x2);
    expect(capR.shape.x1).toBe(20);
    // vertical stays as before
    const v: any = errorBarSeries("m", [[0, -1, 2]], "#000", { cap: 0 });
    expect(v.renderItem({}, api).children[0].shape).toEqual({ x1: 0, y1: 20, x2: 0, y2: -10 });
  });
  it("drops missing points and builds a category axis", () => {
    expect(pointSeries("m", [[1, 0], [null, 1]], "#000", 3, { orientation: "h" }).data).toEqual([[1, 0]]);
    expect(categoryAxis(c, ["a", "b"], { inverse: true })).toMatchObject({ type: "category", data: ["a", "b"], inverse: true });
  });
  it("paper figure: diamond / square markers, horizontal interval, category labels", () => {
    const f = plotFrame({ size: "single", x: { min: -1, span: 2 }, yMin: 0, yMax: 3, yTicks: [0, 1, 2, 3], decimals: 0, notes: 0 });
    expect(marker(f, "diamond", 10, 10, "#000", "#000", "")).toContain("<path");
    expect(marker(f, "square", 10, 10, "#fff", "#000", "")).toContain("<rect");
    const p = errorBarH(f, f.Y(1), -0.5, 0.5, figStyle(2), 'data-k="1"');
    expect(p).toContain(`M${f.X(-0.5)} ${f.Y(1)} H${f.X(0.5)}`);
    const t = categoryAxisY(f, [{ y: f.Y(1), label: "Treat × Post" }]).join("");
    expect(t).toContain("Treat × Post");
  });
});

// Chart Kit series builders (ECharts option fragments) for coefficient-style charts: point estimates with
// refined confidence intervals, several models overlaid (told apart by line pattern AND marker shape, not only
// colour), hollow reference points, reference lines (zero, treatment onset / any x), shaded regions (e.g.
// post-treatment) with small-caps labels, axes and the tooltip. Generic: event studies, regression coefficient
// plots, DID estimator comparisons, placebo or heterogeneity plots all reduce to "x, estimate, lo, hi" per model.
// Look: current model in brand indigo with a soft CI band behind a crisp capped bar, comparison in
// neutral grey (thinner, dashed, triangles), dashed zero line, quiet horizontal grid only.
import type { ChartColors } from "./colors";

/** Per overlay index: 0 = solid line + circle, 1 = dashed + triangle, 2 = dotted + diamond, ... */
export const SERIES_STYLES = [
  { symbol: "circle", size: 9, refSize: 10, line: "solid", width: 2, dash: undefined, bar: 1.6, cap: 0 },
  { symbol: "triangle", size: 8, refSize: 9, line: "dashed", width: 1.25, dash: "4 3", bar: 1.1, cap: 3 },
  { symbol: "diamond", size: 8, refSize: 9, line: "dotted", width: 1.25, dash: "1.5 2.5", bar: 1.1, cap: 3 },
  { symbol: "rect", size: 7, refSize: 8, line: "dashdot", width: 1.25, dash: "6 2 1.5 2", bar: 1.1, cap: 3 },
] as const;
/** ECharts line type of a style (dash arrays for the patterned ones). */
export const lineType = (line: string) =>
  line === "dashed" ? [4, 3] : line === "dotted" ? [1.5, 2.5] : line === "dashdot" ? [6, 2, 1.5, 2] : "solid";
export const seriesStyle = (i: number) => SERIES_STYLES[Math.min(i, SERIES_STYLES.length - 1)];

/** Horizontal dodge of overlaid models so their intervals do not overlap. */
export const dodge = (i: number, step = 0.14) => i * step;

/** Confidence intervals: data = [x, lo, hi][]. A crisp vertical bar (capped when `cap` > 0) and, when `band`
 *  is given, a soft narrow band of the same span behind it (the "refined" CI of the reference design). */
export function errorBarSeries(name: string, data: (number | null)[][], color: string,
  o: { cap?: number; width?: number; band?: string; bandW?: number; orientation?: "v" | "h" } = {}) {
  if (o.orientation === "h") return errorBarSeriesH(name, data, color, o);
  const cap = o.cap ?? 4;
  const lw = o.width ?? 1.25;
  return {
    type: "custom" as const,
    name,
    data,
    z: 2,
    silent: true,
    renderItem: (_params: any, api: any) => {
      const x = api.value(0);
      const top = api.coord([x, api.value(2)]);
      const bot = api.coord([x, api.value(1)]);
      const style = { stroke: color, lineWidth: lw, lineCap: "round" };
      const children: any[] = [];
      if (o.band) {
        const w = o.bandW ?? 7;
        children.push({ type: "rect", shape: { x: top[0] - w / 2, y: top[1], width: w, height: bot[1] - top[1], r: 2 },
          style: { fill: o.band }, z2: 0 });
      }
      children.push({ type: "line", shape: { x1: top[0], y1: top[1], x2: bot[0], y2: bot[1] }, style, z2: 1 });
      if (cap > 0) {
        children.push({ type: "line", shape: { x1: top[0] - cap, y1: top[1], x2: top[0] + cap, y2: top[1] }, style, z2: 1 });
        children.push({ type: "line", shape: { x1: bot[0] - cap, y1: bot[1], x2: bot[0] + cap, y2: bot[1] }, style, z2: 1 });
      }
      return { type: "group", children };
    },
  };
}

/** Horizontal intervals (coefficient plots with the variable names on the y axis): data = [y, lo, hi][], where y is a
 *  category index (category y axis) or a value. Caps are vertical ticks at both ends. */
function errorBarSeriesH(name: string, data: (number | null)[][], color: string,
  o: { cap?: number; width?: number; band?: string; bandW?: number }) {
  const cap = o.cap ?? 4;
  const lw = o.width ?? 1.25;
  return {
    type: "custom" as const, name, data, z: 2, silent: true,
    encode: { y: 0, x: [1, 2] },
    renderItem: (_params: any, api: any) => {
      const y = api.value(0);
      const left = api.coord([api.value(1), y]);
      const right = api.coord([api.value(2), y]);
      const style = { stroke: color, lineWidth: lw, lineCap: "round" };
      const children: any[] = [];
      if (o.band) {
        const w = o.bandW ?? 7;
        children.push({ type: "rect", shape: { x: left[0], y: left[1] - w / 2, width: right[0] - left[0], height: w, r: 2 }, style: { fill: o.band }, z2: 0 });
      }
      children.push({ type: "line", shape: { x1: left[0], y1: left[1], x2: right[0], y2: right[1] }, style, z2: 1 });
      if (cap > 0) {
        children.push({ type: "line", shape: { x1: left[0], y1: left[1] - cap, x2: left[0], y2: left[1] + cap }, style, z2: 1 });
        children.push({ type: "line", shape: { x1: right[0], y1: right[1] - cap, x2: right[0], y2: right[1] + cap }, style, z2: 1 });
      }
      return { type: "group", children };
    },
  };
}

/** Unconnected point estimates of overlay i (coefficient plots). Vertical: data = [x, est][]; horizontal: [est, y][]
 *  (y = category index). null = no point (never drawn as 0). */
export function pointSeries(name: string, data: (number | null)[][], color: string, i: number, o: { orientation?: "v" | "h"; bg?: string } = {}) {
  const st = seriesStyle(i);
  return {
    type: "scatter" as const, name, data: data.filter((d) => d.every((x) => x != null)), symbol: st.symbol, symbolSize: st.size,
    itemStyle: i === 0 && o.bg ? { color, borderColor: o.bg, borderWidth: 1.5 } : { color }, z: i === 0 ? 4 : 3,
    encode: { x: 0, y: 1 }, emphasis: { disabled: true },  // vertical [x, est], horizontal [est, y]
  };
}

/** Category axis (variable names, models): ticks between categories, labels in the chart text colour. */
export const categoryAxis = (c: ChartColors, labels: string[], o: { inverse?: boolean } = {}) => ({
  type: "category" as const, data: labels, inverse: o.inverse ?? false,
  axisLine: { lineStyle: { color: c.axis, width: 1 } },
  axisTick: { alignWithLabel: true, lineStyle: { color: c.axis } },
  axisLabel: { color: c.text, fontSize: 12, fontFamily: c.font },
  splitLine: { show: false },
});

/** Reference lines (drawn once, under the data): horizontal at each y (dashed by default, like the
 *  reference design), dashed vertical at each x. */
export function refLines(c: ChartColors, o: { y?: number[]; x?: number[]; ySolid?: boolean }) {
  return {
    silent: true, symbol: "none", label: { show: false },
    data: [
      ...(o.y ?? []).map((y) => ({ yAxis: y, lineStyle: { color: c.ref, type: o.ySolid ? "solid" : [5, 4], width: 1 } })),
      ...(o.x ?? []).map((x) => ({ xAxis: x, lineStyle: { color: c.ref, type: [4, 4], width: 1 } })),
    ],
  };
}

/** Shaded x regions with an upper-case label above the plot (e.g. PRE-TREATMENT / POST-TREATMENT). A region
 *  without `fill` is only labelled. Attach as `markArea` of one series. */
export function regions(c: ChartColors, rs: { from: number; to: number; label?: string; fill?: string }[], showLabels = true) {
  return {
    silent: true,
    data: rs.map((r) => [
      { xAxis: r.from, itemStyle: { color: r.fill ?? "transparent" },
        label: { show: showLabels && !!r.label, formatter: r.label ?? "", position: "top", distance: 10, color: c.region,
                 fontSize: 13, fontWeight: 400, fontFamily: c.font } },
      { xAxis: r.to },
    ]),
  };
}

/** Connected point estimates of overlay i; null y = gap (a missing estimate is never bridged or drawn as 0). */
export function estimateSeries(name: string, data: (number | null)[][], color: string, i: number,
  extra?: { markLine?: object; markArea?: object; bg?: string }) {
  const st = seriesStyle(i);
  return {
    type: "line" as const,
    name,
    data,
    connectNulls: false,
    showSymbol: true,
    symbol: st.symbol,
    symbolSize: st.size,
    itemStyle: i === 0 && extra?.bg ? { color, borderColor: extra.bg, borderWidth: 1.5 } : { color },
    lineStyle: { color, width: st.width, type: lineType(st.line) },
    emphasis: { disabled: true },
    z: i === 0 ? 4 : 3,
    markLine: extra?.markLine,
    markArea: extra?.markArea,
  };
}

/** Hollow markers (a normalised reference point, e.g. the base period), optional text label. */
export function hollowPointSeries(name: string, data: number[][], color: string, i: number, c: ChartColors, label?: string) {
  const st = seriesStyle(i);
  return {
    type: "scatter" as const,
    name,
    data,
    symbol: st.symbol,
    symbolSize: st.refSize,
    itemStyle: { color: c.bg, borderColor: color, borderWidth: 1.75 },
    label: label ? { show: true, position: "top", distance: 10, formatter: label, color: c.text, fontSize: 11,
                     backgroundColor: c.bg, padding: [1, 4], borderRadius: 3 } : undefined,
    z: 5,
  };
}

/** Shared axis styling (lines, ticks, name). */
export const axisBase = (c: ChartColors) => ({
  axisLine: { onZero: false, lineStyle: { color: c.axis, width: 1 } },
  axisTick: { lineStyle: { color: c.axis } },
  nameTextStyle: { color: c.text, fontSize: 14, fontFamily: c.font },
});

/** Axis-triggered tooltip in the design system's look (tabular numbers). */
export const tooltip = (c: ChartColors, formatter: (items: any[]) => string) => ({
  trigger: "axis",
  axisPointer: { type: "line", lineStyle: { color: c.ref, type: [3, 3] } },
  backgroundColor: c.tooltipBg,
  borderColor: c.border,
  padding: [8, 10],
  textStyle: { color: c.text, fontSize: 12, fontFamily: c.font },
  extraCssText: "box-shadow: 0 6px 20px rgba(0,0,0,.12); border-radius: 10px; font-variant-numeric: tabular-nums;",
  formatter,
});

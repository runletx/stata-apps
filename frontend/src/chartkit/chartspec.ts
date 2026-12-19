// Chart Kit: ChartSpec -> ECharts option, a pure function of (spec, view, colours, lang). Every number comes from the
// spec (computed by Stata); this file only maps them to marks. No statistics, no binning and no smoothing here:
// lines are straight segments between Stata's values (`smooth: false` everywhere, tested), fitted curves and their
// bands are Stata's points. Colour tells series apart (indigo, then neutral greys) and never judges a result.
import { token } from "../design/theme";
import type { ChartView, Layer, PointIntervalSpec, Txt, XYSpec } from "../kit/types";
import type { ChartColors } from "./colors";
import { axisBase, lineType, pointSeries, seriesStyle, errorBarSeries } from "./series";
import { bandLayerSeries, mix, spikeSeries, withAlpha } from "./chartB";
import { catColors } from "./categorical";

export interface KitColors extends ChartColors { series: string[]; bandSoft: string; barEdge: string; cat?: string[] }

/** Series colours from the tokens: indigo (current), then three neutral greys. */
export function kitColors(c: ChartColors): KitColors {
  const t = (n: string, d: string) => token(n) || d;
  return { ...c, series: [t("--chart-main", "#5b57e6"), t("--chart-base", "#858b98"), t("--chart-s2", "#3f4350"), t("--chart-s3", "#b3b7c2")],
    bandSoft: "color-mix(in srgb, " + t("--chart-base", "#858b98") + " 18%, transparent)", barEdge: c.bg, cat: catColors() };
}

const pick = (t: Txt | null | undefined, lang: "en" | "zh") => (t ? t[lang] || t.en : "");
const colorOf = (c: KitColors, style: number) => c.series[Math.min(Math.max(style, 0), 3)];

/** Number for tooltips / axis labels: up to 4 significant digits, true minus sign. */
export function fmtNum(v: number | null | undefined, digits = 4): string {
  if (v == null || !Number.isFinite(v)) return "—";
  const a = Math.abs(v);
  let s: string;
  if (a !== 0 && (a >= 1e6 || a < 1e-4)) s = v.toExponential(2);
  else if (Number.isInteger(v)) s = v.toLocaleString("en-US");
  else s = Number(v.toPrecision(digits)).toString();
  return s.replace("-", "−");
}

/** Band (x, lo, hi) as one filled polygon: upper edge left to right, lower edge back. */
export function bandSeries(name: string, pts: [number, number, number][], fill: string) {
  return {
    type: "custom" as const, name, data: pts.map((p) => [p[0], p[1], p[2]]), silent: true, z: 1, clip: true,
    encode: { x: 0, y: [1, 2] },
    renderItem: (params: any, api: any) => {
      if (params.dataIndex !== 0 || pts.length < 2) return null;
      const up = pts.map((p) => api.coord([p[0], p[2]]));
      const lo = pts.slice().reverse().map((p) => api.coord([p[0], p[1]]));
      return { type: "polygon", shape: { points: [...up, ...lo] }, style: { fill, stroke: "none" } };
    },
  };
}

/** Histogram bins: rectangles from x0 to x1 (Stata's edges), height y, adjacent (no gaps). */
export function rectSeries(name: string, bars: { x0: number; x1: number; y: number }[], fill: string, edge: string) {
  return {
    type: "custom" as const, name, data: bars.map((b) => [b.x0, b.x1, b.y]), z: 2, clip: true,
    encode: { x: [0, 1], y: 2 },
    renderItem: (_p: any, api: any) => {
      const a = api.coord([api.value(0), api.value(2)]);
      const b = api.coord([api.value(1), 0]);
      return { type: "rect", shape: { x: a[0], y: a[1], width: b[0] - a[0], height: b[1] - a[1] },
        style: { fill, stroke: edge, lineWidth: 1 } };
    },
  };
}

/** Category bars of series j of n (side by side), optional interval whisker. data = [catIndex, y, lo, hi]. */
export function barSeries(name: string, data: (number | null)[][], fill: string, j: number, n: number, o: { ci: boolean; ink: string; edge: string; horizontal?: boolean }) {
  return {
    type: "custom" as const, name, data: data.filter((d) => d[1] != null), z: 2,
    encode: o.horizontal ? { y: 0, x: [1, 2, 3] } : { x: 0, y: [1, 2, 3] },
    renderItem: (_p: any, api: any) => {
      const cat = api.value(0);
      const band = (o.horizontal ? api.size([0, 1])[1] : api.size([1, 0])[0]) * 0.72;
      const w = band / n;
      const off = -band / 2 + w * j;
      const top = api.coord([cat, api.value(1)]);
      const base = api.coord([cat, 0]);
      const children: any[] = [{ type: "rect", shape: { x: top[0] + off + 1, y: Math.min(top[1], base[1]), width: Math.max(w - 2, 1), height: Math.abs(base[1] - top[1]) },
        style: { fill, stroke: o.edge, lineWidth: 1 } }];
      const lo = api.value(2), hi = api.value(3);
      if (o.ci && lo != null && hi != null && !Number.isNaN(lo) && !Number.isNaN(hi)) {
        const cx = top[0] + off + w / 2;
        const yl = api.coord([cat, lo])[1], yh = api.coord([cat, hi])[1];
        const st = { stroke: o.ink, lineWidth: 1.25 };
        children.push({ type: "line", shape: { x1: cx, y1: yl, x2: cx, y2: yh }, style: st },
          { type: "line", shape: { x1: cx - 4, y1: yl, x2: cx + 4, y2: yl }, style: st },
          { type: "line", shape: { x1: cx - 4, y1: yh, x2: cx + 4, y2: yh }, style: st });
      }
      return { type: "group", children };
    },
  };
}

function lineLayer(L: Extract<Layer, { type: "line" }>, c: KitColors, lang: "en" | "zh", fitShown: boolean) {
  const st = seriesStyle(L.style);
  const color = L.role === "fit" ? c.series[0] : L.role === "normal" ? c.series[Math.max(1, L.style)] ?? c.series[1] : colorOf(c, L.style);
  const width = L.role === "fit" ? 2.25 : L.role === "normal" ? 1.25 : fitShown ? 1 : st.width;
  return {
    type: "line" as const, name: pick(L.label, lang), data: L.pts, smooth: false, connectNulls: false, sampling: undefined, step: L.step ? "end" : undefined,
    showSymbol: !!L.markers, symbol: st.symbol, symbolSize: st.size - 2,
    itemStyle: { color }, lineStyle: { color, width, type: L.role === "normal" ? [5, 3] : lineType(st.line), opacity: fitShown && L.role === "data" ? 0.45 : 1 },
    emphasis: { disabled: true }, z: L.role === "fit" ? 5 : 3, animation: false,
  };
}

export interface BuiltChart { option: any; legend: { name: string; color: string; i: number; kind: string }[] }

export interface XYOpts { range?: { x?: [number, number]; y?: [number, number] }; compact?: boolean }
const AREA_MIX = [0.3, 0.45, 0.35, 0.15];

/** ECharts option of an XY chart (line, scatter, bar, histogram, density; B batch: band, area, spike, step). */
export function xyOption(spec: XYSpec, view: ChartView, c: KitColors, lang: "en" | "zh", o: XYOpts = {}): BuiltChart {
  const cats = spec.x.type === "category" ? spec.x.categories ?? [] : [];
  const catIdx = new Map(cats.map((k, i) => [k.key, i]));
  const hasFit = !!spec.fit;
  const series: any[] = [];
  const legend: BuiltChart["legend"] = [];
  const bars = spec.layers.filter((l) => l.type === "bar");
  const dataBands = spec.layers.filter((l) => l.type === "band" && (l.role === "data" || l.role === "ci"));
  for (const L of spec.layers) {
    const name = pick(L.label, lang);
    if (L.type === "band" && L.role === "fit_ci") {
      if (!view.show_ci) continue;
      series.push(bandSeries(name, L.pts as [number, number, number][], c.band));
      legend.push({ name, color: c.band, i: -1, kind: "band" });
    } else if (L.type === "band") {
      if (L.role === "ci" && !view.show_ci) continue;
      const col = colorOf(c, L.style);
      const k = dataBands.indexOf(L);
      const area = L.role === "area";
      // every group's band is a light, translucent fill in that group's own colour (indigo first, then the
      // neutral greys), so two or three overlaid Kaplan-Meier bands stay readable and never look like a curve;
      // outlines only when the user asks for them
      const fill = area ? mix(col, c.bg, AREA_MIX[Math.min(L.style, 3)]) : withAlpha(col, k === 0 ? 0.16 : 0.09, c.bg);
      const outline = !area && view.outline;
      series.push(bandLayerSeries(name, L, { fill, stroke: col, outline, dash: outline && k > 0, step: !!L.step || (view.step && L.role === "data"), z: area ? 2 : 1 }));
      legend.push({ name, color: outline ? col : fill, i: L.style, kind: outline ? "outline" : "band" });
    } else if (L.type === "spike") {
      series.push(spikeSeries(name, L.pts, L.base, colorOf(c, L.style)));
      legend.push({ name, color: colorOf(c, L.style), i: L.style, kind: "bar" });
    } else if (L.type === "rect") {
      series.push(rectSeries(name, L.bars, colorOf(c, L.style), c.bg));
    } else if (L.type === "bar") {
      const j = bars.indexOf(L);
      series.push(barSeries(name, L.bars.map((b) => [catIdx.get(b.cat) ?? -1, b.y, b.lo ?? null, b.hi ?? null]), colorOf(c, L.style), j, bars.length,
        { ci: view.show_ci, ink: c.text, edge: c.bg }));
      legend.push({ name, color: colorOf(c, L.style), i: L.style, kind: "bar" });
    } else if (L.type === "scatter") {
      if (hasFit && !view.show_data) continue;
      const col = hasFit ? c.series[1] : colorOf(c, L.style);
      series.push({ type: "scatter", name, data: L.pts, symbol: seriesStyle(L.style).symbol, symbolSize: L.pts.length > 5000 ? 3 : 5,
        large: false, itemStyle: { color: col, opacity: 0.55 }, emphasis: { disabled: true }, z: 3, animation: false });
      legend.push({ name, color: col, i: L.style, kind: "dot" });
    } else {
      if (L.role === "data" && hasFit && !view.show_data) continue;
      const s = lineLayer(L, c, lang, hasFit);
      if (L.role === "data" && hasFit && spec.recipe === "line" && (spec.args?.stat ?? "none") === "none") {
        // raw observations under a fitted curve: small grey dots (a zig-zag through raw data hides the fit)
        series.push({ type: "scatter", name, data: L.pts, symbolSize: 4, itemStyle: { color: c.series[1], opacity: 0.5 },
          large: false, emphasis: { disabled: true }, z: 3, animation: false });
        legend.push({ name, color: c.series[1], i: 0, kind: "dot" });
        continue;
      }
      if (L.role === "data" && hasFit) { s.itemStyle = { color: c.series[1] }; (s.lineStyle as any).color = c.series[1]; }
      series.push(s);
      legend.push({ name, color: (s.lineStyle as any).color, i: L.role === "normal" ? 1 : L.style, kind: L.role });
    }
  }
  // reference lines (zero, turning point) on the first series
  const ml = { silent: true, symbol: "none", animation: false,
    data: [
      ...spec.ref.y.map((r) => ({ yAxis: r.v, lineStyle: { color: c.ref, type: [5, 4], width: 1 }, label: { show: false } })),
      ...spec.ref.x.map((r) => ({ xAxis: r.v, lineStyle: { color: c.ref, type: [4, 4], width: 1 },
        label: { show: !!r.label && !o.compact, formatter: pick(r.label, lang), position: "end", distance: 4, color: c.text, fontSize: 11, fontFamily: c.font } })),
    ] };
  if (series.length) series[0].markLine = ml;
  const ab = axisBase(c);
  const fs = o.compact ? 10 : 12;
  const xAxis = spec.x.type === "category"
    ? { type: "value", min: -0.5, max: cats.length - 0.5, ...ab, name: pick(spec.x.title, lang), nameLocation: "middle", nameGap: 30,
        axisLabel: { color: c.text, fontSize: 12, fontFamily: c.font, hideOverlap: true, customValues: cats.map((_, i) => i),
          formatter: (v: number) => pick(cats[Math.round(v)]?.label, lang) },
        axisTick: { show: false }, splitLine: { show: false } }
    : { type: "value", scale: true, ...ab, name: o.compact ? "" : pick(spec.x.title, lang), nameLocation: "middle", nameGap: 30,
        min: o.range?.x?.[0], max: o.range?.x?.[1],
        // whole numbers below 10,000 (years, codes) without a thousands separator
        axisLabel: { color: c.text, fontSize: fs, fontFamily: c.font, hideOverlap: true, formatter: (v: number) => (Number.isInteger(v) && Math.abs(v) < 10000 ? String(v).replace("-", "−") : fmtNum(v)) }, splitLine: { show: false } };
  const yZero = spec.recipe === "histogram" || spec.recipe === "bar" || spec.recipe === "density" || spec.recipe === "area" || spec.recipe === "spike";
  const yAxis = { type: "value", scale: !yZero, ...ab, name: o.compact ? "" : pick(spec.y.title, lang), nameLocation: "middle", nameGap: 48,
    min: o.range?.y?.[0], max: o.range?.y?.[1],
    axisLine: { show: false }, axisTick: { show: false },
    axisLabel: { color: c.text, fontSize: fs, fontFamily: c.font, formatter: (v: number) => fmtNum(v) },
    splitLine: { lineStyle: { color: c.grid } } };
  const tip = {
    trigger: spec.recipe === "scatter" ? "item" : "axis",
    axisPointer: { type: "line", lineStyle: { color: c.ref, type: [3, 3] } },
    backgroundColor: c.tooltipBg, borderColor: c.border, padding: [8, 10],
    textStyle: { color: c.text, fontSize: 12, fontFamily: c.font },
    extraCssText: "box-shadow: 0 6px 20px rgba(0,0,0,.12); border-radius: 10px; font-variant-numeric: tabular-nums;",
    formatter: (items: any) => {
      const arr = Array.isArray(items) ? items : [items];
      if (!arr.length) return "";
      const d0 = arr[0].data as number[];
      const head = spec.x.type === "category" ? pick(cats[Math.round(d0[0])]?.label, lang) : `${pick(spec.x.title, lang)} = ${fmtNum(d0[0])}`;
      const withCustom = ["bar", "histogram", "band", "area", "spike", "step"].includes(spec.recipe);
      const rows = arr.filter((it: any) => it.seriesType !== "custom" || withCustom).map((it: any) => {
        const d = it.data as number[];
        const band = it.seriesType === "custom" && ["band", "area", "step"].includes(spec.recipe);
        const v = band ? `[${fmtNum(d[1])}, ${fmtNum(d[2])}]` : spec.recipe === "histogram" ? `${fmtNum(d[2])} <span style="opacity:.7">[${fmtNum(d[0])}, ${fmtNum(d[1])})</span>`
          : spec.recipe === "bar" ? `${fmtNum(d[1])}${d[2] != null ? ` <span style="opacity:.7">[${fmtNum(d[2])}, ${fmtNum(d[3])}]</span>` : ""}` : fmtNum(d[1]);
        return `<div>${it.marker ?? ""}${it.seriesName}: <b>${v}</b></div>`;
      });
      return `<div style="margin-bottom:4px">${head}</div>${rows.join("")}`;
    },
  };
  return {
    option: { animation: false, grid: o.compact ? { left: 44, right: 8, top: 10, bottom: 24 } : { left: 64, right: 18, top: spec.ref.x.some((r) => r.label) ? 34 : 22, bottom: 50, containLabel: false }, xAxis, yAxis, tooltip: tip, series },
    legend: legend.filter((l, i, a) => a.findIndex((m) => m.name === l.name) === i),
  };
}

/** ECharts option of a point-and-interval chart (coefficient plot, means with CIs): horizontal (categories on
 *  the y axis, top to bottom) or vertical. Series j is dodged so intervals do not overlap. */
export function pointIntervalOption(spec: PointIntervalSpec, view: ChartView, c: KitColors, lang: "en" | "zh"): BuiltChart {
  const k = spec.categories.length;
  const n = spec.series.length;
  const step = n > 1 ? Math.min(0.22, 0.6 / (n - 1)) : 0;
  const h = view.orientation === "h";
  const catIdx = new Map(spec.categories.map((x, i) => [x.key, i]));
  const series: any[] = [];
  const legend: BuiltChart["legend"] = [];
  spec.series.forEach((s, j) => {
    const off = (j - (n - 1) / 2) * step;
    const col = colorOf(c, s.style);
    const pos = (cat: string) => (catIdx.get(cat) ?? 0) + off;
    const name = pick(s.label, lang);
    if (view.show_ci) {
      const ci = s.pts.filter((p) => p.b != null && p.lo != null && p.hi != null).map((p) => [pos(p.cat), p.lo, p.hi]);
      const st = seriesStyle(j);
      series.push(errorBarSeries(name, ci, col, { cap: st.cap, width: st.bar, band: j === 0 ? c.band : undefined, bandW: 7, orientation: h ? "h" : "v" }));
    }
    const pts = s.pts.filter((p) => p.b != null).map((p) => (h ? [p.b, pos(p.cat)] : [pos(p.cat), p.b]));
    series.push({ ...pointSeries(name, pts, col, j, { orientation: h ? "h" : "v", bg: c.bg }), animation: false });
    legend.push({ name, color: col, i: j, kind: "point" });
  });
  if (spec.ref != null && series.length) {
    series[0].markLine = { silent: true, symbol: "none", animation: false, label: { show: false },
      data: [h ? { xAxis: spec.ref, lineStyle: { color: c.ref, type: [5, 4], width: 1 } } : { yAxis: spec.ref, lineStyle: { color: c.ref, type: [5, 4], width: 1 } }] };
  }
  const ab = axisBase(c);
  const catAxis = { type: "value", min: -0.5, max: k - 0.5, inverse: h, ...ab, axisTick: { show: false }, splitLine: { show: false },
    axisLabel: { color: c.text, fontSize: 12, fontFamily: c.font, hideOverlap: !h, customValues: spec.categories.map((_, i) => i),
      formatter: (v: number) => pick(spec.categories[Math.round(v)]?.label, lang) } };
  const valAxis = { type: "value", scale: true, ...ab, name: pick(spec.value_title, lang), nameLocation: "middle", nameGap: h ? 30 : 48,
    axisLabel: { color: c.text, fontSize: 12, fontFamily: c.font, hideOverlap: true, formatter: (v: number) => fmtNum(v) }, splitLine: { lineStyle: { color: c.grid } } };
  const labW = Math.min(220, Math.max(40, ...spec.categories.map((x) => pick(x.label, lang).length * 7)));
  const tip = {
    trigger: "item", backgroundColor: c.tooltipBg, borderColor: c.border, padding: [8, 10],
    textStyle: { color: c.text, fontSize: 12, fontFamily: c.font },
    extraCssText: "box-shadow: 0 6px 20px rgba(0,0,0,.12); border-radius: 10px; font-variant-numeric: tabular-nums;",
    formatter: (it: any) => {
      const s = spec.series.find((x) => pick(x.label, lang) === it.seriesName);
      const d = it.data as number[];
      const ci = Math.round(h ? d[1] : d[0]);
      const p = s?.pts[ci];
      if (!p) return "";
      return `<div style="margin-bottom:4px">${pick(spec.categories[ci]?.label, lang)}</div><div>${it.marker ?? ""}${it.seriesName}: <b>${fmtNum(p.b)}</b></div>` +
        `<div style="opacity:.75">${spec.level}% CI [${fmtNum(p.lo)}, ${fmtNum(p.hi)}]${p.n != null ? ` · N = ${fmtNum(p.n)}` : ""}</div>`;
    },
  };
  return {
    option: { animation: false, grid: h ? { left: labW + 16, right: 18, top: 14, bottom: 46 } : { left: 64, right: 18, top: 18, bottom: 40 },
      xAxis: h ? valAxis : catAxis, yAxis: h ? catAxis : valAxis, tooltip: tip, series },
    legend,
  };
}

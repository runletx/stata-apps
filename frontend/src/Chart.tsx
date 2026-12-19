// Interactive event-study chart in the panel (ECharts via the Chart Kit). C3 look:
// the current model in brand indigo (soft CI band + crisp bar), the baseline in neutral grey (dashed, triangles),
// quiet horizontal grid, dashed zero line, dashed onset line between −1 and 0, a light wash behind the
// post-treatment periods, PRE-TREATMENT / POST-TREATMENT labels above the plot. It serves exploration
// (tooltip, theme colours); the figure for the paper is figure.ts.
// Event-study rules: event-time ticks (binned endpoints ≤−k / ≥k), the base period as a hollow marker
// (normalised to 0), omitted periods NEVER drawn as 0 (the line breaks, the tick says "(omitted)").
import {
  axisBase, ChartLegend, chartColors, errorBarSeries, estimateSeries, hollowPointSeries, LIGHT, paletteColors, refLines,
  regions, tooltip, useEChart, type ChartColors,
} from "./chartkit";
import { useEffect, useState } from "react";
import { STRINGS, useLang, type Lang } from "./i18n";
import { niceTicks } from "./pubfig";

export { chartColors, paletteColors, type ChartColors };

export interface PlotPoint {
  rel_time: number;
  coef: number | null; // null = omitted / not estimable (never drawn as 0)
  lo: number | null;
  hi: number | null;
  isBase: boolean;
  omitted: boolean;
  omittedReason?: string;
  binnedLabel?: string; // "≤−5" / "≥5"
}

export interface Series {
  name: string;
  color: string;
  band?: string;
  points: PlotPoint[];
  offset: number;
}

const minus = (v: number) => (v < 0 ? `−${-v}` : `${v}`);

/** Tick text at v: binned endpoints, the base period and omitted periods are named (rich text). */
export function axisLabel(p: PlotPoint | undefined, v: number, lang: Lang = "zh"): string {
  const T = STRINGS[lang];
  if (!p) return minus(v);
  if (p.isBase) return `${minus(v)}\n{s|${T.basePeriod}}`;
  if (p.omitted) return `{o|${p.binnedLabel ?? minus(v)}}\n{s|${T.omittedTick}}`;
  return p.binnedLabel ?? minus(v);
}

function errorBars(name: string, s: Series, i: number) {
  const data = s.points.filter((p) => p.lo != null && p.hi != null && !p.isBase).map((p) => [p.rel_time + s.offset, p.lo, p.hi]);
  return i === 0
    ? errorBarSeries(name, data, s.color, { cap: 0, width: 1.75, band: s.band, bandW: 8 })
    : errorBarSeries(name, data, s.color, { cap: 3, width: 1.1 });
}

export function buildOption(series: Series[], range: [number, number], level: number, c: ChartColors = LIGHT,
  o: { lang?: Lang; compact?: boolean } = {}) {
  const lang = o.lang ?? "zh";
  const T = STRINGS[lang];
  const compact = !!o.compact;
  const byX = new Map<number, PlotPoint>();
  for (const p of series[0]?.points ?? []) byX.set(p.rel_time, p);
  const out: any[] = [];
  const ticks: number[] = [];
  for (let k = range[0]; k <= range[1]; k++) ticks.push(k);
  const xMin = range[0] - 0.6;
  const xMax = range[1] + 0.6;
  // pre / post regions around the onset (between −1 and 0)
  const hasPre = range[0] <= -1;
  const hasPost = range[1] >= 0;
  const regionList = [
    ...(hasPre ? [{ from: xMin, to: hasPost ? -0.5 : xMax, label: T.pre }] : []),
    ...(hasPost ? [{ from: hasPre ? -0.5 : xMin, to: xMax, label: T.post, fill: c.post }] : []),
  ];
  series.forEach((s, i) => {
    const pts = s.points.filter((p) => p.rel_time >= range[0] && p.rel_time <= range[1]);
    const sub = { ...s, points: pts };
    out.push(errorBars(s.name, sub, i));
    out.push(estimateSeries(s.name, pts.map((p) => [p.rel_time + s.offset, p.coef]), s.color, i, // null -> gap; omitted periods are not 0
      i === 0 ? { markLine: refLines(c, { y: [0], x: hasPre && hasPost ? [-0.5] : [] }), markArea: regions(c, regionList, !compact), bg: c.bg }
        : undefined));
    const base = pts.filter((p) => p.isBase);
    if (base.length) out.push(hollowPointSeries(`${s.name}·${T.basePeriod}`, base.map((p) => [p.rel_time + s.offset, 0]), s.color, i, c));
  });
  // y scale from everything drawn (estimates AND interval ends, plus 0) with "nice" fixed-decimal ticks
  // (0.0 / 0.5 / 1.0 like the reference); ECharts alone would ignore the custom CI series and clip them
  let lo = 0, hi = 0;
  for (const s of series) for (const p of s.points) {
    if (p.rel_time < range[0] || p.rel_time > range[1]) continue;
    for (const v of [p.coef, p.lo, p.hi]) if (v != null && Number.isFinite(v)) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
  }
  const nt = niceTicks(lo, hi);
  const yMin = nt.ticks[0], yMax = nt.ticks[nt.ticks.length - 1];
  const yInt = nt.ticks.length > 1 ? nt.ticks[1] - nt.ticks[0] : 1;
  const dec = Math.max(1, nt.decimals);
  const axisCommon = axisBase(c);
  const rich = { s: { fontSize: 10.5, color: c.region, lineHeight: 14 }, o: { color: c.region } };
  return {
    animation: false,
    textStyle: { fontFamily: c.font },
    grid: compact ? { left: 36, right: 8, top: 10, bottom: 30 } : { left: 58, right: 14, top: 30, bottom: 56 },
    tooltip: tooltip(c, (items: any[]) => {
      const x = Math.round(items[0]?.value?.[0] ?? 0);
      const head = axisLabel(byX.get(x), x, lang).replace(/\{[so]\|([^}]*)\}/g, "$1").replace("\n", " ");
      const lines = [`<b>${T.relPeriod} ${head}</b>`];
      for (const s of series) {
        const p = s.points.find((q) => q.rel_time === x);
        if (!p) continue;
        if (p.isBase) lines.push(`${s.name}: ${T.baseTip}`);
        else if (p.coef == null) lines.push(`${s.name}: ${T.notEstimable}${p.omittedReason ? ` (${p.omittedReason})` : ""}`);
        else lines.push(`${s.name}: ${p.coef.toFixed(4)}  [${p.lo?.toFixed(4)}, ${p.hi?.toFixed(4)}]`);
      }
      return lines.join("<br/>");
    }),
    xAxis: {
      ...axisCommon,
      type: "value",
      min: xMin,
      max: xMax,
      name: compact ? "" : T.xTitle,
      nameLocation: "middle",
      nameGap: 40,
      splitLine: { show: false },
      axisTick: { customValues: ticks, lineStyle: { color: c.axis }, length: 4 },
      // first / last tick carry the binned endpoints (≤−5 / ≥5): never auto-hidden
      axisLabel: { customValues: ticks, formatter: (v: number) => axisLabel(byX.get(v), v, lang), fontSize: compact ? 10.5 : 13,
                   color: c.text, showMinLabel: true, showMaxLabel: true, margin: 9, rich },
    },
    yAxis: { ...axisCommon, type: "value", min: yMin, max: yMax, interval: yInt, name: compact ? "" : T.yTitle, nameLocation: "middle", nameGap: 40,
             axisLine: { show: true, onZero: false, lineStyle: { color: c.axis } }, axisTick: { show: true, length: 4, lineStyle: { color: c.axis } },
             splitLine: { lineStyle: { color: c.grid, width: 1 } },
             axisLabel: { color: c.text, fontSize: compact ? 10.5 : 13, formatter: (v: number) => v.toFixed(dec).replace("-", "−") } },
    series: out,
  };
}

/** True below the narrow-card breakpoint (≈ 360 px MCP Apps side panel): compact chart (no axis titles,
 *  no region labels, smaller ticks), like ref-2's narrow card. */
function useNarrow(px = 560): boolean {
  const q = typeof matchMedia === "function" ? matchMedia(`(max-width: ${px}px)`) : null;
  const [n, setN] = useState(!!q?.matches);
  useEffect(() => {
    if (!q) return;
    const f = () => setN(q.matches);
    q.addEventListener?.("change", f);
    return () => q.removeEventListener?.("change", f);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return n;
}

export function EventStudyChart(props: { series: Series[]; range: [number, number]; level: number; compact?: boolean; className?: string }) {
  const lang = useLang();
  const narrow = useNarrow();
  const compact = props.compact ?? narrow;
  const T = STRINGS[lang];
  const el = useEChart((c) => buildOption(props.series, props.range, props.level, c, { lang, compact }),
    [props.series, props.range, props.level, lang, compact]);
  return (
    <div className={`chart-wrap ${props.className ?? ""}`}>
      <ChartLegend items={props.series.map((s) => ({ name: s.name, color: s.color }))} meta={T.ci(props.level)} label={lang === "zh" ? "图例" : "Legend"} />
      <div ref={el} className="chart" data-testid="es-chart" role="img"
        aria-label={T.chartAria(props.series.map((s) => s.name).join(", "), props.level)} />
    </div>
  );
}

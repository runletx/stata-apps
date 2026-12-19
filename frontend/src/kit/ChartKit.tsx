// Chart Kit components: pure functions of (spec, view, lang). `KitChart` draws a ChartSpec (ECharts) with the
// always-visible marks -- the sampling label of a scatter ("showing n of N points, random
// sample"), the fit method + N + turning point -- and `ChartControls` edits the view (no Stata) or asks for a recipe
// change (`onRefetch`: the read-only recipe runs again in Stata; the model is not called). Ready to be registered as
// OpenUI components later: the props are the backend spec + a serialisable ChartView.
import { useEffect, useMemo, useState } from "react";
import { chartColors } from "../chartkit/colors";
import { fmtNum, kitColors, pointIntervalOption, xyOption } from "../chartkit/chartspec";
import { boxOption, heatmapOption, nodeEdgeOption, nodeEdgeRows, pieOption, efmt } from "../chartkit/chartB";
import { heatStops, legendStops } from "../chartkit/heat";
import { niceTicks } from "../pubfig/theme";
import { chartFigure } from "../pubfig/chart";
import { LegendKey } from "../chartkit/Legend";
import { useEChart } from "../chartkit/useEChart";
import { ChoicePills, Icon, MultiPills, Segmented, Switch, useTheme } from "../design";
import { useLang } from "../i18n";
import { useK } from "./i18n";
import { pick } from "./layout";
import type { VarInfo } from "./transport";
import { GROUP_ROLES, MAX_GROUPS_FOR, VALUE_ROLES, X_ROLES, stableChoices } from "./pickers";
import type { BoxSpec, ChartSpec, ChartView, FacetSpec, HeatmapSpec, NodeEdgeSpec, PieSpec, PointIntervalSpec, XYSpec } from "./types";

type CSpec = XYSpec | PointIntervalSpec;

/** A ChartSpec of any kind (A and B batches, node-and-edge diagrams). */
export function KitChart({ spec, view, busy = false, error = null, onDismiss }: { spec: ChartSpec; view: ChartView; busy?: boolean;
  error?: string | null; onDismiss?: () => void }) {
  const st = { busy, error, onDismiss };
  switch (spec.kind) {
    case "chart.xy": case "chart.point_interval": return <XYBody spec={spec} view={view} st={st} />;
    case "chart.facet": return <FacetBody spec={spec} view={view} st={st} />;
    default: return <OneBody spec={spec} view={view} st={st} />;
  }
}

/** State of a panel re-run shown over the plot (never a row that pushes the chart down). */
type RunState = { busy: boolean; error: string | null; onDismiss?: () => void };

/** The paper figure in the card: the same pubfig SVG the export writes for this view and width, shown
 *  as an image (never inline: the figure keeps its own white sheet in dark mode), with what the PDF differs in. */
export function PaperPreview({ spec, view, busy = false, error = null, onDismiss }: { spec: ChartSpec; view: ChartView; busy?: boolean;
  error?: string | null; onDismiss?: () => void }) {
  const lang = useLang();
  const K = useK();
  const fig = useMemo(() => chartFigure(spec, view, lang, view.size), [spec, view, lang]);
  const src = useMemo(() => "data:image/svg+xml;charset=utf-8," + encodeURIComponent(fig.svg), [fig]);
  const facet = spec.kind === "chart.facet";
  const single = view.size === "single" && !facet;
  const r1 = (v: number) => (Math.round(v * 10) / 10).toString();
  return (
    <div className="ck-sheet ck-paper" data-testid="ck-paper" data-size={view.size}>
      <div className="ck-plot">
        <Updating st={{ busy, error, onDismiss }} />
        {/* a white sheet on a grey desk at the figure's actual size (1 SVG unit = 1 pt), so the paper mode can
            never be mistaken for the interactive chart, and font sizes are the printed ones */}
        <div className="ck-paper-desk" data-testid="ck-paper-desk">
          <p className="ck-paper-tag" data-testid="ck-paper-tag">{K.paperTag(r1(fig.widthIn), r1(fig.heightIn), single)}</p>
          <div className={`ck-paper-sheet ${single ? "single" : "double"}`} style={{ width: `${fig.widthIn}in` }}>
            <img src={src} alt={pick(spec.title ?? null, lang)} data-testid="ck-paper-img" style={{ aspectRatio: `${fig.widthIn} / ${fig.heightIn}` }} />
          </div>
        </div>
      </div>
      <p className="hint ck-paper-note" data-testid="ck-paper-note">{K.paperNote}</p>
    </div>
  );
}

/** While Stata re-runs the recipe the old chart stays on screen; only this small corner label says so. */
function Updating({ st }: { st: RunState }) {
  const K = useK();
  const busy = st.busy;
  return (
    <>
      <div className={`ck-updating ${busy ? "on" : ""}`} role="status" aria-live="polite" data-testid="ck-updating" aria-hidden={!busy}>{busy ? K.refreshing : ""}</div>
      {/* a re-run that fails keeps the previous chart (same ECharts instance, nothing cleared or rebuilt)
          and says so in a bar over the plot, so nothing on the card moves */}
      {st.error && (
        <div className="notice-row error ck-rerun-error" role="alert" data-testid="ck-rerun-error">
          <Icon name="info" /><span>{K.rerunFailed}{st.error}</span>
          {st.onDismiss && <button type="button" className="link" onClick={st.onDismiss} data-testid="ck-rerun-error-close">{K.dismiss}</button>}
        </div>
      )}
    </>
  );
}

function XYBody({ spec, view, st }: { spec: CSpec; view: ChartView; st: RunState }) {
  const lang = useLang();
  const K = useK();
  const theme = useTheme();
  const build = (c: any) => (spec.kind === "chart.xy" ? xyOption(spec, view, kitColors(c), lang) : pointIntervalOption(spec, view, kitColors(c), lang)).option;
  const el = useEChart(build, [spec.id, view.orientation, view.show_ci, view.show_data, view.step, view.outline, lang]);
  const legend = useMemo(() => {
    const c = kitColors(chartColors());
    return (spec.kind === "chart.xy" ? xyOption(spec, view, c, lang) : pointIntervalOption(spec, view, c, lang)).legend;
  }, [spec.id, view.orientation, view.show_ci, view.show_data, view.step, view.outline, lang, theme]);
  const k = spec.kind === "chart.point_interval" ? spec.categories.length : 0;
  const height = spec.kind === "chart.point_interval" && view.orientation === "h" ? Math.max(220, 60 + k * 30 * Math.max(1, spec.series.length * 0.6)) : 320;
  const smp = spec.kind === "chart.xy" ? spec.sampling : null;
  const fit = spec.kind === "chart.xy" ? spec.fit : null;
  return (
    <div className="ck-sheet" data-testid="ck-sheet" data-kind={spec.kind} data-recipe={spec.recipe}>
      {legend.length > 1 && <Legend items={legend} label={K.legend} />}
      <div className="ck-plot">
        <Updating st={st} />
        {smp && (
          <div className="ck-sampled" role="note" data-testid="ck-sampled">{K.sampledBadge(smp.shown, smp.total)}</div>
        )}
        <div ref={el} className="ck-canvas" style={{ height }} data-testid="ck-canvas" role="img" aria-label={pick(spec.title ?? null, lang)} />
      </div>
      {fit && (
        <p className="ck-fit" data-testid="ck-fit">
          <b>{pick(fit.label, lang)}</b> · N = {fit.n != null ? Math.round(fit.n).toLocaleString("en-US") : "—"}
          {fit.level != null && fit.method !== "lowess" ? ` · ${K.band(fit.level)}` : ""}
          {fit.turning_point ? <> · {K.turningPoint} <span className="num">{fmtNum(fit.turning_point.b)}</span> ({fit.level}% CI <span className="num">{fmtNum(fit.turning_point.ll)}</span> – <span className="num">{fmtNum(fit.turning_point.ul)}</span>)</> : null}
        </p>
      )}
      {spec.kind === "chart.xy" && (spec.recipe === "histogram" || spec.recipe === "density") && (
        <p className="ck-fit" data-testid="ck-facts">{facts(spec, K)}</p>
      )}
      <Notes spec={spec} />
    </div>
  );
}

function Legend({ items, label }: { items: { name: string; color: string; i: number; kind: string }[]; label: string }) {
  return (
    <div className="legend ck-legend" aria-label={label} data-testid="ck-legend">
      {items.map((l) => (
        <span key={l.name} className="legend-item">
          {l.kind === "band" ? <i className="ck-key-band" style={{ background: l.color }} aria-hidden="true" />
            : l.kind === "outline" ? <i className="ck-key-band ck-key-outline" style={{ borderColor: l.color }} aria-hidden="true" />
            : l.kind === "bar" ? <i className="ck-key-bar" style={{ background: l.color }} aria-hidden="true" />
            : l.kind === "dot" ? <i className="ck-key-dot" style={{ background: l.color }} aria-hidden="true" />
            : <LegendKey color={l.color} i={Math.max(0, l.i)} />}{l.name}
        </span>
      ))}
    </div>
  );
}

function Notes({ spec }: { spec: ChartSpec }) {
  const lang = useLang();
  const K = useK();
  if (!spec.notes.length) return null;
  return (
    <details className="section ck-notes" data-testid="ck-notes">
      <summary>{K.methodNotes}</summary>
      {spec.notes.map((n, i) => <p key={i} className="hint">{pick(n, lang)}</p>)}
      <p className="hint mono ck-cmds">{spec.provenance.commands.slice(0, 12).join("\n")}</p>
    </details>
  );
}

/** Box plots, heatmaps, pies and node-and-edge diagrams: one ECharts canvas plus what must stay visible. */
function OneBody({ spec, view, st }: { spec: BoxSpec | HeatmapSpec | PieSpec | NodeEdgeSpec; view: ChartView; st: RunState }) {
  const lang = useLang();
  const K = useK();
  const theme = useTheme();
  const opt = (c: any) => {
    const kc = kitColors(c);
    switch (spec.kind) {
      case "chart.box": return boxOption(spec, view, kc, lang);
      case "chart.heatmap": return heatmapOption(spec, view, kc, lang, theme === "dark" ? "dark" : "light");
      case "chart.pie": return pieOption(spec, view, kc, lang);
      default: return nodeEdgeOption(spec, view, kc, lang);
    }
  };
  const el = useEChart((c) => opt(c).option, [spec.id, view.orientation, view.show_ci, lang]);
  const legend = useMemo(() => opt(chartColors()).legend, [spec.id, lang, theme]);
  const k = spec.kind === "chart.box" ? spec.groups.length : spec.kind === "chart.heatmap" ? spec.rows.length : 0;
  const height = spec.kind === "chart.box" ? (view.orientation === "h" ? Math.max(220, 60 + k * 34) : 320)
    : spec.kind === "chart.heatmap" ? Math.max(200, Math.min(640, 70 + k * 34)) : spec.kind === "chart.pie" ? 300
    : spec.recipe === "network" ? 440 : 360;
  return (
    <div className="ck-sheet" data-testid="ck-sheet" data-kind={spec.kind} data-recipe={spec.recipe}>
      {spec.kind === "chart.pie" && legend.length > 1 && <Legend items={legend} label={K.legend} />}
      <div className="ck-plot">
        <Updating st={st} />
        <div ref={el} className="ck-canvas" style={{ height }} data-testid="ck-canvas" role="img" aria-label={pick(spec.title ?? null, lang)} />
      </div>
      {spec.kind === "chart.heatmap" && <HeatLegend spec={spec} theme={theme === "dark" ? "dark" : "light"} />}
      {spec.kind === "chart.node_edge" && <NodeEdgeFacts spec={spec} />}
      <Notes spec={spec} />
    </div>
  );
}

function HeatLegend({ spec, theme }: { spec: HeatmapSpec; theme: "light" | "dark" }) {
  const lang = useLang();
  const K = useK();
  const stops = legendStops(heatStops(theme), 7, spec.scale);
  const [lo, hi] = spec.scale.domain;
  return (
    <p className="ck-fit ck-heat-legend" data-testid="ck-heat-legend">
      <b>{pick(spec.value_title, lang)}</b>
      <span className="num">{fmtNum(spec.scale.type === "diverging" ? -Math.max(Math.abs(lo), Math.abs(hi)) : lo)}</span>
      <span className="ck-heat-ramp" aria-hidden="true" style={{ background: `linear-gradient(90deg, ${stops.join(", ")})` }} />
      <span className="num">{fmtNum(spec.scale.type === "diverging" ? Math.max(Math.abs(lo), Math.abs(hi)) : hi)}</span>
      <span>· {K.heatColour}</span>
      {spec.fmt === "pct" && <span className="hint" data-testid="ck-heat-rounding">· {K.heatRounding(spec.stat ?? "row_pct")}</span>}
    </p>
  );
}

/** Effects of a mediation / SEM diagram (always visible) and every edge in a folded table (also for screen readers). */
function NodeEdgeFacts({ spec }: { spec: NodeEdgeSpec }) {
  const lang = useLang();
  const K = useK();
  const rows = nodeEdgeRows(spec, lang);
  const lv = spec.level ?? 95;
  return (
    <>
      {spec.effects.length > 0 && (
        <div className="ck-effects" data-testid="ck-effects">
          {spec.effects.map((e) => (
            <p key={e.key} className="ck-fit"><b>{pick(e.label, lang)}</b> <span className="num">{efmt(e.est.b ?? null).replace("-", "−")}</span>
              {" "}({lv}% CI <span className="num">{efmt(e.est.ll ?? null).replace("-", "−")}</span> – <span className="num">{efmt(e.est.ul ?? null).replace("-", "−")}</span>
              {e.est.p != null ? `, p ${e.est.p < 0.001 ? "< 0.001" : "= " + e.est.p.toFixed(3)}` : ""}) <span className="hint">{e.source}</span></p>
          ))}
        </div>
      )}
      <details className="section ck-notes" data-testid="ck-edges">
        <summary>{spec.recipe === "network" ? K.netTable : K.edgeTable}</summary>
        <table className="ck-edge-table">
          <thead><tr>{(spec.recipe === "network" ? [K.node, K.degree, spec.directed ? K.inOut : "", spec.weighted ? K.strength : ""] : [K.path, K.estimate, `${lv}% CI`, "p"]).map((h, i) => <th key={i}>{h}</th>)}</tr></thead>
          <tbody>{rows.map((r, i) => <tr key={i}><td>{r.label}</td><td className="num">{r.b}</td><td className="num">{r.ci}</td><td className="num">{r.p}</td></tr>)}</tbody>
        </table>
      </details>
    </>
  );
}

/** Small multiples: one compact chart per panel, axes shared across panels (matrix: per column / row variable). */
function FacetBody({ spec, view, st }: { spec: FacetSpec; view: ChartView; st: RunState }) {
  const lang = useLang();
  const K = useK();
  const ranges = useMemo(() => facetRanges(spec), [spec.id]);
  const smp = spec.panels.filter((p) => p.spec.sampling).length;
  return (
    <div className="ck-sheet" data-testid="ck-sheet" data-kind={spec.kind} data-recipe={spec.recipe}>
      {smp > 0 && <div className="ck-sampled ck-sampled-static" role="note" data-testid="ck-sampled">{K.facetSampled(smp, spec.panels.length)}</div>}
      <div className="ck-plot">
      <Updating st={st} />
      <div className={`ck-facets ${spec.layout === "matrix" ? "is-matrix" : ""}`} style={{ ["--ck-cols" as any]: spec.cols }} data-testid="ck-facets">
        {spec.panels.map((p, i) => (
          <figure key={p.key} className="ck-facet" data-testid="ck-facet" style={spec.layout === "matrix" ? { gridColumn: (p.col ?? 0) + 1, gridRow: (p.row ?? 1) } : undefined}>
            <figcaption>{pick(p.label, lang)}{p.spec.provenance.sample.n != null ? <span className="hint"> · N = {Math.round(p.spec.provenance.sample.n).toLocaleString("en-US")}</span> : null}</figcaption>
            <div className="ck-facet-plot">
              <MiniXY spec={p.spec} view={view} range={ranges[i]} />
              {p.note && <span className="ck-facet-note" role="note" data-testid="ck-facet-note">{pick(p.note, lang)}</span>}
            </div>
          </figure>
        ))}
      </div>
      </div>
      <Notes spec={spec} />
    </div>
  );
}

function MiniXY({ spec, view, range }: { spec: XYSpec; view: ChartView; range: { x?: [number, number]; y?: [number, number] } }) {
  const lang = useLang();
  const el = useEChart((c) => xyOption(spec, view, kitColors(c), lang, { range, compact: true }).option, [spec.id, view.show_ci, view.show_data, lang]);
  return <div ref={el} className="ck-canvas" style={{ height: 190 }} data-testid="ck-canvas" role="img" aria-label={pick(spec.title ?? null, lang)} />;
}

/** Shared axis ranges (display only, from the panels' own numbers): wrap = one range for all; matrix = per column
 *  (x) and per row (y) variable. */
export function facetRanges(spec: FacetSpec): { x?: [number, number]; y?: [number, number] }[] {
  const ext = (s: XYSpec) => {
    const xs: number[] = [], ys: number[] = [];
    for (const L of s.layers) {
      if (L.type === "rect") L.bars.forEach((b) => { xs.push(b.x0, b.x1); ys.push(b.y, 0); });
      else if (L.type === "band") L.pts.forEach((p) => { xs.push(p[0]); if (p[1] != null) ys.push(p[1]); if (p[2] != null) ys.push(p[2]); });
      else if (L.type === "line" || L.type === "scatter" || L.type === "spike") L.pts.forEach((p) => { xs.push(p[0]); if (p[1] != null) ys.push(p[1]); });
    }
    return { xs, ys };
  };
  // rounded outwards to "nice" ticks so every panel's axis ends on a round number
  const rng = (v: number[]): [number, number] | undefined => {
    if (!v.length) return undefined;
    const t = niceTicks(Math.min(...v), Math.max(...v)).ticks;
    return [t[0], t[t.length - 1]];
  };
  const e = spec.panels.map((p) => ext(p.spec));
  if (spec.layout === "matrix") {
    const byCol = new Map<number, number[]>(), byRow = new Map<number, number[]>();
    spec.panels.forEach((p, i) => { byCol.set(p.col ?? 0, [...(byCol.get(p.col ?? 0) ?? []), ...e[i].xs]); byRow.set(p.row ?? 0, [...(byRow.get(p.row ?? 0) ?? []), ...e[i].ys]); });
    return spec.panels.map((p) => ({ x: rng(byCol.get(p.col ?? 0) ?? []), y: rng(byRow.get(p.row ?? 0) ?? []) }));
  }
  const X = rng(e.flatMap((x) => x.xs)), Y = rng(e.flatMap((x) => x.ys));
  return spec.panels.map(() => ({ x: spec.shared.x ? X : undefined, y: spec.shared.y ? Y : undefined }));
}

/** One visible line with the Stata settings behind a histogram / density (bins and width; kernel and bandwidth). */
function facts(spec: XYSpec, K: ReturnType<typeof useK>): string {
  const f = (spec.facts ?? {}) as Record<string, any>;
  if (spec.recipe === "histogram") return K.histFacts(f.bins, fmtNum(f.width), fmtNum(f.start), f.N);
  const bw = (f.bwidth as number[]) ?? [];
  return K.densFacts(String(f.kernel ?? ""), bw.map((b) => fmtNum(b)).join(" / "), ((f.N as number[]) ?? []).map((n) => Math.round(n).toLocaleString("en-US")).join(" / "));
}

/** Group variables (group codes with no more groups than the chart kind can draw) for the pickers, in data order
 *  (the current one, if not listed, at the end). */
const groupChoices = (vars: VarInfo[] | null, cur: string | null, recipe: string | undefined) =>
  stableChoices(vars, [cur], GROUP_ROLES, 10, MAX_GROUPS_FOR[recipe ?? ""] ?? 20);

export function ChartControls(p: { spec: ChartSpec; view: ChartView; onView: (v: Partial<ChartView>) => void; onRefetch: (patch: Record<string, unknown>) => void;
  busy: boolean; vars: VarInfo[] | null; estimates: string[] | null }) {
  const K = useK();
  const { spec, view, onView, busy } = p;
  // the choice shows at once (pending) while Stata re-runs the recipe; cleared when the new spec (or an error) arrives
  const [pend, setPend] = useState<Record<string, unknown>>({});
  const [medOpen, setMedOpen] = useState(false);
  useEffect(() => { if (!busy) setPend({}); }, [busy, spec.id]);
  const onRefetch = (patch: Record<string, unknown>) => { setPend((x) => ({ ...x, ...patch })); p.onRefetch(patch); };
  const a = { ...(spec.args ?? {}), ...pend } as Record<string, any>;
  const y0: string | undefined = Array.isArray(a.y) ? a.y[0] : a.y;
  const fields: any[] = [];
  // Fixed button order (data order); one variable cannot take two roles: choosing the group variable as the value
  // switches the group to "none", and the other role's current variable is disabled in each picker.
  const varPick = (key: string, label: string, cur: string | undefined, testid: string, isList = false, roles = VALUE_ROLES) => {
    const opts = stableChoices(p.vars, [cur], roles);
    if (opts.length < 2) return null;
    const other = key === "x" ? y0 : key === "y" ? (a.x as string | undefined) : undefined;
    return (
      <div className="tk-field wide" key={key}><span className="tk-label">{label}</span>
        <ChoicePills name={`ck-${key}`} label={label} value={cur ?? ""} testid={testid}
          onChange={(v) => onRefetch({ [key]: isList ? [v] : v, ...(a.over && a.over === v ? { over: null } : {}) })}
          options={opts.map((n) => ({ value: n, label: n, disabled: n === other, title: n === other ? K.sameVarTitle : undefined }))} /></div>
    );
  };
  const overPick = (cur: string | null, off = false) => {
    const g = groupChoices(p.vars, cur, spec.recipe);
    if (!g.length) return null;
    const taken = [y0, a.x as string | undefined];
    return (
      <div className="tk-field wide" key="over"><span className="tk-label">{K.groupBy}</span>
        <ChoicePills name="ck-over" label={K.groupBy} value={off ? "" : cur ?? ""} testid="ck-over" onChange={(v) => onRefetch({ over: v || null })}
          options={[{ value: "", label: K.noGroup, disabled: off }, ...g.map((n) => ({ value: n, label: n, disabled: off || taken.includes(n),
            title: off ? K.fitNoGroup : taken.includes(n) ? K.sameVarTitle : undefined }))]} /></div>
    );
  };
  const fitPick = () => {
    const f = (a.fit?.method as string) ?? "none";
    return (
      <div className="tk-field wide" key="fit"><span className="tk-label">{K.fit}</span>
        <ChoicePills name="ck-fit" label={K.fit} value={f} testid="ck-fit-method" onChange={(m) => onRefetch({ fit: m === "none" ? null : { method: m }, over: m === "none" ? a.over ?? null : null })}
          options={(["none", "linear", "quadratic", "spline", "lpoly", "lowess"] as const).map((m) => ({ value: m, label: K.fits[m] }))} />
        {/* the knots row keeps its place when hidden, so the chart below never jumps */}
        <div className={f === "spline" ? "" : "ck-reserve"} aria-hidden={f !== "spline"}>
          <Segmented name="ck-knots" label={K.knots} value={(a.fit?.knots as number) ?? 4} testid="ck-knots" onChange={(k) => onRefetch({ fit: { ...a.fit, knots: k } })}
            options={[3, 4, 5, 6, 7].map((k) => ({ value: k, label: `${k} ${K.knotsShort}`, testid: `ck-knots-${k}`, disabled: f !== "spline" }))} />
        </div>
      </div>
    );
  };
  if (spec.recipe === "histogram") {
    fields.push(varPick("y", K.variable, y0, "ck-y", true));
    fields.push(
      <div className="tk-field" key="bins"><span className="tk-label">{K.bins}</span>
        <Segmented name="ck-bins" label={K.bins} value={(a.bins as number) ?? 0} testid="ck-bins" onChange={(b) => onRefetch({ bins: b || null, width: null })}
          options={[0, 10, 20, 30, 50].map((b) => ({ value: b, label: b ? String(b) : K.auto, testid: `ck-bins-${b}` }))} /></div>,
      <div className="tk-field" key="scale"><span className="tk-label">{K.scale}</span>
        <Segmented name="ck-scale" label={K.scale} value={(a.scale as string) ?? "density"} testid="ck-scale" onChange={(s) => onRefetch({ scale: s })}
          options={(["density", "fraction", "frequency", "percent"] as const).map((s) => ({ value: s, label: K.scales[s], testid: `ck-scale-${s}` }))} /></div>,
      <div className="tk-field tk-switches" key="normal"><Switch checked={!!a.normal} onChange={(on) => onRefetch({ normal: on })} label={K.normal} testid="ck-normal" /></div>,
    );
  } else if (spec.recipe === "density") {
    fields.push(varPick("y", K.variable, y0, "ck-y", true), overPick(a.over ?? null));
    fields.push(
      <div className="tk-field wide" key="kernel"><span className="tk-label">{K.kernel}</span>
        <ChoicePills name="ck-kernel" label={K.kernel} value={(a.kernel as string) ?? "epanechnikov"} testid="ck-kernel" onChange={(k) => onRefetch({ kernel: k })}
          options={["epanechnikov", "gaussian", "biweight", "triangle", "rectangle"].map((k) => ({ value: k, label: k }))} /></div>,
      <div className="tk-field tk-switches" key="normal"><Switch checked={!!a.normal} onChange={(on) => onRefetch({ normal: on })} label={K.normal} testid="ck-normal" /></div>,
    );
  } else if (spec.recipe === "bar") {
    fields.push(varPick("y", K.variable, y0, "ck-y", true), overPick(a.over ?? null));
    fields.push(
      <div className="tk-field" key="stat"><span className="tk-label">{K.statistic}</span>
        <Segmented name="ck-stat" label={K.statistic} value={(a.stat as string) ?? "mean"} testid="ck-stat" onChange={(s) => onRefetch({ stat: s, ci: s === "mean" ? a.ci : false })}
          options={(["mean", "median", "sum", "count"] as const).map((s) => ({ value: s, label: K.stats[s], testid: `ck-stat-${s}` }))} /></div>,
      <div className="tk-field tk-switches" key="ci"><Switch checked={!!a.ci} onChange={(on) => onRefetch({ ci: on })} label={K.ciMean} testid="ck-ci" disabled={a.stat !== "mean"} /></div>,
    );
  } else if (spec.recipe === "line" || spec.recipe === "scatter") {
    fields.push(varPick("y", K.yVar, y0, "ck-y", true), varPick("x", K.xVar, a.x, "ck-x", false, X_ROLES));
    if (spec.recipe === "line") fields.push(
      <div className="tk-field" key="stat"><span className="tk-label">{K.perX}</span>
        <Segmented name="ck-lstat" label={K.perX} value={(a.stat as string) ?? "none"} testid="ck-lstat" onChange={(s) => onRefetch({ stat: s })}
          options={(["none", "mean", "median", "sum"] as const).map((s) => ({ value: s, label: s === "none" ? K.rawObs : K.stats[s], testid: `ck-lstat-${s}` }))} /></div>);
    fields.push(overPick(a.over ?? null, !!a.fit));
    fields.push(fitPick());
  } else if (spec.recipe === "point_interval") {
    const pi = spec as PointIntervalSpec;
    fields.push(
      <div className="tk-field" key="orient"><span className="tk-label">{K.orientation}</span>
        <Segmented name="ck-orient" label={K.orientation} value={view.orientation} testid="ck-orient" onChange={(o) => onView({ orientation: o })}
          options={[{ value: "h", label: K.horizontal, testid: "ck-orient-h" }, { value: "v", label: K.vertical, testid: "ck-orient-v" }]} /></div>,
      <div className="tk-field" key="level"><span className="tk-label">{K.level}</span>
        <Segmented name="ck-level" label={K.level} value={(a.level as number) ?? pi.level} testid="ck-level" onChange={(l) => onRefetch({ level: l })}
          options={[90, 95, 99].map((l) => ({ value: l, label: `${l}%`, testid: `ck-level-${l}` }))} /></div>,
    );
    if (pi.source === "estimates") {
      const cur = (a.estimates as string[]) ?? [];
      if (p.estimates && p.estimates.length) fields.push(
        <div className="tk-field wide" key="models"><span className="tk-label">{K.modelsMax}</span>
          <div className="chips">{p.estimates.map((n) => {
            const on = cur.includes(n);
            return (
              <label key={n} className="chip"><input type="checkbox" checked={on} data-testid={`ck-model-${n}`}
                disabled={(on && cur.length === 1) || (!on && cur.filter((x) => x !== ".").length >= 4)}
                onChange={() => onRefetch({ estimates: on ? cur.filter((x) => x !== n) : [...cur.filter((x) => x !== "."), n].sort((x, y) => p.estimates!.indexOf(x) - p.estimates!.indexOf(y)) })} />
                <span className="mono">{n}</span></label>);
          })}</div></div>,
        <div className="tk-field tk-switches" key="cons"><Switch checked={!!a.cons} onChange={(on) => onRefetch({ cons: on })} label={K.showCons} testid="ck-cons" /></div>);
    } else fields.push(varPick("y", K.variable, y0, "ck-y", true), overPick(a.over ?? null));
  } else if (spec.recipe === "box") {
    fields.push(varPick("y", K.variable, y0, "ck-y", true), overPick(a.over ?? null),
      <div className="tk-field" key="orient"><span className="tk-label">{K.orientation}</span>
        <Segmented name="ck-orient" label={K.orientation} value={view.orientation} testid="ck-orient" onChange={(o) => onView({ orientation: o })}
          options={[{ value: "v", label: K.vertical, testid: "ck-orient-v" }, { value: "h", label: K.horizontal, testid: "ck-orient-h" }]} /></div>);
  } else if (spec.recipe === "band") {
    fields.push(overPick(a.over ?? null));
  } else if (spec.recipe === "area") {
    fields.push(
      <div className="tk-field" key="stat"><span className="tk-label">{K.statistic}</span>
        <Segmented name="ck-astat" label={K.statistic} value={(a.stat as string) ?? "sum"} testid="ck-astat" onChange={(s) => onRefetch({ stat: s })}
          options={(["sum", "mean"] as const).map((s) => ({ value: s, label: K.stats[s], testid: `ck-astat-${s}` }))} /></div>,
      <div className="tk-field tk-switches" key="pct"><Switch checked={!!a.percent} onChange={(on) => onRefetch({ percent: on })} label={K.percentShares} testid="ck-percent" /></div>);
  } else if (spec.recipe === "spike" || (spec.recipe === "step" && a.source !== "km")) {
    fields.push(varPick("y", K.yVar, y0, "ck-y", true),
      <div className="tk-field" key="stat"><span className="tk-label">{K.perX}</span>
        <Segmented name="ck-lstat" label={K.perX} value={(a.stat as string) ?? "none"} testid="ck-lstat" onChange={(s) => onRefetch({ stat: s })}
          options={(["none", "mean", "median", "sum", ...(spec.recipe === "spike" ? ["count"] : [])] as ("none" | "mean" | "median" | "sum" | "count")[]).map((s) => ({ value: s, label: s === "none" ? K.rawObs : K.stats[s], testid: `ck-lstat-${s}` }))} /></div>);
  } else if (spec.recipe === "step") {
    fields.push(overPick(a.over ?? null),
      <div className="tk-field" key="level"><span className="tk-label">{K.level}</span>
        <Segmented name="ck-level" label={K.level} value={(a.level as number) ?? 95} testid="ck-level" onChange={(l) => onRefetch({ level: l })}
          options={[90, 95, 99].map((l) => ({ value: l, label: `${l}%`, testid: `ck-level-${l}` }))} /></div>);
  } else if (spec.recipe === "heatmap" && (spec as HeatmapSpec).source === "table") {
    const st = ["count", "row_pct", "col_pct", "cell_pct", ...(a.stat === "mean" ? ["mean"] : [])];
    fields.push(
      <div className="tk-field wide" key="hstat"><span className="tk-label">{K.cellValue}</span>
        <ChoicePills name="ck-hstat" label={K.cellValue} value={(a.stat as string) ?? "count"} testid="ck-hstat" onChange={(s) => onRefetch({ stat: s })}
          options={st.map((s) => ({ value: s, label: K.heatStats[s as keyof typeof K.heatStats], disabled: a.stat === "mean" }))} /></div>);
  } else if (spec.recipe === "pie") {
    const g = groupChoices(p.vars, a.over ?? null, "pie");
    if (g.length > 1) fields.push(
      <div className="tk-field wide" key="over"><span className="tk-label">{K.groupBy}</span>
        <ChoicePills name="ck-over" label={K.groupBy} value={a.over ?? ""} testid="ck-over" onChange={(v) => onRefetch({ over: v })}
          options={g.map((n) => ({ value: n, label: n }))} /></div>);
  } else if (spec.recipe === "facet") {
    if (a.of !== "matrix") {
      const g = groupChoices(p.vars, a.by ?? null, "facet");
      if (g.length > 1) fields.push(
        <div className="tk-field wide" key="by"><span className="tk-label">{K.panelsBy}</span>
          <ChoicePills name="ck-by" label={K.panelsBy} value={a.by ?? ""} testid="ck-by" onChange={(v) => onRefetch({ by: v })}
            options={g.map((n) => ({ value: n, label: n }))} /></div>);
    }
  } else if (spec.recipe === "mediation") {
    // the panel re-fits the diagram with the same fixed sem template; only the variable
    // roles (x, y, mediators <= 3, controls <= 6) and the level change; one variable takes one role
    const yv = y0, xv = a.x as string | undefined;
    const meds = (a.mediators as string[]) ?? [], ctl = (a.controls as string[]) ?? [];
    const roleOf = (n: string) => (n === yv ? "y" : n === xv ? "x" : meds.includes(n) ? "m" : ctl.includes(n) ? "c" : null);
    const pool = stableChoices(p.vars, [yv, xv, ...meds, ...ctl], VALUE_ROLES, 14);
    const single = (key: "x" | "y", label: string, cur: string | undefined) => (
      <div className="tk-field wide" key={key}><span className="tk-label">{label}</span>
        <ChoicePills name={`ck-${key}`} label={label} value={cur ?? ""} testid={`ck-${key}`}
          onChange={(v) => onRefetch({ [key]: key === "y" ? [v] : v })}
          options={pool.map((n) => { const r = roleOf(n); const off = r != null && r !== key; return { value: n, label: n, disabled: off, title: off ? K.sameVarTitle : undefined }; })} /></div>
    );
    const multi = (key: "mediators" | "controls", label: string, cur: string[], lo: number, hi: number, mine: "m" | "c") => (
      <div className="tk-field wide" key={key}><span className="tk-label">{label}</span>
        <MultiPills label={label} value={cur} testid={`ck-med-${key}`} itemTestid={(n) => `ck-${key}-${n}`}
          onToggle={(n, on) => onRefetch({ [key]: on ? pool.filter((x) => x === n || cur.includes(x)) : cur.filter((x) => x !== n) })}
          options={pool.map((n) => {
            const sel = cur.includes(n), r = roleOf(n), taken = r != null && r !== mine;
            return { value: n, label: n, disabled: taken || (sel && cur.length <= lo) || (!sel && cur.length >= hi), title: taken ? K.sameVarTitle : undefined };
          })} /></div>
    );
    // four groups of variable pills pushed the diagram below the first screen; by default they fold into one
    // line ("size → dig, inno → perf · 0 controls · Edit variables") and open on demand
    if (pool.length >= 3) {
      fields.push(
        <div className="tk-field wide ck-med-summary" key="medsum" data-testid="ck-med-summary">
          <span className="ck-med-line" data-testid="ck-med-line"><b>{xv}</b> → {meds.join(", ")} → <b>{yv}</b><span className="hint"> · {K.medCtl(ctl.length)}{ctl.length ? `: ${ctl.join(", ")}` : ""}</span></span>
          <button type="button" className="link" aria-expanded={medOpen} onClick={() => setMedOpen((o) => !o)} data-testid="ck-med-edit">{medOpen ? K.medDone : K.medEdit}</button>
        </div>);
      if (medOpen) fields.push(single("x", K.medX, xv), multi("mediators", K.medM, meds, 1, 3, "m"), single("y", K.medY, yv),
        multi("controls", K.medC, ctl, 0, 6, "c"));
    }
    fields.push(
      <div className="tk-field" key="level"><span className="tk-label">{K.level}</span>
        <Segmented name="ck-level" label={K.level} value={(a.level as number) ?? 95} testid="ck-level" onChange={(l) => onRefetch({ level: l })}
          options={[90, 95, 99].map((l) => ({ value: l, label: `${l}%`, testid: `ck-level-${l}` }))} /></div>);
  } else if (spec.recipe === "path") {
    const ne = spec as NodeEdgeSpec;
    fields.push(
      <div className="tk-field" key="level"><span className="tk-label">{K.level}</span>
        <Segmented name="ck-level" label={K.level} value={(a.level as number) ?? 95} testid="ck-level" onChange={(l) => onRefetch({ level: l })}
          options={[90, 95, 99].map((l) => ({ value: l, label: `${l}%`, testid: `ck-level-${l}` }))} /></div>);
    if (ne.model?.cmd === "sem") fields.push(
      <div className="tk-field tk-switches" key="std"><Switch checked={!!a.standardized} onChange={(on) => onRefetch({ standardized: on })} label={K.standardized} testid="ck-std" /></div>);
  } else if (spec.recipe === "network") {
    fields.push(<div className="tk-field tk-switches" key="dir"><Switch checked={a.directed !== false} onChange={(on) => onRefetch({ directed: on })} label={K.directed} testid="ck-directed" /></div>);
  }
  const hasBand = spec.kind === "chart.point_interval" || (spec.kind === "chart.node_edge" && spec.recipe !== "network")
    || (spec.kind === "chart.xy" && spec.layers.some((l) => l.type === "band" && (l.role === "fit_ci" || l.role === "ci")));
  const dataBand = spec.kind === "chart.xy" && spec.recipe === "band";
  return (
    <div className="tk-controls ck-controls" data-testid="ck-controls">
      <div className="tk-fields">{fields.filter(Boolean)}</div>
      <div className="tk-fields tk-switches ck-view">
        {hasBand && <Switch checked={view.show_ci} onChange={(on) => onView({ show_ci: on })} label={K.showCi} testid="ck-show-ci" />}
        {spec.kind === "chart.xy" && spec.fit && <Switch checked={view.show_data} onChange={(on) => onView({ show_data: on })} label={K.showData} testid="ck-show-data" />}
        {dataBand && <Switch checked={view.step} onChange={(on) => onView({ step: on })} label={K.stepBand} testid="ck-step" />}
        {dataBand && <Switch checked={view.outline} onChange={(on) => onView({ outline: on })} label={K.outlineOnly} testid="ck-outline" />}
      </div>
    </div>
  );
}

/** Tab-separated chart data (what the chart draws) for the clipboard. */
export function chartTsv(spec: ChartSpec, lang: "en" | "zh"): string {
  const rows: string[][] = [];
  const n = (v: number | null | undefined) => (v == null ? "" : String(v));
  if (spec.kind === "chart.point_interval") {
    rows.push(["series", "category", "estimate", "lo", "hi"]);
    for (const s of spec.series) for (const p of s.pts) rows.push([pick(s.label, lang), pick(spec.categories.find((c) => c.key === p.cat)?.label ?? null, lang), n(p.b), n(p.lo), n(p.hi)]);
  } else if (spec.kind === "chart.box") {
    rows.push(["group", "n", "lower_adjacent", "q1", "median", "q3", "upper_adjacent", "mean", "outside"]);
    for (const g of spec.groups) rows.push([pick(g.label, lang), n(g.n), n(g.lav), n(g.q1), n(g.median), n(g.q3), n(g.uav), n(g.mean), g.outside.join(" ")]);
  } else if (spec.kind === "chart.heatmap") {
    rows.push(["", ...spec.cols.map((c) => pick(c.label, lang))]);
    spec.rows.forEach((r, i) => rows.push([pick(r.label, lang), ...spec.cells[i].map(n)]));
  } else if (spec.kind === "chart.pie") {
    rows.push(["slice", "value", "percent", "n"]);
    for (const s of spec.slices) rows.push([pick(s.label, lang), n(s.v), n(s.pct), n(s.n)]);
  } else if (spec.kind === "chart.node_edge") {
    if (spec.recipe === "network") {
      rows.push(["node", "degree", "in", "out", "strength"]);
      for (const x of spec.nodes) rows.push([pick(x.label, lang), n(x.stats?.degree), n(x.stats?.in), n(x.stats?.out), n(x.stats?.strength)]);
    } else {
      rows.push(["from", "to", "kind", "estimate", "se", "lo", "hi", "p"]);
      for (const e of spec.edges) rows.push([e.from, e.to, e.kind, n(e.est?.b), n(e.est?.se), n(e.est?.ll), n(e.est?.ul), n(e.est?.p)]);
      for (const e of spec.effects) rows.push([pick(e.label, lang), "", e.source, n(e.est.b), n(e.est.se), n(e.est.ll), n(e.est.ul), n(e.est.p)]);
    }
  } else if (spec.kind === "chart.facet") {
    for (const p of spec.panels) {
      const t = chartTsv(p.spec, lang).split("\n");
      if (!rows.length) rows.push(["panel", ...t[0].split("\t")]);
      for (const line of t.slice(1)) rows.push([pick(p.label, lang), ...line.split("\t")]);
    }
  } else {
    rows.push(["layer", "x", "y", "lo", "hi"]);
    for (const L of spec.layers) {
      const lab = pick(L.label, lang);
      if (L.type === "band") L.pts.forEach((q) => rows.push([lab, n(q[0]), "", n(q[1]), n(q[2])]));
      else if (L.type === "rect") L.bars.forEach((b) => rows.push([lab, n(b.mid), n(b.y), n(b.x0), n(b.x1)]));
      else if (L.type === "bar") L.bars.forEach((b) => rows.push([lab, b.cat, n(b.y), n(b.lo), n(b.hi)]));
      else L.pts.forEach((q) => rows.push([lab, n(q[0]), n(q[1]), "", ""]));
    }
  }
  return rows.map((r) => r.join("\t")).join("\n");
}

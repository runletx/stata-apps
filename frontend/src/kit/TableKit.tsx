// Table Kit components: pure functions of (spec, view, lang). `KitTable` draws a TableLayout in the two modes
// (interactive browse view in the C3 tokens; black-and-white three-line paper table on a white sheet), with the
// heatmap view of a correlation matrix; `TableControls` edits the view (no Stata) or asks for a recipe change
// (`onRefetch`, which re-runs the read-only recipe). Ready to be registered as OpenUI components later: the props
// are the backend spec + a serialisable TableView.
import { useState } from "react";
import { heatColor, heatStops, inkOn, legendStops } from "../chartkit/heat";
import { ChoicePills, MultiPills, Icon, Segmented, Switch, useTheme } from "../design";
import { useLang } from "../i18n";
import { useK } from "./i18n";
import { layout, mergeView, MINUS, pick } from "./layout";
import type { MatrixSpec, ModelsSpec, GridSpec, TableLayout, TableSpec, TableView } from "./types";
import { GROUP_ROLES, MAX_GROUPS_FOR, stableChoices } from "./pickers";
import type { VarInfo } from "./transport";

export function KitTable(props: { spec: TableSpec; view: TableView; editing?: boolean; onView?: (v: Partial<TableView>) => void }) {
  const lang = useLang();
  const theme = useTheme();
  const { spec, view } = props;
  const lay = layout(spec, view, lang);
  const heat = spec.kind === "table.matrix" && view.matrix_view === "heatmap" && view.mode === "browse";
  const stops = heatStops(theme);
  const scale = spec.kind === "table.matrix" ? (spec as MatrixSpec).scale : undefined;
  const paper = view.mode === "paper";
  const K = useK();
  const sheet = (
    <div className={`tk-sheet ${paper ? "paper" : "browse"}`} data-testid="tk-sheet">
      {paper && lay.caption && <div className="tk-caption" data-testid="tk-caption">{lay.caption}</div>}
      <div className="table-wrap tk-scroll">
        <table className={`tk ${paper ? "tk-paper" : "tk-browse"} ${heat ? "tk-heat" : ""} tk-${spec.kind.slice(6)}`} data-testid="tk-table">
          <thead>
            {lay.head.map((row, ri) => (
              <tr key={ri} className={ri === lay.head.length - 1 ? "tk-head-last" : ""}>
                {expand(row).map(({ c, col }) => {
                  const cm = lay.cmid.some((m) => m.r === ri && m.c0 <= col && col <= m.c1);
                  return <th key={col} colSpan={c.span ?? 1} className={`a-${c.a}${cm ? " cmid" : ""}`} scope="col">{c.t}</th>;
                })}
              </tr>
            ))}
          </thead>
          <tbody>
            {lay.body.map((r, bi) => (
              <tr key={r.key} data-key={r.key} className={`k-${r.kind}${r.focus && !paper ? (view.focus_row ? " focus selected" : " focus") : ""}${r.sep ? " tk-sep" : ""}${pairEnd(lay, bi) ? " pair-end" : ""}`}>
                {r.cells.map((c, ci) => {
                  const bg = heat && ci > 0 && r.kind === "matrix" && c.h != null ? heatColor(c.h, stops, scale) : null;
                  const style = bg ? { background: bg, color: inkOn(bg) } : undefined;
                  const Tag = ci === 0 ? "th" : "td";
                  return (
                    <Tag key={ci} className={`a-${c.a}${bg ? " hc" : ""}${ci === 0 ? " lab" : " num"}`} style={style} title={c.tip}
                      scope={ci === 0 ? "row" : undefined} data-testid={ci === 0 ? undefined : `cell-${r.key}-${ci}`}>
                      {ci === 0 && props.editing && editable(r.kind) ? <RowEdit rowKey={r.key} label={c.t} view={view} onView={props.onView!} /> : c.t}
                    </Tag>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {heat && <HeatLegend stops={legendStops(stops, 5, scale)} />}
      {lay.notes.length > 0 && (
        <div className="tk-notes" data-testid="tk-notes">
          {lay.notes.map((n, i) => <p key={i}>{i === 0 && paper ? <><span className="tk-notes-label">{lang === "zh" ? "注：" : "Notes: "}</span>{n}</> : n}</p>)}
        </div>
      )}
    </div>
  );
  // like Chart Kit's paper figure, the three-line table is a white sheet on a grey desk under a short tag,
  // so a white table in the dark theme reads as the paper version on purpose (the sheet stays white in both themes)
  if (!paper) return sheet;
  return (
    <div className="tk-paper-desk" data-testid="tk-paper-desk">
      <p className="tk-paper-tag" data-testid="tk-paper-tag">{K.paperTableTag}</p>
      {sheet}
    </div>
  );
}

const editable = (k: string) => k === "coef" || k === "data" || k === "matrix" || k === "indicator" || k === "stat";

function expand(row: TableLayout["head"][number]) {
  const out: { c: (typeof row)[number]; col: number }[] = [];
  let col = 0;
  for (const c of row) { out.push({ c, col }); col += c.span ?? 1; }
  return out;
}

/** A coefficient row and its bracket row form one visual pair (hairline after the pair in the browse view). */
function pairEnd(lay: TableLayout, i: number): boolean {
  const r = lay.body[i], n = lay.body[i + 1];
  if (r.kind === "coef") return !n || n.kind !== "paren";
  if (r.kind === "matrix") return !n || (n.kind !== "matrix_p" && n.kind !== "matrix_n");
  if (r.kind === "matrix_p") return !n || n.kind !== "matrix_n";
  return r.kind === "paren" || r.kind === "matrix_n" || r.kind === "data" || r.kind === "indicator" || r.kind === "stat";
}

function HeatLegend({ stops }: { stops: string[] }) {
  return (
    <div className="tk-legend" aria-hidden="true" data-testid="heat-legend">
      <span className="num">{MINUS}1</span>
      {stops.map((c, i) => <i key={i} style={{ background: c }} />)}
      <span className="num">+1</span>
    </div>
  );
}

function RowEdit(props: { rowKey: string; label: string; view: TableView; onView: (v: Partial<TableView>) => void }) {
  const K = useK();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(props.label);
  const key = props.rowKey;
  const move = (dir: -1 | 1) => {
    const rows = [...document.querySelectorAll<HTMLElement>("table.tk tbody tr[data-key]")]
      .map((tr) => tr.dataset.key!).filter((k) => !k.includes("#") && !k.startsWith("eq:") && !k.startsWith("fe:") && !k.startsWith("stat:"));
    const i = rows.indexOf(key);
    const j = i + dir;
    if (i < 0 || j < 0 || j >= rows.length) return;
    [rows[i], rows[j]] = [rows[j], rows[i]];
    props.onView({ order: rows });
  };
  if (editing) {
    return (
      <form className="tk-rename" onSubmit={(e) => { e.preventDefault(); props.onView({ rename: { ...props.view.rename, [key]: text.trim() } }); setEditing(false); }}>
        <input value={text} aria-label={K.rename} autoFocus onInput={(e) => setText((e.target as HTMLInputElement).value)} data-testid={`rename-${key}`}
          onBlur={() => { props.onView({ rename: { ...props.view.rename, [key]: text.trim() } }); setEditing(false); }} />
      </form>
    );
  }
  const movable = !key.startsWith("fe:") && !key.startsWith("stat:");
  return (
    <span className="tk-rowedit">
      <span className="tk-rowlabel">{props.label}</span>
      <span className="tk-rowtools">
        {movable && <button type="button" className="ghost icon-mini" aria-label={K.up} title={K.up} onClick={() => move(-1)} data-testid={`up-${key}`}>↑</button>}
        {movable && <button type="button" className="ghost icon-mini" aria-label={K.down} title={K.down} onClick={() => move(1)} data-testid={`down-${key}`}>↓</button>}
        <button type="button" className="ghost icon-mini" aria-label={K.rename} title={K.rename} onClick={() => setEditing(true)} data-testid={`ren-${key}`}><Icon name="pencil" size={12} /></button>
        <button type="button" className="ghost icon-mini" aria-label={K.hide} title={K.hide}
          onClick={() => props.onView({ hidden: [...props.view.hidden, key] })} data-testid={`hide-${key}`}><Icon name="close" size={12} /></button>
      </span>
    </span>
  );
}

// ----------------------------------------------------------------------------- controls ----
const THRESHOLDS: Record<string, number[]> = { a: [0.1, 0.05, 0.01], b: [0.05, 0.01, 0.001] };

export function TableControls(props: {
  spec: TableSpec; view: TableView; onView: (v: Partial<TableView>) => void; onRefetch: (patch: Record<string, unknown>) => void;
  busy: boolean; vars: VarInfo[] | null; estimates: string[] | null; editing: boolean; setEditing: (b: boolean) => void;
}) {
  const K = useK();
  const lang = useLang();
  const { spec, view, onView } = props;
  const [more, setMore] = useState(false);
  const thKey = Object.entries(THRESHOLDS).find(([, v]) => JSON.stringify(v) === JSON.stringify(view.stars.thresholds))?.[0] ?? "custom";
  const [custom, setCustom] = useState(view.stars.thresholds.map((t) => t.toFixed(t < 0.01 ? 3 : 2)).join(" "));
  const [customBad, setCustomBad] = useState(false);
  const applyCustom = (s: string) => {
    setCustom(s);
    const xs = s.split(/[\s,，/]+/).filter(Boolean).map(Number);
    const ok = xs.length >= 1 && xs.length <= 3 && xs.every((x) => x > 0 && x < 1);
    setCustomBad(!ok);
    if (ok) onView({ stars: { ...view.stars, thresholds: [...xs].sort((a, b) => b - a), symbols: ["*", "**", "***"].slice(0, xs.length) } });
  };
  const dec = <Segmented name="tk-dec" label={K.decimals} value={view.decimals} testid="tk-decimals" onChange={(d) => onView({ decimals: d })}
    options={[0, 1, 2, 3, 4].map((d) => ({ value: d, label: String(d), testid: `tk-dec-${d}` }))} />;
  const starsCtl = (
    <div className="tk-stars">
      <Switch checked={view.stars.on} onChange={(on) => onView({ stars: { ...view.stars, on } })} label={K.stars} testid="tk-stars" />
      {view.stars.on && (
        <ChoicePills name="tk-thr" label={K.thresholds} value={thKey} testid="tk-thr"
          onChange={(k) => k === "custom" ? applyCustom(custom) : onView({ stars: { ...view.stars, thresholds: THRESHOLDS[k], symbols: ["*", "**", "***"] } })}
          options={[{ value: "a", label: "0.10 / 0.05 / 0.01" }, { value: "b", label: "0.05 / 0.01 / 0.001" }, { value: "custom", label: K.custom }]} />
      )}
      {view.stars.on && thKey === "custom" && (
        <span className="tk-custom">
          <input type="text" className="mono" value={custom} aria-label={K.thresholds} placeholder={K.thresholdsHint} aria-invalid={customBad}
            onInput={(e) => applyCustom((e.target as HTMLInputElement).value)} data-testid="tk-thr-input" />
          {customBad && <span className="hint xd-bad" role="alert">{K.thresholdsBad}</span>}
        </span>
      )}
    </div>
  );
  const modeCtl = <Segmented name="tk-mode" label={K.mode} value={view.mode} testid="tk-mode" onChange={(m) => onView({ mode: m })}
    options={[{ value: "browse", label: K.browse, testid: "tk-mode-browse" }, { value: "paper", label: K.paper, testid: "tk-mode-paper" }]} />;

  let main: any = null;
  let extra: any = null;
  if (spec.kind === "table.models") {
    const s = spec as ModelsSpec;
    const dist = new Set(s.models.map((m) => m.dist));
    const tLabel = dist.size === 1 ? (dist.has("z") ? "z" : "t") : K.tstat;
    main = (
      <>
        <div className="tk-field"><span className="tk-label">{K.paren}</span>
          <Segmented name="tk-paren" label={K.paren} value={view.paren} testid="tk-paren" onChange={(p) => onView({ paren: p })}
            options={[{ value: "se", label: K.se, testid: "tk-paren-se" }, { value: "t", label: tLabel, testid: "tk-paren-t" },
                      { value: "p", label: K.pval, testid: "tk-paren-p" }, { value: "ci", label: K.ci, testid: "tk-paren-ci" },
                      { value: "none", label: K.none, testid: "tk-paren-none" }]} /></div>
        <div className="tk-field"><span className="tk-label">{K.decimals}</span>{dec}</div>
        <div className="tk-field wide">{starsCtl}</div>
      </>
    );
    const cur = (spec.args?.estimates as string[]) ?? [];
    const shown = view.stats ?? s.default_stats ?? ["N"];
    const hasFactorFe = s.indicators.some((i) => i.source === "factor");
    extra = (
      <>
        <Switch checked={!!view.audit_note} onChange={(audit_note) => onView({ audit_note })}
          label={lang === "zh" ? "脚注显示共同 N、聚类数和数据验证状态" : "Footnote with common N, clusters and data status"} testid="tk-audit" />
        <div className="tk-field wide"><span className="tk-label">{K.statsRows}</span>
          <MultiPills label={K.statsRows} value={shown} itemTestid={v => `tk-stat-${v}`}
            options={s.stats.map(st => ({value: st.stat, label: pick(st.label, lang)}))}
            onToggle={(v, on) => onView({ stats: s.stats.map(x => x.stat).filter(k => k === v ? on : shown.includes(k)) })} /></div>
        {props.estimates && props.estimates.length > 0 && (
          <div className="tk-field wide"><span className="tk-label">{K.models}</span>
            <MultiPills label={K.models} value={cur} itemTestid={v => `tk-model-${v}`}
              options={props.estimates.map(n => ({value:n, label:n, disabled:props.busy || (cur.includes(n) && cur.length === 1)}))}
              onToggle={(v,on) => props.onRefetch({ estimates: on ? props.estimates!.filter(n => n === v || cur.includes(n)) : cur.filter(n => n !== v), labels:null })} /></div>
        )}
        <div className="tk-field wide tk-switches">
          {s.eform_available && <Switch checked={s.models.some((m) => m.eform && (view.eform ?? m.eform_default))} onChange={(on) => onView({ eform: on })} label={K.eform} testid="tk-eform" />}
          {hasFactorFe && <Switch checked={view.collapse_fe} onChange={(on) => onView({ collapse_fe: on })} label={K.collapseFe} testid="tk-collapse" />}
          <Switch checked={view.show_omitted} onChange={(on) => onView({ show_omitted: on })} label={K.showOmitted} testid="tk-omitted" />
        </div>
      </>
    );
  } else if (spec.kind === "table.matrix") {
    const m = spec as MatrixSpec;
    main = (
      <>
        <div className="tk-field"><span className="tk-label">{K.matrixView}</span>
          <Segmented name="tk-mv" label={K.matrixView} value={view.matrix_view} testid="tk-mv" onChange={(v) => onView({ matrix_view: v, mode: "browse" })}
            options={[{ value: "table", label: K.tableView, testid: "tk-mv-table" }, { value: "heatmap", label: K.heatView, testid: "tk-mv-heatmap" }]} /></div>
        <div className="tk-field"><span className="tk-label">{K.triangle}</span>
          <ChoicePills name="tk-tri" label={K.triangle} value={view.triangle} testid="tk-tri" onChange={(t) => onView({ triangle: t })}
            options={[{ value: "lower", label: K.lower }, { value: "upper", label: K.upper }, { value: "full", label: K.full }]} /></div>
        <div className="tk-field"><span className="tk-label">{K.method}</span>
          <Segmented name="tk-method" label={K.method} value={m.method ?? "pearson"} testid="tk-method" onChange={(v) => props.onRefetch({ method: v })}
            options={[{ value: "pearson", label: "Pearson", testid: "tk-method-pearson", disabled: props.busy }, { value: "spearman", label: "Spearman", testid: "tk-method-spearman", disabled: props.busy }]} /></div>
        <div className="tk-field"><span className="tk-label">{K.sample}</span>
          <Segmented name="tk-sample" label={K.sample} value={m.sample ?? "pairwise"} testid="tk-sample" onChange={(v) => props.onRefetch({ sample: v })}
            options={[{ value: "pairwise", label: K.pairwise, testid: "tk-sample-pairwise", disabled: props.busy }, { value: "listwise", label: K.listwise, testid: "tk-sample-listwise", disabled: props.busy }]} /></div>
        <div className="tk-field wide tk-switches">
          <Switch checked={view.show_p} onChange={(on) => onView({ show_p: on })} label={K.showP} testid="tk-show-p" />
          <Switch checked={view.show_n} onChange={(on) => onView({ show_n: on })} label={K.showN} testid="tk-show-n" />
        </div>
        <div className="tk-field wide">{starsCtl}</div>
      </>
    );
    extra = (
      <>
        <div className="tk-field"><span className="tk-label">{K.correction}</span>
          <ChoicePills name="tk-corr" label={K.correction} value={m.correction ?? "none"} testid="tk-corr" onChange={(v) => props.onRefetch({ correction: v })}
            options={[{ value: "none", label: K.noCorrection, disabled: props.busy }, { value: "bonferroni", label: "Bonferroni", disabled: props.busy }, { value: "sidak", label: "Šidák", disabled: props.busy }]} /></div>
        <div className="tk-field"><span className="tk-label">{K.decimals}</span>{dec}</div>
      </>
    );
  } else {
    const gspec = spec as GridSpec;
    const stats = (gspec.args?.stats as string[]) ?? [];
    const all = ["n", "mean", "sd", "min", "max", "p25", "p50", "p75", "p1", "p99", "sum", "var", "cv", "semean", "skewness", "kurtosis", "iqr", "range"];
    const by = (gspec.args?.by as string | null) ?? null;
    // fixed order (data order); the current group, if not listed, goes at the end, never to the front
    const cands = stableChoices(props.vars, [by], [...GROUP_ROLES, "string"], 12, MAX_GROUPS_FOR.summary);
    main = (
      <>
        <div className="tk-field"><span className="tk-label">{K.decimals}</span>{dec}</div>
        <div className="tk-field"><span className="tk-label">{K.sample}</span>
          <Segmented name="tk-gsample" label={K.sample} value={(gspec.args?.sample as string) ?? "per-variable"} testid="tk-gsample" onChange={(v) => props.onRefetch({ sample: v })}
            options={[{ value: "per-variable", label: K.perVariable, testid: "tk-gsample-per", disabled: props.busy }, { value: "listwise", label: K.listwise, testid: "tk-gsample-listwise", disabled: props.busy }]} /></div>
        {cands.length > 0 && (
          <div className="tk-field wide"><span className="tk-label">{K.groupBy}</span>
            <ChoicePills name="tk-by" label={K.groupBy} value={by ?? ""} testid="tk-by" onChange={(v) => props.onRefetch({ by: v || null })}
              options={[{ value: "", label: K.noGroup, disabled: props.busy }, ...cands.map((c) => ({ value: c, label: c, disabled: props.busy }))]} /></div>
        )}
      </>
    );
    extra = (
      <div className="tk-field wide"><span className="tk-label">{K.statistics}</span>
        <MultiPills label={K.statistics} value={stats} itemTestid={v => `tk-gstat-${v}`}
          options={all.map(st => ({value:st, label:STAT_SHORT[lang][st] ?? st, disabled:props.busy || (stats.includes(st) && stats.length === 1)}))}
          onToggle={(v,on) => props.onRefetch({ stats: on ? [...stats,v] : stats.filter(x => x !== v) })} /></div>
    );
  }
  return (
    <div className="tk-controls" data-testid="tk-controls">
      <div className="tk-modes">{spec.kind !== "table.matrix" || view.matrix_view === "table" ? modeCtl : null}</div>
      <div className="tk-fields">{main}</div>
      <div className="tk-more-row">
        <button type="button" className="link" aria-expanded={more} onClick={() => setMore(!more)} data-testid="tk-more">{K.more}</button>
        <button type="button" className="link" aria-pressed={props.editing} onClick={() => props.setEditing(!props.editing)} data-testid="tk-edit">{props.editing ? K.doneRows : K.editRows}</button>
        {view.hidden.length > 0 && <button type="button" className="link" onClick={() => onView({ hidden: [] })} data-testid="tk-unhide">{K.hiddenRows(view.hidden.length)} · {K.showAll}</button>}
        <button type="button" className="link" onClick={() => onView(mergeView(spec.kind, { mode: view.mode }))} data-testid="tk-reset">{K.reset}</button>
        {view.mode === "paper" && (
          <label className="tk-tnum"><span>{K.tableNumber}</span>
            <input type="text" className="mono" value={view.table_number ?? ""} maxLength={8} data-testid="tk-tnum"
              onInput={(e) => onView({ table_number: (e.target as HTMLInputElement).value || null })} /></label>
        )}
      </div>
      {more && <div className="tk-fields tk-extra" data-testid="tk-extra">{extra}</div>}
    </div>
  );
}

const STAT_SHORT: Record<"en" | "zh", Record<string, string>> = {
  en: { n: "N", mean: "Mean", sd: "SD", min: "Min", max: "Max", p25: "P25", p50: "Median", p75: "P75", p1: "P1", p99: "P99", sum: "Sum",
        var: "Variance", cv: "CV", semean: "SE(mean)", skewness: "Skewness", kurtosis: "Kurtosis", iqr: "IQR", range: "Range" },
  zh: { n: "N", mean: "均值", sd: "标准差", min: "最小值", max: "最大值", p25: "P25", p50: "中位数", p75: "P75", p1: "P1", p99: "P99", sum: "合计",
        var: "方差", cv: "变异系数", semean: "均值标准误", skewness: "偏度", kurtosis: "峰度", iqr: "四分位距", range: "极差" },
};

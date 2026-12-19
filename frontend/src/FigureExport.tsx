import { useEffect, useMemo, useState } from "react";
import { buildFigureSvg, FIG_SIZES, renderPng, toBase64, type FigLang, type FigSize, type FigureSeries } from "./figure";
import { Segmented, Switch } from "./design";
import type { FigOpts } from "./EsExport";
import { useLang } from "./i18n";
import type { EngineTransport } from "./transport";

type Fmt = "svg" | "png" | "pdf";

/** "导出图表": the paper figure (separate from the interactive chart). SVG / PNG (300 dpi) are drawn here;
 *  PDF is drawn by Stata from the same result (not offered with the Mock engine). "保存…" opens the shared export
 *  dialog (folder + name, never overwrites); "下载" is offered only when the host lets the panel hand over a file. */
export function FigureExport(props: {
  transport: EngineTransport;
  canDownload: boolean;
  jobId: string | null;
  series: FigureSeries[];
  level: number;
  range: [number, number];
  baselineJobId: string | null;
  isMock: boolean;
  disabled: boolean;
  /** Text language inside the paper figure: its own saved preference, independent of the interface language. */
  figLang: FigLang;
  onFigLang: (l: FigLang) => void;
  /** size / title: held by the Lab so the export dialog draws the same figure */
  opts: FigOpts;
  onOpts: (o: FigOpts) => void;
  /** open the export dialog with this format */
  onSave: (fmt: Fmt) => void;
}) {
  const { transport, jobId } = props;
  const { size, withTitle } = props.opts;
  const setSize = (s: FigSize) => props.onOpts({ ...props.opts, size: s });
  const setWithTitle = (w: boolean) => props.onOpts({ ...props.opts, withTitle: w });
  const lang = props.figLang, setLang = props.onFigLang;
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const zh = useLang() === "zh";

  useEffect(() => {
    setErr(null); setMsg(null);
  }, [jobId]);

  const fig = useMemo(() => buildFigureSvg(props.series, { size, lang, level: props.level, range: props.range, title: withTitle }),
    [props.series, size, lang, props.level, props.range, withTitle]);
  const base = `event_study_${size}`;

  const run = async (f: () => Promise<void>) => {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      await f();
    } catch (e: any) {
      setErr(String(e?.message ?? e));
    } finally {
      setBusy(false);
    }
  };

  const content = async (fmt: Fmt) => (fmt === "svg" ? fig.svg : fmt === "png" ? toBase64(await renderPng(fig, 300)) : undefined);

  const download = (fmt: "svg" | "png") => run(async () => {
    if (!transport.download) return;
    const c = await content(fmt);
    const ok = await transport.download(`${base}.${fmt}`, fmt === "svg" ? "image/svg+xml" : "image/png",
      fmt === "svg" ? { text: c } : { base64: c });
    setMsg(ok ? (zh ? `已交给宿主下载：${base}.${fmt}` : `Handed to the host for download: ${base}.${fmt}`)
      : (zh ? "宿主没有接受下载，请改用「保存到…」" : "The host did not accept the download; use “Save to…” instead"));
  });

  const dis = props.disabled || busy || !jobId;
  const z = FIG_SIZES[size];
  return (
    <div className="figure-export" data-testid="figure-export">
      <div className="fx-options">
        <Segmented name="fig-size" label={zh ? "尺寸" : "Size"} value={size} onChange={setSize}
          options={(["single", "double"] as FigSize[]).map((v) => ({ value: v, label: v === "single" ? (zh ? "单栏 3.5″" : "Single 3.5″") : (zh ? "双栏 7″" : "Double 7″"), testid: `fig-size-${v}` }))} />
        <Segmented name="fig-lang" label={zh ? "图中文字" : "Figure text"} value={lang} onChange={setLang}
          options={(["en", "zh"] as FigLang[]).map((v) => ({ value: v, label: v === "en" ? "English" : "中文", testid: `fig-lang-${v}` }))} />
        <Switch label={zh ? "包含标题" : "Include title"} testid="fig-title" checked={withTitle} onChange={setWithTitle} />
        <span className="hint num">{z.w}×{z.h} in · {zh ? "字号" : "type"} {z.title}/{z.tick}/{z.note} pt · {zh ? "白底黑灰（学术主题）" : "black on white (academic theme)"}</span>
      </div>
      <div className="fx-preview" data-testid="fig-preview" aria-label={zh ? "导出图预览" : "Figure preview"}
        dangerouslySetInnerHTML={{ __html: fig.svg }} />
      <div className="form-actions fx-actions">
        {props.canDownload && transport.download && (
          <>
            <button className="primary" data-testid="fig-dl-svg" onClick={() => download("svg")} disabled={dis}>{zh ? "下载 SVG" : "Download SVG"}</button>
            <button data-testid="fig-dl-png" onClick={() => download("png")} disabled={dis}>{zh ? "下载 PNG · 300 dpi" : "Download PNG · 300 dpi"}</button>
          </>
        )}
        <button data-testid="fig-save-svg" onClick={() => props.onSave("svg")} disabled={dis}>{zh ? "保存 SVG…" : "Save SVG…"}</button>
        <button data-testid="fig-save-png" onClick={() => props.onSave("png")} disabled={dis}>{zh ? "保存 PNG…" : "Save PNG…"}</button>
        <button data-testid="fig-save-pdf" onClick={() => props.onSave("pdf")} disabled={dis || props.isMock}
          title={props.isMock ? (zh ? "Mock 模式没有 Stata，不能生成 PDF" : "No Stata in Mock mode: no PDF") : (zh ? "由 Stata 按同一规范绘制并 graph export" : "Drawn by Stata to the same specification (graph export)")}>
          {zh ? "用 Stata 生成 PDF…" : "PDF via Stata…"}</button>
      </div>
      {withTitle && <div className="hint">{zh ? "标题只加在 SVG / PNG 上；Stata 生成的 PDF 不带标题（标题通常写在论文的图注里）。" : "The title is added to SVG / PNG only; the Stata PDF has none (the paper's caption usually carries it)."}</div>}
      {props.isMock && (
        <div className="hint" data-testid="fig-pdf-mock-note">
          {zh ? "PDF 由真 Stata 绘制（graph export），演示模式没有运行 Stata，所以不提供。SVG 是矢量图，可以直接放进论文；或在装了 Stata 的电脑上运行导出的 do-file，它包含画同一张图的代码。"
            : "演示模式没有运行 Stata (demo mode runs no Stata), so the PDF (drawn by Stata with graph export) is not offered. SVG is vector and goes straight into a paper; the exported do-file also contains the code for the same figure."}
        </div>
      )}
      {msg && <div className="hint" role="status">{msg}</div>}
      {err && <div className="notice-row error" data-testid="fig-error" role="alert">{zh ? "导出失败：" : "Export failed: "}{err}</div>}
    </div>
  );
}

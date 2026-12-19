// Event Study Lab <-> shared export dialog: one "导出研究文件" dialog for the do-file and the paper figure.
// .do is written by es_export_do (with the optional data snapshot); SVG / PNG are drawn here (figure.ts) and
// written by es_figure; PDF is drawn by Stata (not with the Mock engine). The server checks every path again
// and never overwrites; the panel-only tools cannot be called by the model, so "保存文件" is the user's consent.
import { useEffect, useState } from "react";
import { ExportDialog, ExportSavedRow, type ExportFormatOption, type ExportRequest, type ExportSaved } from "./ExportDialog";
import { buildFigureSvg, renderPng, toBase64, type FigLang, type FigSize, type FigureSeries } from "./figure";
import { cleanName } from "./exportPath";
import { useLang } from "./i18n";
import type { EngineTransport } from "./transport";
import type { ExportResult } from "./types";

export type EsExportFormat = "do" | "svg" | "png" | "pdf";
export interface FigOpts { size: FigSize; withTitle: boolean }

export function useEsExport(p: {
  transport: EngineTransport;
  jobId: string | null;
  isMock: boolean;
  canDownload: boolean;
  figure: { series: FigureSeries[]; level: number; range: [number, number]; baselineJobId: string | null; lang: FigLang; opts: FigOpts };
  /** the paper figure can be drawn for this result (not under-identified) */
  figureOK: boolean;
}) {
  const { transport, jobId } = p;
  const zh = useLang() === "zh";
  const [open, setOpen] = useState<null | { format: EsExportFormat; info: ExportResult }>(null);
  const [saved, setSaved] = useState<null | { saved: ExportSaved; kind: "do" | "fig" }>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  // a new result: close the dialog and forget the last save
  useEffect(() => { setOpen(null); setSaved(null); setErr(null); }, [jobId]);

  const start = async (format: EsExportFormat) => {
    if (!jobId) return;
    setLoading(true);
    setErr(null);
    setSaved(null);
    try {
      const info = await transport.exportDo(jobId); // code + suggested folder / name + snapshot facts; writes nothing
      setOpen({ format, info });
    } catch (e: any) {
      setErr(String(e?.message ?? e));
    } finally {
      setLoading(false);
    }
  };

  const f = p.figure;
  const svgOf = () => buildFigureSvg(f.series, { size: f.opts.size, lang: f.lang, level: f.level, range: f.range, title: f.opts.withTitle });
  const content = async (fmt: "svg" | "png" | "pdf") => {
    if (fmt === "pdf") return undefined;
    const fig = svgOf();
    return fmt === "svg" ? fig.svg : toBase64(await renderPng(fig, 300));
  };

  const formats: ExportFormatOption[] = [
    { value: "do", label: "Stata .do", ext: ".do" },
    { value: "svg", label: "SVG", ext: ".svg", disabled: !p.figureOK },
    { value: "png", label: "PNG", ext: ".png", disabled: !p.figureOK },
    { value: "pdf", label: "PDF", ext: ".pdf", disabled: !p.figureOK || p.isMock,
      title: p.isMock ? (zh ? "Mock 模式没有 Stata，不能生成 PDF" : "No Stata in Mock mode: no PDF") : (zh ? "由 Stata 按同一规范绘制并 graph export" : "Drawn by Stata to the same specification (graph export)") },
  ];

  const onSave = async (req: ExportRequest): Promise<ExportSaved> => {
    if (!jobId) throw new Error("no result");
    if (req.format === "do") {
      const r = await transport.exportDo(jobId, { path: req.path, write: true, snapshot: req.snapshot });
      return { path: r.path ?? req.path, snapshotPath: r.snapshot_path };
    }
    const fmt = req.format as "svg" | "png" | "pdf";
    const r = await transport.figure({ jobId, format: fmt, path: req.path, write: true, content: await content(fmt),
      level: f.level, range: f.range, size: f.opts.size, baselineJobId: f.baselineJobId });
    return { path: r.path ?? req.path, bytes: r.bytes };
  };

  const info = open?.info;
  const baseName = cleanName(info?.suggested_name || "event_study");
  const dialog = open && info && (
    <ExportDialog key={`${jobId}-${open.format}`} formats={formats} initialFormat={open.format} initialDir={info.default_dir ?? null}
      nameFor={(fmt) => fmt === "do" ? baseName : `${baseName.replace(/^event_study_/, "event_study_fig_")}_${f.opts.size}`}
      snapshotFor={(fmt) => fmt === "do" && info.snapshot_needed ? { needed: true, vars: info.snapshot_vars, rows: info.snapshot_N } : null}
      pickFolder={(initial) => transport.pickFolder(initial)}
      onSave={onSave}
      onSaved={(s, req) => { setSaved({ saved: s, kind: req.format === "do" ? "do" : "fig" }); setOpen(null); }}
      onClose={() => setOpen(null)}
      busyFor={(fmt) => fmt === "pdf" ? (zh ? "Stata 绘图中…" : "Stata is drawing…") : null}
      noteFor={(fmt) => fmt === "pdf" ? <p className="hint xd-sub">{zh
        ? "PDF 在当前 Stata 会话里由临时 frame 绘制，不改动你的数据、frame 和估计结果；坐标轴文字为英文，字体跟随 Stata 的图形字体设置。"
        : "The PDF is drawn in the current Stata session from a temporary frame; your data, frames and estimates are untouched; axis text is English, the font follows Stata's graph font."}</p>
        : fmt === "do" && info.data_source.kind === "file" ? <p className="hint xd-sub">{zh ? `do-file 直接读取原始数据：${info.data_source.path}` : `The do-file loads the original data: ${info.data_source.path}`}</p> : null}
      download={p.canDownload && transport.download ? {
        label: transport.kind === "http" ? "browser" : "host",
        can: (fmt, snap) => fmt === "svg" || fmt === "png" || (fmt === "do" && !snap && !info.snapshot_needed),
        run: async (fmt, file) => {
          if (fmt === "do") return transport.download!(file, "text/plain", { text: info.code });
          const c = await content(fmt as "svg" | "png");
          return transport.download!(file, fmt === "svg" ? "image/svg+xml" : "image/png", fmt === "svg" ? { text: c } : { base64: c });
        },
      } : undefined} />
  );

  const savedRow = saved && (
    <ExportSavedRow saved={saved.saved} testid={saved.kind === "do" ? "save-done" : "fig-done"}
      reveal={(path) => transport.reveal(path)} />
  );
  const errRow = err && <div className="notice-row error" data-testid="export-error" role="alert">{zh ? "导出失败：" : "Export failed: "}{err}</div>;

  return { start, dialog, savedRow, errRow, busy: loading, isOpen: !!open };
}

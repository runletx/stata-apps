import { useEffect, useState } from "react";
import type { EngineTransport } from "./transport";
import type { ExportResult } from "./types";
import { useLang } from "./i18n";

/** "复制 Stata 代码" for the shown result: the code goes to the clipboard, or is shown to copy by hand.
 *  Saving the .do file is the shared export dialog (EsExport.tsx / ExportDialog.tsx). */
export function useDoExport(transport: EngineTransport, jobId: string | null) {
  const [code, setCode] = useState<ExportResult | null>(null);
  const [copied, setCopied] = useState<"ok" | "manual" | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // a new result: forget the previous export
  useEffect(() => {
    setCode(null); setCopied(null); setErr(null);
  }, [jobId]);

  const run = async <T,>(f: () => Promise<T>): Promise<T | null> => {
    setBusy(true);
    setErr(null);
    try {
      return await f();
    } catch (e: any) {
      setErr(String(e?.message ?? e));
      return null;
    } finally {
      setBusy(false);
    }
  };

  const copy = async () => {
    if (!jobId) return;
    const r = await run(() => transport.exportDo(jobId));
    if (!r) return;
    setCode(r);
    try {
      await navigator.clipboard.writeText(r.code);
      setCopied("ok");
    } catch {
      setCopied("manual"); // sandboxed hosts may block the clipboard: the code is shown below to copy by hand
    }
  };

  return { code, copied, err, busy, copy, close: () => { setCode(null); setCopied(null); } };
}
export type DoExport = ReturnType<typeof useDoExport>;

export function DoExportPanel({ x }: { x: DoExport }) {
  const zh = useLang() === "zh";
  const { code, copied, err } = x;
  return (
    <div className="export" data-testid="export">
      {copied === "ok" && <div className="notice-row neutral" data-testid="copy-ok" role="status">{zh ? "已复制到剪贴板" : "Copied to the clipboard"}</div>}
      {copied === "manual" && <div className="notice-row neutral" data-testid="copy-manual" role="status">
        {zh ? "宿主不允许直接写剪贴板，请在下面的框里全选复制" : "The host blocks the clipboard: select all in the box below and copy"}</div>}
      {err && <div className="notice-row error" data-testid="copy-error" role="alert">{zh ? "导出失败：" : "Export failed: "}{err}</div>}
      {code && (
        <details className="code" open={copied === "manual"}>
          <summary>{zh ? `Stata 代码（${code.code.split("\n").length} 行）` : `Stata code (${code.code.split("\n").length} lines)`}</summary>
          <textarea readOnly data-testid="do-code" value={code.code} rows={14} spellCheck={false}
            onFocus={(e) => e.currentTarget.select()} />
        </details>
      )}
    </div>
  );
}

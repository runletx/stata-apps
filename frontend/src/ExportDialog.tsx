// Shared "导出研究文件" dialog. Drawn inside the card (no browser popup: a host
// may clip popups of the iframe). Format · folder (native "choose a folder" via the local server, typed path as
// the fallback) · file name · optional data snapshot · cancel / save. The caller does the saving; the server
// still refuses to overwrite, and a refusal is shown here as a name conflict. Reused by every panel that saves
// research files (Event Study now; Graph Viewer / Chart Kit later).
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Icon, Segmented } from "./design";
import { isConflict, joinPath, looksAbsolute, nameProblem, shortDir, snapshotName, type NameProblem } from "./exportPath";
import { useLang } from "./i18n";
import type { PickFolderResult } from "./transport";

export interface ExportFormatOption { value: string; label: string; ext: string; disabled?: boolean; title?: string }
export interface SnapshotInfo {
  /** a snapshot is needed for an exact rerun (the data is not an unchanged .dta file) */
  needed: boolean;
  vars?: number | null;
  rows?: number | null;
}
export interface ExportRequest { format: string; dir: string; name: string; path: string; snapshot: boolean }
export interface ExportSaved { additional?: string[]; path: string; snapshotPath?: string | null; bytes?: number | null }

const S = {
  en: {
    title: "Export research file", close: "Close", format: "File format", folder: "Save to", browse: "Browse…",
    name: "File name", snapshot: "Also save the data snapshot needed to reproduce it",
    snapDetail: (f: string, v?: number | null, n?: number | null) =>
      [f, v != null ? `${v} variables` : "", n != null ? `${n.toLocaleString("en-US")} rows` : ""].filter(Boolean).join(" · "),
    noSnap: "Without the snapshot this .do reproduces the result only if the original data is unchanged; the file header says so too.",
    conflict: "A file with this name already exists. Choose another name.", cancel: "Cancel", save: "Save file",
    saving: "Saving…", picking: "Waiting for the folder window…",
    manual: "Type the full path of a folder", manualWhy: (r: string) => `This computer's folder window is not available here (${r}). Type the folder instead.`,
    manualTimeout: "The folder window was closed after 2 minutes without a choice. Type the folder, or browse again.",
    typeFolder: "Type the folder instead", useBrowse: "Use the folder window",
    folderBad: "Enter an absolute folder path (for example D:\\research\\paper1)", chooseFolder: "Choose a folder",
    names: { empty: "Enter a file name", chars: 'Not allowed in a file name: \\ / : * ? " < > | ` $', reserved: "Reserved name in Windows",
      dot: "A name cannot end with a dot or space", long: "Name too long (max 120 characters)" } as Record<Exclude<NameProblem, null>, string>,
    noOverwrite: "Existing files are never overwritten.", failed: "Export failed: ",
    download: "Let Claude download", downloadBrowser: "Download in the browser", downloadNo: "The host did not accept the download.",
    downloaded: (n: string) => `Handed over for download: ${n}`,
  },
  zh: {
    title: "导出研究文件", close: "关闭", format: "文件格式", folder: "保存位置", browse: "浏览…",
    name: "文件名称", snapshot: "同时保存复现所需的数据快照",
    snapDetail: (f: string, v?: number | null, n?: number | null) =>
      [f, v != null ? `${v} 个变量` : "", n != null ? `${n.toLocaleString("en-US")} 行` : ""].filter(Boolean).join(" · "),
    noSnap: "不保存快照时，这个 .do 只有在原始数据不变时才能复现（.do 文件头部也会写明）。",
    conflict: "已存在同名文件，请换一个名字", cancel: "取消", save: "保存文件",
    saving: "正在保存…", picking: "等待选择文件夹窗口…",
    manual: "输入文件夹的完整路径", manualWhy: (r: string) => `本机的选择文件夹窗口在这里不可用（${r}），请直接输入文件夹。`,
    manualTimeout: "选择文件夹窗口 2 分钟没有操作，已关闭。可以直接输入文件夹，或再浏览一次。",
    typeFolder: "改用手动输入路径", useBrowse: "改用选择文件夹窗口",
    folderBad: "请输入完整的文件夹路径（例如 D:\\research\\paper1）", chooseFolder: "请选择保存位置",
    names: { empty: "请输入文件名", chars: '文件名不能包含 \\ / : * ? " < > | ` $', reserved: "这是 Windows 保留的名字",
      dot: "文件名不能以点或空格结尾", long: "文件名太长（最多 120 个字符）" } as Record<Exclude<NameProblem, null>, string>,
    noOverwrite: "已存在的文件不会被覆盖。", failed: "导出失败：",
    download: "交给 Claude 下载", downloadBrowser: "用浏览器下载", downloadNo: "宿主没有接受下载。",
    downloaded: (n: string) => `已交给宿主下载：${n}`,
  },
};

export function ExportDialog(props: {
  formats: ExportFormatOption[];
  initialFormat: string;
  /** starting folder (the last export folder, else the project folder guess); null = type it */
  initialDir: string | null;
  /** suggested file name (without extension) for a format */
  nameFor: (format: string) => string;
  /** data snapshot choice, only for formats that have one (.do) */
  snapshotFor?: (format: string) => SnapshotInfo | null;
  pickFolder: (initial: string | null) => Promise<PickFolderResult>;
  onSave: (req: ExportRequest) => Promise<ExportSaved>;
  onSaved: (saved: ExportSaved, req: ExportRequest) => void;
  onClose: () => void;
  /** single-file hand-over (host downloadFile / browser download), offered when the folder window is unavailable */
  download?: { label: "host" | "browser"; can: (format: string, snapshot: boolean) => boolean;
    run: (format: string, fileName: string) => Promise<boolean> };
  /** extra line under the form for a format (e.g. how the PDF is drawn) */
  noteFor?: (format: string) => ReactNode;
  /** label of the busy state for a format (e.g. "Stata is drawing…") */
  busyFor?: (format: string) => string | null;
  testid?: string;
}) {
  const t = S[useLang()];
  const titleId = useId();
  const [format, setFormat] = useState(props.initialFormat);
  const [dir, setDir] = useState<string>(props.initialDir ?? "");
  const [manual, setManual] = useState<null | { why: string }>(props.initialDir ? null : { why: "" });
  const [name, setName] = useState(props.nameFor(props.initialFormat));
  const [nameEdited, setNameEdited] = useState(false);
  const [snapshot, setSnapshot] = useState(true);
  const [busy, setBusy] = useState<null | "pick" | "save" | "download">(null);
  const [conflict, setConflict] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const nameRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => { nameRef.current?.focus(); nameRef.current?.select(); }, []);

  const fmt = props.formats.find((f) => f.value === format) ?? props.formats[0];
  const [extra, setExtra] = useState<string[]>([]);
  const snap = props.snapshotFor?.(extra.includes("do") ? "do" : format) ?? null;
  const problem = nameProblem(name);
  const dirOk = !!dir.trim() && (!manual || looksAbsolute(dir));
  const willSnapshot = !!snap?.needed && snapshot;

  const changeFormat = (v: string) => {
    setFormat(v);
    setExtra([]);
    setConflict(false);
    setErr(null);
    if (!nameEdited) setName(props.nameFor(v));
  };

  const browse = async () => {
    setBusy("pick");
    setErr(null);
    try {
      const r = await props.pickFolder(dir || props.initialDir);
      if (!r.available) setManual({ why: r.timed_out ? "timeout" : (r.reason ?? "") });
      else if (r.path) { setDir(r.path); setConflict(false); }
      else if (r.rejected) setErr(r.rejected);
    } catch (e: any) {
      setManual({ why: String(e?.message ?? e) });
    } finally {
      setBusy(null);
    }
  };

  const save = async () => {
    if (problem || !dirOk || fmt.disabled) return;
    const req: ExportRequest = { format, dir: dir.trim(), name: name.trim(), path: joinPath(dir, name, fmt.ext), snapshot: format === "do" && willSnapshot };
    setBusy("save");
    setErr(null);
    setConflict(false);
    const completed: ExportSaved[] = [];
    try {
      completed.push(await props.onSave(req));
      for (const value of extra) {
        const option = props.formats.find(f => f.value === value)!;
        completed.push(await props.onSave({ ...req, format: value, path: joinPath(dir, name, option.ext),
          snapshot: value === "do" && willSnapshot }));
      }
      props.onSaved({ ...completed[0], additional: completed.slice(1).map(r => r.path),
        snapshotPath: completed.find(r => r.snapshotPath)?.snapshotPath }, req);
    } catch (e: any) {
      const m = String(e?.message ?? e);
      if (completed.length) setMsg(completed.map(r => r.path).join(", "));
      if (isConflict(m)) setConflict(true); else setErr(m);
    } finally {
      setBusy(null);
    }
  };

  const dl = !extra.length && props.download && manual && props.download.can(format, willSnapshot) ? props.download : null;
  const download = async () => {
    if (!dl || problem) return;
    const file = `${name.trim()}${fmt.ext}`;
    setBusy("download");
    setErr(null);
    try {
      setMsg((await dl.run(format, file)) ? t.downloaded(file) : t.downloadNo);
    } catch (e: any) {
      setErr(String(e?.message ?? e));
    } finally {
      setBusy(null);
    }
  };

  const busyText = busy === "pick" ? t.picking : busy === "save" ? (props.busyFor?.(format) ?? t.saving) : null;
  return (
    <section className="xd" role="dialog" aria-modal="false" aria-labelledby={titleId} data-testid={props.testid ?? "export-dialog"}
      onKeyDown={(e) => { if (e.key === "Escape" && busy !== "save") { e.stopPropagation(); props.onClose(); } }}>
      <header className="xd-head">
        <h2 id={titleId}>{t.title}</h2>
        <button type="button" className="ghost xd-x" aria-label={t.close} title={t.close} onClick={props.onClose} disabled={busy === "save"}
          data-testid="export-close"><Icon name="close" /></button>
      </header>
      <div className="xd-body">
        <div className="xd-row">
          <span className="xd-label" id={`${titleId}-fmt`}>{t.format}</span>
          <div className="xd-ctl">
            <Segmented name={`${titleId}-format`} label={t.format} value={format} onChange={changeFormat} testid="export-format"
              options={props.formats.map((f) => ({ value: f.value, label: f.label, disabled: f.disabled || busy === "save", title: f.title, testid: `export-fmt-${f.value}` }))} />
            <div className="chips">
              <span className="hint">{t === S.zh ? "同时保存" : "Also save"}</span>
              {props.formats.filter(f => f.value !== format && !f.disabled).map(f =>
                <label className="chip" key={f.value}><input type="checkbox" checked={extra.includes(f.value)}
                  data-testid={`export-also-${f.value}`} disabled={!!busy}
                  onChange={e => setExtra(e.target.checked ? [...extra, f.value] : extra.filter(v => v !== f.value))} />
                  {f.label}</label>)}
            </div>
          </div>
        </div>
        <div className="xd-row">
          <label className="xd-label" htmlFor={`${titleId}-dir`}>{t.folder}</label>
          <div className="xd-ctl">
            {manual ? (
              <input id={`${titleId}-dir`} type="text" className="xd-dir-input mono" data-testid="export-dir" value={dir} spellCheck={false}
                placeholder={t.manual} aria-invalid={!!dir.trim() && !looksAbsolute(dir)}
                onChange={(e) => { setDir(e.target.value); setConflict(false); }} />
            ) : (
              <div className="xd-folder">
                <span className="xd-dir" id={`${titleId}-dir`} title={dir} data-testid="export-dir-label">
                  <Icon name="folder" /><span className="xd-dir-text">{shortDir(dir) || t.chooseFolder}</span>
                </span>
                <button type="button" onClick={browse} disabled={!!busy} data-testid="export-browse">{t.browse}</button>
              </div>
            )}
            {manual && (
              <div className="hint xd-sub" data-testid="export-manual-note">
                {manual.why === "timeout" ? t.manualTimeout : manual.why ? t.manualWhy(manual.why) : null}
                {manual.why === "timeout" && <> <button type="button" className="link" onClick={() => { setManual(null); void browse(); }}>{t.useBrowse}</button></>}
              </div>
            )}
            {manual && !!dir.trim() && !looksAbsolute(dir) && <div className="hint xd-sub xd-bad" role="alert">{t.folderBad}</div>}
            {!manual && <div className="xd-sub"><button type="button" className="link xd-switch" onClick={() => setManual({ why: "" })} data-testid="export-type-folder">{t.typeFolder}</button></div>}
          </div>
        </div>
        <div className="xd-row">
          <label className="xd-label" htmlFor={`${titleId}-name`}>{t.name}</label>
          <div className="xd-ctl">
            <div className="xd-name">
              <input id={`${titleId}-name`} ref={nameRef} type="text" className="mono" data-testid="export-name" value={name} spellCheck={false}
                aria-invalid={!!problem} aria-describedby={problem ? `${titleId}-nameerr` : undefined}
                onChange={(e) => { setName(e.target.value); setNameEdited(true); setConflict(false); }}
                onKeyDown={(e) => { if (e.key === "Enter") void save(); }} />
              <span className="xd-ext mono" data-testid="export-ext">{fmt.ext}</span>
            </div>
            {problem && <div className="hint xd-sub xd-bad" id={`${titleId}-nameerr`} role="alert" data-testid="export-name-problem">{t.names[problem]}</div>}
            {snap && snap.needed && (
              <div className="xd-snap">
                <label className="check">
                  <input type="checkbox" data-testid="export-snapshot" checked={snapshot} disabled={busy === "save"}
                    onChange={(e) => setSnapshot(e.currentTarget.checked)} />
                  <span>{t.snapshot}</span>
                </label>
                <div className="hint xd-snap-detail num" data-testid="export-snapshot-detail">{t.snapDetail(snapshotName(name || "event_study"), snap.vars, snap.rows)}</div>
                {!snapshot && <div className="notice-row caution xd-sub" data-testid="export-no-snapshot"><Icon name="info" /><span>{t.noSnap}</span></div>}
              </div>
            )}
          </div>
        </div>
        {props.noteFor?.(format)}
      </div>
      {conflict && <div className="notice-row caution xd-notice" role="alert" data-testid="export-conflict"><Icon name="info" /><span>{t.conflict}</span></div>}
      {err && <div className="notice-row error xd-notice" role="alert" data-testid="export-error">{t.failed}{err}</div>}
      {msg && <div className="hint xd-notice" role="status">{msg}</div>}
      <footer className="xd-foot">
        <span className="hint xd-status" role="status">{busyText ?? t.noOverwrite}</span>
        {dl && <button type="button" onClick={download} disabled={!!busy || !!problem} data-testid="export-download">
          {dl.label === "host" ? t.download : t.downloadBrowser}</button>}
        <button type="button" className="btn secondary" onClick={props.onClose} disabled={busy === "save"} data-testid="export-cancel">{t.cancel}</button>
        <button type="button" className="btn primary" onClick={save} disabled={!!busy || !!problem || !dirOk || !!fmt.disabled}
          data-testid="export-save">{t.save}</button>
      </footer>
    </section>
  );
}

/** One line after a successful save: the path, the snapshot, and "show in folder" (local server only). */
export function ExportSavedRow(props: { saved: ExportSaved; reveal?: (path: string) => Promise<boolean>; testid: string; onClose?: () => void }) {
  const zh = useLang() === "zh";
  const { saved } = props;
  const [shown, setShown] = useState<null | boolean>(null);
  return (
    <div className="notice-row ok xd-saved" data-testid={props.testid} role="status">
      <Icon name="check" />
      <span className="xd-saved-text">
        {zh ? "已保存：" : "Saved: "}<span className="mono" title={saved.path}>{saved.path}</span>
        {saved.additional?.map(path => <span key={path}> · {path}</span>)}
        {saved.snapshotPath ? (zh ? `（含数据快照 ${saved.snapshotPath}）` : ` (with data snapshot ${saved.snapshotPath})`) : ""}
        {saved.bytes != null ? `（${Math.round(saved.bytes / 1024)} KB）` : ""}
      </span>
      {props.reveal && (
        <button type="button" className="link" data-testid={`${props.testid}-reveal`}
          onClick={async () => setShown(await props.reveal!(saved.path))}>{zh ? "在文件夹中显示" : "Show in folder"}</button>
      )}
      {shown === false && <span className="hint">{zh ? "（无法打开文件夹）" : "(could not open the folder)"}</span>}
    </div>
  );
}

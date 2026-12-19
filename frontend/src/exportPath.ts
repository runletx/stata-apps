// Pure helpers of the shared export dialog ("导出研究文件"): file-name checks, folder + name + extension, and the
// short folder label. No DOM, no transport: unit-tested in exportPath.test.ts.

/** Characters Windows forbids in a file name, plus ` and $ (the backend refuses them in paths: Stata macros). */
const BAD_NAME = /[\\/:*?"<>|`$]/;
const RESERVED = /^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/i;

export type NameProblem = "empty" | "chars" | "reserved" | "dot" | "long" | null;

/** Why a file name (without extension) cannot be used, or null when it is fine. */
export function nameProblem(name: string): NameProblem {
  const n = name.trim();
  if (!n) return "empty";
  if (BAD_NAME.test(n) || /[\u0000-\u001f]/.test(n)) return "chars";
  if (RESERVED.test(n)) return "reserved";
  if (/[. ]$/.test(n)) return "dot";
  if (n.length > 120) return "long";
  return null;
}

/** A name with the forbidden characters replaced (used for suggested names). */
export function cleanName(name: string): string {
  return name.replace(/[\\/:*?"<>|`$\u0000-\u001f]/g, "_").trim();
}

/** The separator a folder path uses (Windows backslash unless the path only has forward slashes). */
function sepOf(dir: string): string {
  return dir.includes("\\") || !dir.includes("/") ? "\\" : "/";
}

/** Folder + name + extension (".do", ".svg" ...), without doubling the separator or the extension. */
export function joinPath(dir: string, name: string, ext: string): string {
  const d = dir.trim().replace(/[\\/]+$/, "");
  let n = name.trim();
  if (n.toLowerCase().endsWith(ext.toLowerCase())) n = n.slice(0, -ext.length);
  const root = /^[A-Za-z]:$/.test(d) ? d + "\\" : d + sepOf(dir);
  return root + n + ext;
}

/** "E:\Projects\Documents\Research" -> "Documents / Research" (the last two levels; the full path is the tooltip). */
export function shortDir(dir: string | null | undefined): string {
  if (!dir) return "";
  const parts = dir.replace(/[\\/]+$/, "").split(/[\\/]+/).filter(Boolean);
  if (parts.length <= 2) return parts.join(" / ") || dir;
  return parts.slice(-2).join(" / ");
}

/** Is this an absolute folder path the backend can accept (drive / UNC on Windows, / elsewhere)? */
export function looksAbsolute(dir: string): boolean {
  const d = dir.trim();
  return /^[A-Za-z]:[\\/]/.test(d) || /^\\\\[^\\]+\\[^\\]+/.test(d) || d.startsWith("/");
}

/** The data-snapshot file saved next to a do-file: "<name>_data.dta". */
export const snapshotName = (name: string) => `${name.trim().replace(/\.do$/i, "")}_data.dta`;

/** The backend's "already exists" refusal (do-file, snapshot or figure): shown as a name conflict, not an error. */
export const isConflict = (msg: string) => /already exists/i.test(msg);

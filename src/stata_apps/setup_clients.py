"""``stata-apps setup``: add the ``stata-apps`` MCP server to Claude Desktop, Claude Code, Codex, Antigravity and OpenCode.

Safety rules:
- preview by default (a unified diff per config file); ``--apply`` writes;
- only the ``stata-apps`` entry is touched; the rest of the file is kept byte for byte (text splice, not a
  re-serialisation), and this is checked semantically after every write;
- a timestamped backup is written next to the config file before every change; when the check after the write
  fails, the backup is restored automatically; ``--rollback`` restores the latest backup;
- idempotent: when the entry is already what we would write, nothing is written ("up to date").
"""

from __future__ import annotations

import copy
import datetime as _dt
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import StataLocation, find_stata

NAME = "stata-apps"
CLIENTS = ("claude-desktop", "claude-code", "codex", "antigravity", "opencode")
LABELS = {"claude-desktop": "Claude Desktop", "claude-code": "Claude Code", "codex": "Codex",
          "antigravity": "Antigravity", "opencode": "OpenCode"}
ENV_OVERRIDE = {"claude-desktop": "STATA_APPS_CLAUDE_DESKTOP_CONFIG", "claude-code": "STATA_APPS_CLAUDE_CODE_CONFIG",
                "codex": "STATA_APPS_CODEX_CONFIG", "antigravity": "STATA_APPS_ANTIGRAVITY_CONFIG",
                "opencode": "STATA_APPS_OPENCODE_CONFIG"}
BACKUP_TAG = ".stata-apps-backup-"
PREROLLBACK_TAG = ".stata-apps-prerollback-"
ABSENT_SUFFIX = ".absent"  # backup marker: the config file did not exist before setup created it
_MISSING = object()


class SetupError(Exception):
    pass


# ------------------------------------------------------------------------------------- targets ----
@dataclass
class Target:
    client: str
    path: Path
    fmt: str  # "json" | "toml"
    overridden: bool
    installed: bool
    cli: str | None = None  # Claude Code CLI (claude.exe / claude.cmd), used instead of editing the file

    @property
    def label(self) -> str:
        return LABELS[self.client]

    @property
    def table(self) -> str:
        if self.client == "opencode":
            return "mcp"
        return "mcp_servers" if self.fmt == "toml" else "mcpServers"


def _claude_cli() -> str | None:
    explicit = os.environ.get("STATA_APPS_CLAUDE_CLI")
    if explicit:
        return explicit
    # On Windows never the .ps1 shim: PowerShell's execution policy may forbid it.
    for name in (("claude.exe", "claude.cmd") if sys.platform == "win32" else ("claude",)):
        found = shutil.which(name)
        if found:
            return found
    return None


def _desktop_default() -> Path:
    appdata = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    plain = appdata / "Claude" / "claude_desktop_config.json"
    local = os.environ.get("LOCALAPPDATA")
    if local and not plain.exists():
        # Microsoft Store (MSIX) install: the app's view of %APPDATA% may be virtualised under LocalCache.
        for pkg in sorted(Path(local, "Packages").glob("Claude_*")):
            cand = pkg / "LocalCache" / "Roaming" / "Claude" / "claude_desktop_config.json"
            if cand.exists():
                return cand
    return plain


def resolve_targets(clients: list[str], overrides: dict[str, str | None], use_cli: bool = True) -> list[Target]:
    out = []
    for c in clients:
        given = overrides.get(c) or os.environ.get(ENV_OVERRIDE[c])
        if c in ("antigravity", "opencode"):
            rel = ".gemini/config/mcp_config.json" if c == "antigravity" else ".config/opencode/opencode.json"
            path = Path(given).absolute() if given else Path.home() / rel
            out.append(Target(c, path, "json", bool(given), bool(given) or path.parent.is_dir()))
        elif c == "claude-desktop":
            path = Path(given).absolute() if given else _desktop_default()
            installed = bool(given) or path.parent.is_dir()
            out.append(Target(c, path, "json", bool(given), installed))
        elif c == "claude-code":
            base = Path(os.environ["CLAUDE_CONFIG_DIR"]) if os.environ.get("CLAUDE_CONFIG_DIR") else Path.home()
            path = Path(given).absolute() if given else base / ".claude.json"
            cli = _claude_cli() if use_cli else None
            if given and not os.environ.get("STATA_APPS_CLAUDE_CLI"):
                cli = None  # a redirected file is edited directly; the real CLI would write the real config
            installed = bool(given) or path.exists() or cli is not None
            out.append(Target(c, path, "json", bool(given), installed, cli))
        else:
            base = Path(os.environ["CODEX_HOME"]) if os.environ.get("CODEX_HOME") else Path.home() / ".codex"
            path = Path(given).absolute() if given else base / "config.toml"
            installed = bool(given) or path.parent.is_dir()
            out.append(Target(c, path, "toml", bool(given), installed))
    return out


# ------------------------------------------------------------------------------- desired entry ----
def server_command() -> tuple[str, list[str]]:
    exe_name = "stata-apps.exe" if sys.platform == "win32" else "stata-apps"
    beside = Path(sys.executable).with_name(exe_name)
    if beside.exists():
        return str(beside), ["serve"]
    found = shutil.which("stata-apps")
    if found:
        return str(Path(found).resolve()), ["serve"]
    return sys.executable, ["-m", "stata_apps", "serve"]


def desired_entry(client: str, loc: StataLocation, command: tuple[str, list[str]] | None = None) -> dict:
    cmd, args = command or server_command()
    env = {"PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    if loc.path is not None:
        env["STATA_APPS_STATA_DIR"] = str(loc.path)
        if loc.edition:
            env["STATA_APPS_EDITION"] = loc.edition
    if client == "opencode":
        return {"type": "local", "command": [cmd, *args], "environment": env}
    entry: dict[str, Any] = {"command": cmd, "args": list(args), "env": env}
    if client == "claude-code":
        entry = {"type": "stdio", **entry}
    return entry


# ------------------------------------------------------------------------- JSON (text splice) ----
_WS = " \t\r\n"
_LIT = re.compile(r"-?\d+(\.\d+)?([eE][+-]?\d+)?|true|false|null")


def _skip_ws(s: str, i: int) -> int:
    while i < len(s) and s[i] in _WS:
        i += 1
    return i


def _string_end(s: str, i: int) -> int:
    if s[i] != '"':
        raise SetupError(f"JSON: expected a string at offset {i}")
    i += 1
    while i < len(s):
        if s[i] == "\\":
            i += 2
            continue
        if s[i] == '"':
            return i + 1
        i += 1
    raise SetupError("JSON: unterminated string")


def _value_end(s: str, i: int) -> int:
    c = s[i] if i < len(s) else ""
    if c == "{":
        return _object(s, i)[0]
    if c == "[":
        i = _skip_ws(s, i + 1)
        if s[i] == "]":
            return i + 1
        while True:
            i = _skip_ws(s, _value_end(s, i))
            if s[i] == "]":
                return i + 1
            if s[i] != ",":
                raise SetupError(f"JSON: expected , or ] at offset {i}")
            i = _skip_ws(s, i + 1)
    if c == '"':
        return _string_end(s, i)
    m = _LIT.match(s, i)
    if not m:
        raise SetupError(f"JSON: unexpected character at offset {i}")
    return m.end()


def _object(s: str, i: int) -> tuple[int, list[tuple[str, int, int, int]]]:
    """``s[i] == '{'``. Returns (end, members) with members = (key, key_start, value_start, value_end)."""
    members = []
    i = _skip_ws(s, i + 1)
    if s[i] == "}":
        return i + 1, members
    while True:
        ks = i
        ke = _string_end(s, i)
        key = json.loads(s[ks:ke])
        i = _skip_ws(s, ke)
        if s[i] != ":":
            raise SetupError(f"JSON: expected : at offset {i}")
        vs = _skip_ws(s, i + 1)
        ve = _value_end(s, vs)
        members.append((key, ks, vs, ve))
        i = _skip_ws(s, ve)
        if s[i] == "}":
            return i + 1, members
        if s[i] != ",":
            raise SetupError(f"JSON: expected , or }} at offset {i}")
        i = _skip_ws(s, i + 1)


def _line_indent(s: str, pos: int) -> str:
    start = s.rfind("\n", 0, pos) + 1
    lead = s[start:pos]
    return lead if lead.strip() == "" else re.match(r"[ \t]*", s[start:]).group(0)


def _indent_unit(s: str) -> str:
    m = re.search(r"\n([ \t]+)\S", s)
    return m.group(1) if m else "  "


def _dump(value: Any, unit: str, base: str, nl: str, compact: bool) -> str:
    if compact:
        return json.dumps(value, ensure_ascii=False)
    text = json.dumps(value, ensure_ascii=False, indent=unit)
    return text.replace("\n", nl + base)


def _obj_set(s: str, ostart: int, oend: int, members: list, key: str, value: Any) -> str:
    """Set (value) or delete (_MISSING) ``key`` in the object spanning s[ostart:oend]."""
    nl = "\r\n" if "\r\n" in s else "\n"
    compact = "\n" not in s  # a one-line file stays on one line
    unit = _indent_unit(s)
    idx = next((n for n, m in enumerate(members) if m[0] == key), None)
    if idx is not None:
        _, ks, vs, ve = members[idx]
        if value is _MISSING:
            if idx + 1 < len(members):
                return s[:ks] + s[members[idx + 1][1]:]
            if idx > 0:
                return s[:members[idx - 1][3]] + s[ve:]
            return s[:ostart + 1] + s[oend - 1:] if compact else s[:ostart + 1] + nl + _line_indent(s, ostart) + s[oend - 1:]
        return s[:vs] + _dump(value, unit, _line_indent(s, ks), nl, compact) + s[ve:]
    if value is _MISSING:
        return s
    if members:
        mi = "" if compact else _line_indent(s, members[0][1])
        sep = ", " if compact else "," + nl + mi
        ins = sep + json.dumps(key, ensure_ascii=False) + ": " + _dump(value, unit, mi, nl, compact)
        last_end = members[-1][3]
        return s[:last_end] + ins + s[last_end:]
    oi = _line_indent(s, ostart)
    mi = oi + unit
    if compact:
        body = json.dumps(key, ensure_ascii=False) + ": " + _dump(value, unit, mi, nl, True)
    else:
        body = nl + mi + json.dumps(key, ensure_ascii=False) + ": " + _dump(value, unit, mi, nl, False) + nl + oi
    return s[:ostart + 1] + body + s[oend - 1:]


def json_set_entry(text: str, table: str, name: str, value: Any) -> str:
    """Return ``text`` with ``table[name]`` set to ``value`` (or removed for _MISSING); everything else kept."""
    bom = "\ufeff" if text.startswith("\ufeff") else ""
    s = text[len(bom):]
    if s.strip() == "":
        if value is _MISSING:
            return text
        return bom + json.dumps({table: {name: value}}, ensure_ascii=False, indent=2) + "\n"
    i = _skip_ws(s, 0)
    if s[i] != "{":
        raise SetupError("JSON: the top level is not an object")
    tend, top = _object(s, i)
    if s[tend:].strip():
        raise SetupError("JSON: trailing characters after the top-level object")
    tm = next((m for m in top if m[0] == table), None)
    if tm is None:
        if value is _MISSING:
            return text
        return bom + _obj_set(s, i, tend, top, table, {name: value})
    if s[tm[2]] != "{":
        raise SetupError(f"JSON: '{table}' is not an object")
    oend, members = _object(s, tm[2])
    return bom + _obj_set(s, tm[2], oend, members, name, value)


# ------------------------------------------------------------------------- TOML (text splice) ----
_HEADER = re.compile(r"^[ \t]*\[\[?([^\[\]\r\n]+?)\]\]?[ \t]*(#[^\r\n]*)?\r?$", re.M)


def _toml_key_path(raw: str) -> list[str]:
    parts, cur, q = [], "", None
    i = 0
    while i < len(raw):
        ch = raw[i]
        if q:
            if ch == "\\" and q == '"':
                cur += raw[i:i + 2]
                i += 2
                continue
            cur += ch
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
            cur += ch
        elif ch == ".":
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
        i += 1
    parts.append(cur.strip())
    out = []
    for p in parts:
        if p.startswith('"'):
            out.append(json.loads(p))
        elif p.startswith("'"):
            out.append(p[1:-1])
        else:
            out.append(p)
    return out


def _toml_str(v: str) -> str:
    return json.dumps(v, ensure_ascii=False)  # a JSON string is a valid TOML basic string


def _toml_key(k: str) -> str:
    return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else _toml_str(k)


def _toml_value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return _toml_str(v)
    if isinstance(v, list):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    raise SetupError(f"TOML: cannot write {type(v).__name__}")


def _toml_block(table: str, name: str, value: dict, nl: str) -> str:
    head = f"{table}.{_toml_key(name)}"
    lines = [f"[{head}]"]
    subs = []
    for k, v in value.items():
        if isinstance(v, dict):
            subs.append((k, v))
        else:
            lines.append(f"{_toml_key(k)} = {_toml_value(v)}")
    for k, sub in subs:
        lines += ["", f"[{head}.{_toml_key(k)}]"]
        lines += [f"{_toml_key(kk)} = {_toml_value(vv)}" for kk, vv in sub.items()]
    return nl.join(lines) + nl


def _trim_trailing(s: str, start: int, end: int) -> int:
    """End of a section without its trailing blank / comment lines (they usually belong to the next table)."""
    lines = s[start:end].splitlines(keepends=True)
    keep = 0
    while keep < len(lines) - 1 and (lines[-1 - keep].strip() == "" or lines[-1 - keep].lstrip().startswith("#")):
        keep += 1
    return end - sum(len(x) for x in lines[len(lines) - keep:]) if keep else end


def toml_set_entry(text: str, table: str, name: str, value: Any) -> str:
    bom = "\ufeff" if text.startswith("\ufeff") else ""
    s = text[len(bom):]
    nl = "\r\n" if "\r\n" in s else "\n"
    try:
        before = tomllib.loads(s)
    except tomllib.TOMLDecodeError as exc:
        raise SetupError(f"TOML: the existing file does not parse ({exc}); fix it first") from None
    heads = list(_HEADER.finditer(s))
    sections = []  # (start, end, keypath)
    for n, m in enumerate(heads):
        end = heads[n + 1].start() if n + 1 < len(heads) else len(s)
        sections.append((m.start(), end, _toml_key_path(m.group(1))))
    ours = [sec for sec in sections if sec[2][:2] == [table, name]]
    exists = name in (before.get(table) or {})
    if exists and not ours:
        raise SetupError(f"TOML: [{table}] '{name}' is written in a form setup does not edit (inline table or "
                         "dotted keys); edit it by hand or remove it first")
    out, last, insert_at = [], 0, None
    for start, end, _ in ours:
        if s[:start].endswith(nl + nl):  # the blank line that separated our table goes with it
            start -= len(nl)
        out.append(s[last:start])
        if insert_at is None:
            insert_at = sum(len(x) for x in out)
        last = _trim_trailing(s, start, end)
    out.append(s[last:])
    rest = "".join(out)
    if value is _MISSING:
        return bom + rest
    block = _toml_block(table, name, value, nl)
    if insert_at is None:
        # a new entry goes right after the last existing [table.*] section (ours were none, so offsets hold)
        mine = [sec for sec in sections if sec[2][:1] == [table]]
        if mine:
            at = _trim_trailing(s, mine[-1][0], mine[-1][1])
            head, tail = rest[:at], rest[at:]
            if not head.endswith("\n"):
                head += nl
            return bom + head + nl + block + (nl if tail.strip() and not tail.startswith(("\n", "\r\n")) else "") + tail
        if rest and not rest.endswith("\n"):
            rest += nl
        sep = nl if rest.strip() else ""
        return bom + rest + sep + block
    tail = rest[insert_at:]
    return bom + rest[:insert_at] + (nl if insert_at else "") + block + (nl if tail.strip() and not tail.startswith(("\n", "\r\n")) else "") + tail


# ------------------------------------------------------------------------------ parse / compare ----
def _parse(fmt: str, text: str) -> dict:
    s = text.lstrip("\ufeff")
    if s.strip() == "":
        return {}
    return json.loads(s) if fmt == "json" else tomllib.loads(s)


def _set(t: Target, text: str, value: Any) -> str:
    return (json_set_entry if t.fmt == "json" else toml_set_entry)(text, t.table, NAME, value)


def _entry(t: Target, data: dict) -> Any:
    tbl = data.get(t.table)
    return tbl.get(NAME, _MISSING) if isinstance(tbl, dict) else _MISSING


def _others(t: Target, data: dict, scope_mcp_only: bool) -> Any:
    """Everything except our entry. For Claude Code only the MCP table is compared after a write: Claude Code
    rewrites the rest of ~/.claude.json on its own (counters, project history) while it runs."""
    d = copy.deepcopy(data)
    tbl = d.get(t.table)
    if isinstance(tbl, dict):
        tbl.pop(NAME, None)
        if not tbl:
            d.pop(t.table)
    if scope_mcp_only:
        return d.get(t.table, {})
    return d


def _read(path: Path) -> str | None:
    if not path.exists():
        return None
    return path.read_bytes().decode("utf-8")


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".stata-apps-tmp")
    tmp.write_bytes(text.encode("utf-8"))
    os.replace(tmp, path)


def _stamp() -> str:
    return _dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")


def _backup(path: Path, text: str | None, tag: str = BACKUP_TAG) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    b = path.with_name(path.name + tag + _stamp() + (ABSENT_SUFFIX if text is None else ""))
    if text is None:
        b.write_bytes(b"")
    else:
        shutil.copy2(path, b)
    return b


def backups(path: Path) -> list[Path]:
    return sorted(path.parent.glob(path.name + BACKUP_TAG + "*"))


# -------------------------------------------------------------------------------------- plan ----
@dataclass
class Plan:
    target: Target
    desired: dict
    old_text: str | None
    new_text: str | None = None
    action: str = "unchanged"  # create-file | add | update | unchanged | skip | error
    message: str = ""
    other_servers: list[str] = field(default_factory=list)

    def diff(self) -> str:
        if self.new_text is None or self.action in ("unchanged", "skip", "error"):
            return ""
        a = (self.old_text or "").lstrip("\ufeff").splitlines(keepends=True)
        b = self.new_text.lstrip("\ufeff").splitlines(keepends=True)
        p = str(self.target.path)
        lines = difflib.unified_diff(a, b, fromfile=p + " (now)", tofile=p + " (after setup)", n=2)
        return "".join(x if x.endswith("\n") else x + "\n" for x in lines)

    def cli_args(self) -> list[list[str]]:
        t = self.target
        if not t.cli:
            return []
        cmds = []
        if self.action == "update":
            cmds.append([t.cli, "mcp", "remove", NAME, "-s", "user"])
        add = [t.cli, "mcp", "add", NAME, "-s", "user"]
        for k, v in self.desired["env"].items():
            add += ["-e", f"{k}={v}"]
        cmds.append(add + ["--", self.desired["command"], *self.desired["args"]])
        return cmds


def make_plan(t: Target, desired: dict) -> Plan:
    if not t.installed:
        return Plan(t, desired, None, action="skip",
                    message=f"未检测到 {t.label}，跳过 / {t.label} not found, skipped (--client {t.client} forces it)")
    try:
        old = _read(t.path)
        data = _parse(t.fmt, old or "")
    except (UnicodeDecodeError, ValueError, tomllib.TOMLDecodeError) as exc:
        return Plan(t, desired, None, action="error",
                    message=f"配置文件无法解析，未改动 / config does not parse, left alone: {exc}")
    pl = Plan(t, desired, old)
    tbl = data.get(t.table) if isinstance(data.get(t.table), dict) else {}
    pl.other_servers = [k for k in tbl if k != NAME]
    cur = _entry(t, data)
    if cur == desired:
        pl.action, pl.message = "unchanged", "无需修改（已是最新）/ already up to date, nothing to change"
        return pl
    try:
        pl.new_text = _set(t, old or "", desired)
    except SetupError as exc:
        pl.action, pl.message = "error", str(exc)
        return pl
    pl.action = "create-file" if old is None else ("add" if cur is _MISSING else "update")
    pl.message = {"create-file": "将新建配置文件 / will create the config file",
                  "add": f"将新增 {NAME} / will add {NAME}",
                  "update": f"将更新 {NAME} / will update {NAME}"}[pl.action]
    return pl


# ------------------------------------------------------------------------------------- apply ----
@dataclass
class Result:
    ok: bool
    message: str
    backup: Path | None = None


def _verify(t: Target, before_text: str | None, desired: Any) -> str | None:
    """None when the file now holds ``desired`` (or no entry, for _MISSING) and everything else is unchanged."""
    try:
        after = _parse(t.fmt, _read(t.path) or "")
        before = _parse(t.fmt, before_text or "")
    except Exception as exc:  # noqa: BLE001
        return f"re-parse failed: {exc}"
    if _entry(t, after) != desired:
        return f"the {NAME} entry is not what was written"
    scope = t.client == "claude-code"
    if _others(t, after, scope) != _others(t, before, scope):
        return "other entries differ from the backup"
    return None


def _run_cli(cmds: list[list[str]]) -> str | None:
    for c in cmds:
        try:
            r = subprocess.run(c, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return f"{' '.join(c[:4])}: {exc}"
        if r.returncode != 0:
            return f"{' '.join(c[:4])} exited {r.returncode}: {(r.stderr or r.stdout).strip()[:500]}"
    return None


def _restore_targeted(t: Target, entry: Any) -> None:
    _write_atomic(t.path, _set(t, _read(t.path) or "", entry))


def apply_plan(pl: Plan, *, _corrupt_for_test: bool = False) -> Result:
    t = pl.target
    if pl.action in ("unchanged", "skip", "error"):
        return Result(pl.action != "error", pl.message)
    # Re-read: the file may have changed since the preview.
    now = _read(t.path)
    if now != pl.old_text:
        pl = make_plan(t, pl.desired)
        if pl.action in ("unchanged", "skip", "error"):
            return Result(pl.action != "error", pl.message)
    bak = _backup(t.path, pl.old_text)
    old_entry = _entry(t, _parse(t.fmt, pl.old_text or ""))
    via_cli = bool(t.cli)
    if via_cli:
        err = _run_cli(pl.cli_args())
        if err:
            _restore_targeted(t, old_entry)
            return Result(False, f"claude CLI 失败，已恢复 / claude CLI failed, entry restored: {err}", bak)
    else:
        text = pl.new_text
        if _corrupt_for_test:  # tests only: simulate a write that damaged another entry
            text = text.replace('"', "'", 1) if t.fmt == "json" else text + "\n[broken\n"
        _write_atomic(t.path, text)
    problem = _verify(t, pl.old_text, pl.desired)
    if problem:
        if via_cli:
            _restore_targeted(t, old_entry)
        elif pl.old_text is None:
            t.path.unlink(missing_ok=True)
        else:
            shutil.copy2(bak, t.path)
        return Result(False, f"写入后校验失败，已自动回滚到备份 / check after writing failed ({problem}); "
                             f"rolled back to the backup", bak)
    if via_cli:
        return Result(True, "已通过 claude CLI 写入并校验 / written with the claude CLI and checked", bak)
    return Result(True, "已写入并校验 / written and checked", bak)


def rollback(t: Target) -> Result:
    bs = backups(t.path)
    if not bs:
        return Result(True, "没有 setup 备份，无需回滚 / no setup backup, nothing to roll back")
    b = bs[-1]
    absent = b.name.endswith(ABSENT_SUFFIX)
    btext = None if absent else b.read_bytes().decode("utf-8")
    cur = _read(t.path)
    if cur == btext:
        return Result(True, f"已与备份一致，无需回滚 / already equal to the backup {b}", b)
    bdata = _parse(t.fmt, btext or "")
    target_entry = _entry(t, bdata)
    pre = _backup(t.path, cur, PREROLLBACK_TAG)
    try:
        cdata = _parse(t.fmt, cur or "")
        same_rest = _others(t, cdata, False) == _others(t, bdata, False)
    except Exception:  # noqa: BLE001  (current file is broken: restore the backup as a whole)
        same_rest = True
    if same_rest:
        if absent:
            t.path.unlink(missing_ok=True)
        else:
            shutil.copy2(b, t.path)
        how = "整文件恢复 / whole file restored"
    else:
        # Something else changed since the backup (e.g. Claude Code's own bookkeeping): put back only our entry.
        _restore_targeted(t, target_entry)
        how = f"只恢复 {NAME} 条目，其他后来的改动保留 / only the {NAME} entry restored, later edits kept"
        if absent and _parse(t.fmt, _read(t.path) or "") == {}:
            t.path.unlink()
    problem = None
    if t.path.exists() or not absent:
        after = _parse(t.fmt, _read(t.path) or "")
        if _entry(t, after) != target_entry:
            problem = "entry after rollback differs from the backup"
    if problem:
        shutil.copy2(pre, t.path) if cur is not None else t.path.unlink(missing_ok=True)
        return Result(False, f"回滚校验失败，已撤销回滚 / rollback check failed ({problem}); undone", b)
    return Result(True, f"已回滚到 {b.name}（{how}）；回滚前的文件另存为 {pre.name} / rolled back", b)


# --------------------------------------------------------------------------------------- CLI ----
def run(args) -> int:  # noqa: C901
    clients = args.client or list(CLIENTS)
    overrides = {"claude-desktop": args.claude_desktop_config, "claude-code": args.claude_code_config,
                 "codex": args.codex_config, "opencode": args.opencode_config, "antigravity": args.antigravity_config}
    targets = resolve_targets(clients, overrides, use_cli=not args.no_cli)
    if args.client:
        for t in targets:
            t.installed = True  # explicitly named: handle even if the app looks absent
    if args.rollback:
        bad = 0
        for t in targets:
            print(f"== {t.label} ==\n配置文件 / config: {t.path}")
            r = rollback(t)
            bad += not r.ok
            print(("  " if r.ok else "  [错误 ERROR] ") + r.message)
        return 1 if bad else 0
    if args.stata_dir:
        os.environ["STATA_APPS_STATA_DIR"] = args.stata_dir
    loc = find_stata()
    if loc.path:
        print(f"Stata: {loc.path} (edition {loc.edition}, found via {loc.source})")
    else:
        print("[警告 WARN] 没找到 Stata，配置里不写 Stata 路径 / Stata not found, no Stata path in the config: "
              + "; ".join(loc.problems) + "\n  修复 / fix: stata-apps setup --stata-dir \"C:\\Program Files\\Stata18\"")
    cmd = server_command()
    print(f"服务器命令 / server command: {cmd[0]} {' '.join(cmd[1])}")
    bad = 0
    for t in targets:
        print(f"\n== {t.label} ==\n配置文件 / config: {t.path}")
        pl = make_plan(t, desired_entry(t.client, loc, cmd))
        if pl.other_servers:
            print(f"  其他条目（不会改动）/ other entries (left alone): {', '.join(pl.other_servers)}")
        print("  " + pl.message)
        if pl.action == "error":
            bad += 1
            continue
        d = pl.diff()
        if d:
            print("".join("  " + ln for ln in d.splitlines(keepends=True)), end="")
            if t.cli:
                print("  将通过 claude CLI 写入 / will be written with the claude CLI:")
                for c in pl.cli_args():
                    print("    " + subprocess.list2cmdline(c))
        if not args.apply or pl.action in ("unchanged", "skip"):
            continue
        r = apply_plan(pl, _corrupt_for_test=os.environ.get("STATA_APPS_SETUP_TEST_CORRUPT") == "1")
        bad += not r.ok
        print(("  " if r.ok else "  [错误 ERROR] ") + r.message)
        if r.backup:
            print(f"  备份 / backup: {r.backup}")
    if not args.apply:
        print("\n这是预览，没有写入任何文件。确认后加 --apply 写入 / preview only, nothing written; "
              "re-run with --apply to write.")
    else:
        print("\n撤销 / undo: stata-apps setup --rollback   （改完需重启客户端 / restart the clients afterwards）")
    return 1 if bad else 0


def add_parser(sub) -> None:
    p = sub.add_parser("setup", help="add stata-apps to Claude Desktop / Claude Code / Codex / Antigravity / OpenCode (preview by default)")
    p.add_argument("--apply", action="store_true", help="write the changes (default: preview only)")
    p.add_argument("--rollback", action="store_true", help="restore the latest backup made by setup")
    p.add_argument("--client", action="append", choices=CLIENTS, help="only this client (repeatable)")
    p.add_argument("--stata-dir", help="Stata folder to write into the config (default: auto-detect)")
    p.add_argument("--no-cli", action="store_true", help="edit Claude Code's file directly, without its CLI")
    p.add_argument("--claude-desktop-config", metavar="PATH", help="config file to use instead of the default "
                   "(also STATA_APPS_CLAUDE_DESKTOP_CONFIG)")
    p.add_argument("--claude-code-config", metavar="PATH", help="(also STATA_APPS_CLAUDE_CODE_CONFIG)")
    p.add_argument("--opencode-config", metavar="PATH")
    p.add_argument("--antigravity-config", metavar="PATH")
    p.add_argument("--codex-config", metavar="PATH", help="(also STATA_APPS_CODEX_CONFIG)")

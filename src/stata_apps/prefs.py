"""User preferences of the panel: interface language and paper-figure language.

Stored in a small JSON file, because the MCP Apps sandbox iframe may get a fresh origin (and an empty
localStorage) every time it is opened. File: ``STATA_APPS_PREFS_FILE`` if set (tests), else
``%APPDATA%\\stata-apps\\prefs.json`` on Windows / ``~/.config/stata-apps/prefs.json`` elsewhere.

Only the keys below with their allowed values are kept; anything else in the file is ignored. Besides the
enumerated keys, ``last_export_dir`` (the folder of the last successful export, written only after a save) is
kept when it passes :func:`valid_dir`. Nothing here touches Stata.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path

log = logging.getLogger("stata_apps.prefs")

ALLOWED: dict[str, tuple[str, ...]] = {
    "ui_lang": ("auto", "en", "zh"),   # interface language: auto = host / browser language
    "figure_lang": ("en", "zh"),       # text inside the exported paper figure (independent of ui_lang)
}
DEFAULTS: dict[str, str] = {"ui_lang": "auto", "figure_lang": "en"}


def prefs_path() -> Path:
    env = os.environ.get("STATA_APPS_PREFS_FILE")
    if env:
        return Path(env)
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "stata-apps" / "prefs.json"


MAX_DIR_LEN = 260
BAD_DIR_CHARS = ('"', "'", "`", "$", "\n", "\r")


def valid_dir(value: object) -> str | None:
    """``value`` as a usable export folder (absolute, exists, <= 260 chars, no quotes / backquote / $), else None."""
    if not isinstance(value, str) or not value or len(value) > MAX_DIR_LEN:
        return None
    if any(c in value for c in BAD_DIR_CHARS):
        return None
    p = Path(value)
    try:
        return str(p) if p.is_absolute() and p.is_dir() else None
    except OSError:
        return None


def _read_raw() -> dict:
    try:
        raw = json.loads(prefs_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("prefs file unreadable (%s); using defaults", exc)
        return {}
    return raw if isinstance(raw, dict) else {}


def _write(cur: dict) -> None:
    p = prefs_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def last_export_dir() -> str | None:
    """The remembered export folder, or None (never saved, invalid, or the folder no longer exists)."""
    return valid_dir(_read_raw().get("last_export_dir"))


def remember_export_dir(folder: str | Path) -> None:
    """Remember ``folder`` after a successful export. Invalid folders are ignored; errors are only logged."""
    d = valid_dir(str(folder))
    if d is None:
        return
    try:
        raw = _read_raw()
        if raw.get("last_export_dir") == d:
            return
        cur = {**load(), "last_export_dir": d}
        _write(cur)
    except OSError as exc:
        log.warning("could not remember the export folder: %s", exc)


def load() -> dict[str, str]:
    out = dict(DEFAULTS)
    raw = _read_raw()
    for k, allowed in ALLOWED.items():
        if raw.get(k) in allowed:
            out[k] = raw[k]
    return out


def update(patch: dict[str, str | None]) -> dict[str, str]:
    """Validate and merge ``patch`` (None values are ignored), write atomically, return the new prefs."""
    bad = [f"{k}={v!r}" for k, v in patch.items() if v is not None and (k not in ALLOWED or v not in ALLOWED[k])]
    if bad:
        raise ValueError("invalid preference: " + ", ".join(bad))
    cur = load()
    changes = {k: v for k, v in patch.items() if v is not None}
    if not changes or all(cur.get(k) == v for k, v in changes.items()):
        return cur
    cur.update(changes)
    d = last_export_dir()
    _write({**cur, **({"last_export_dir": d} if d else {})})
    return cur

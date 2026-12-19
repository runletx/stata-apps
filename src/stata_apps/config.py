"""Locating the local Stata installation and runtime settings."""

from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path

_CANDIDATE_VERSIONS = ("StataNow", "Stata19", "Stata18", "Stata17")
_EDITION_EXES = (("mp", "StataMP-64.exe"), ("se", "StataSE-64.exe"), ("be", "StataBE-64.exe"), ("be", "Stata-64.exe"))


@dataclass
class StataLocation:
    path: Path | None
    edition: str | None
    source: str
    problems: list[str]


def _edition_for(path: Path) -> str | None:
    for ed, exe in _EDITION_EXES:
        if (path / exe).exists():
            return ed
    return None


def _as_dir(p: str) -> Path:
    """STATA_PATH may name the Stata folder or the executable inside it."""
    path = Path(p.strip().strip('"'))
    return path.parent if path.suffix.lower() == ".exe" else path


def _registry_dirs() -> list[Path]:
    """Stata registers its file types (``Stata18Do`` ...) with the executable's path; read-only lookup."""
    if sys.platform != "win32":
        return []
    import winreg

    found: list[Path] = []
    for v in ("Now", "19", "18", "17"):
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"Stata{v}Do\shell\open\command") as k:
                cmd = str(winreg.QueryValue(k, None))
        except OSError:
            continue
        exe = cmd.split('"')[1] if cmd.startswith('"') else cmd.split(" ")[0]
        if exe:
            found.append(Path(exe).parent)
    return found


def find_stata() -> StataLocation:
    """Order: STATA_APPS_STATA_DIR, STATA_PATH, Windows registry, common install folders."""
    problems: list[str] = []
    env_ed = os.environ.get("STATA_APPS_EDITION")
    explicit: list[tuple[Path, str]] = []
    for var in ("STATA_APPS_STATA_DIR", "STATA_PATH"):
        if os.environ.get(var):
            explicit.append((_as_dir(os.environ[var]), var))
    candidates = list(explicit)
    if not explicit:
        candidates += [(p, "registry") for p in _registry_dirs()]
        for drive in ("C:", "D:", "E:"):
            for base in ("Program Files", "Program Files (x86)", ""):
                for v in _CANDIDATE_VERSIONS:
                    candidates.append((Path(drive + "\\") / base / v, "common folders"))
    for path, source in candidates:
        if (path / "utilities" / "pystata").is_dir():
            edition = env_ed or _edition_for(path)
            if edition is None:
                problems.append(f"could not tell the Stata edition in {path}; set STATA_APPS_EDITION")
            return StataLocation(path, edition, source, problems)
        if source in ("STATA_APPS_STATA_DIR", "STATA_PATH"):
            problems.append(f"{path} has no utilities/pystata ({source} is wrong?)")
    if not explicit:
        problems.append("no Stata 17+ installation found; set STATA_APPS_STATA_DIR")
    return StataLocation(None, None, "not found", problems)


def int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


DEFAULT_TIMEOUT_S = int_env("STATA_APPS_TIMEOUT", 600)
MAX_OUTPUT_CHARS = int_env("STATA_APPS_MAX_OUTPUT", 20000)


def setup_logging(tag: str) -> None:
    """Logs go to stderr (and optionally a file). Never to stdout."""
    fmt = f"%(asctime)s [{tag} %(process)d] %(levelname)s %(name)s: %(message)s"
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    log_file = os.environ.get("STATA_APPS_LOG_FILE")
    if log_file:
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(level=os.environ.get("STATA_APPS_LOG_LEVEL", "INFO"), format=fmt, handlers=handlers, force=True)

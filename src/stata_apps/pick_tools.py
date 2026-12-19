"""Panel-only helpers for the "导出研究文件" dialog (main process; never runs Stata).

* ``sa_pick_folder``: the native "choose a folder" dialog of this computer, run in its own short-lived process
  (:mod:`stata_apps.pickdir`, Tk on its own main thread), topmost, at most one at a time, 120 s timeout. When
  there is no desktop to show it on (Windows session 0 / a service, no DISPLAY on Linux, macOS for now, Tk
  missing) it answers ``available: false`` at once and the panel falls back to typing the folder.
* ``sa_reveal``: open the folder of a file this server just wrote (Explorer, file selected). Only paths written
  by an export in this process are accepted.

``STATA_APPS_PICKER`` (tests only): ``off`` = report unavailable; ``fake:<folder>`` = answer that folder without
showing a dialog; ``cancel`` = behave as if the user cancelled.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Annotated

from mcp_types import CallToolResult
from pydantic import Field

from . import prefs
from .server import ES_UI_URI, _result, apps

log = logging.getLogger("stata_apps.pick")

PICK_TIMEOUT_S = 120.0
_pick_lock = asyncio.Lock()
_written: set[str] = set()


def note_saved(path: str | Path) -> None:
    """Called by the exports after a file was written: remember its folder and allow ``sa_reveal`` on it."""
    p = Path(path)
    _written.add(os.path.normcase(str(p)))
    prefs.remember_export_dir(p.parent)


def default_dir(fallback: Path | None) -> str | None:
    """The folder the dialog opens with: the last export folder, else ``fallback`` (project folder guess)."""
    return prefs.last_export_dir() or (str(fallback) if fallback else None)


def _windows_session_id() -> int | None:
    try:
        import ctypes
        from ctypes import wintypes

        sid = wintypes.DWORD()
        if ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid)):
            return int(sid.value)
    except Exception:  # noqa: BLE001
        pass
    return None


def desktop_available() -> tuple[bool, str]:
    """Can a native dialog be shown to the user of this process? (reason when not)"""
    mode = os.environ.get("STATA_APPS_PICKER", "")
    if mode == "off":
        return False, "disabled (STATA_APPS_PICKER=off)"
    if mode.startswith("fake:") or mode == "cancel":
        return True, ""
    if sys.platform == "win32":
        if _windows_session_id() == 0:
            return False, "no interactive desktop (Windows session 0)"
    elif sys.platform == "darwin":
        return False, "not supported on macOS yet"
    elif not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False, "no display (DISPLAY / WAYLAND_DISPLAY not set)"
    if importlib.util.find_spec("tkinter") is None:
        return False, "tkinter is not installed"
    return True, ""


def _run_dialog(initial: str, title: str) -> dict:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run([sys.executable, "-I", str(Path(__file__).with_name("pickdir.py")), initial, title],
                          capture_output=True, text=True, timeout=PICK_TIMEOUT_S, creationflags=flags,
                          stdin=subprocess.DEVNULL)
    lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip().startswith("{")]
    if not lines:
        return {"error": (proc.stderr or "").strip()[-300:] or f"exit code {proc.returncode}"}
    return json.loads(lines[-1])


async def pick_folder(initial: str | None, title: str) -> dict:
    ok, why = desktop_available()
    if not ok:
        return {"status": "ok", "available": False, "reason": why}
    if _pick_lock.locked():
        return {"status": "ok", "available": True, "busy": True, "path": None, "cancelled": True}
    start = prefs.valid_dir(initial) or prefs.last_export_dir() or str(Path.home())
    mode = os.environ.get("STATA_APPS_PICKER", "")
    async with _pick_lock:
        if mode.startswith("fake:"):
            got = {"path": prefs.valid_dir(mode[5:]) or ""}
        elif mode == "cancel":
            got = {"path": ""}
        else:
            try:
                got = await asyncio.to_thread(_run_dialog, start, title)
            except subprocess.TimeoutExpired:
                log.info("folder dialog timed out after %.0f s", PICK_TIMEOUT_S)
                return {"status": "ok", "available": False, "reason": "timeout", "timed_out": True}
            except OSError as exc:
                return {"status": "ok", "available": False, "reason": str(exc)}
    if "error" in got:
        log.warning("folder dialog failed: %s", got["error"])
        return {"status": "ok", "available": False, "reason": got["error"]}
    path = got.get("path") or ""
    if not path:
        return {"status": "ok", "available": True, "cancelled": True, "path": None}
    if prefs.valid_dir(path) is None:
        return {"status": "ok", "available": True, "cancelled": False, "path": None,
                "rejected": "folder not usable (must exist and contain no quotes, backquotes or $)"}
    return {"status": "ok", "available": True, "cancelled": False, "path": path}


@apps.tool(
    resource_uri=ES_UI_URI, visibility=["app"], name="sa_pick_folder",
    description="(App-only) Show this computer's native 'choose a folder' dialog for the export dialog. Returns "
                "available=false when no desktop dialog can be shown (the panel then lets the user type a folder).",
)
async def sa_pick_folder(
    initial: Annotated[str | None, Field(description="Folder to start in (default: the last export folder).")] = None,
    title: str = "选择保存位置 / Choose a folder",
) -> CallToolResult:
    r = await pick_folder(initial, title[:80])
    head = ("folder dialog not available: " + r.get("reason", "")) if not r["available"] else (
        f"folder: {r['path']}" if r.get("path") else "no folder chosen")
    return _result(head, r)


def reveal(path: str) -> dict:
    key = os.path.normcase(str(Path(path)))
    if key not in _written or not Path(path).exists():
        return {"status": "error", "message": "only files saved by this export can be shown"}
    if sys.platform != "win32":
        return {"status": "error", "message": "not supported on this system"}
    subprocess.Popen(["explorer.exe", f"/select,{Path(path)}"])  # noqa: S603,S607
    return {"status": "ok", "path": str(Path(path))}


@apps.tool(
    resource_uri=ES_UI_URI, visibility=["app"], name="sa_reveal",
    description="(App-only) Show a file that the export dialog just saved in its folder (Windows Explorer).",
)
async def sa_reveal(path: str) -> CallToolResult:
    r = reveal(path)
    return _result(r.get("message") or f"shown: {r['path']}", r, is_error=r["status"] != "ok")

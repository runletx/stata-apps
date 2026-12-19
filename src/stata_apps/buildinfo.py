"""Version and source commit of the running code (printed by ``stata-apps doctor`` and the server start log).

A checkout (editable install, as in Claude Desktop during development) reports the git commit of ``src`` and whether
the working tree has changes, so "is Claude Desktop running the code I just committed?" can be answered from the
log. A wheel has no git checkout and reports ``release``. Never raises.
"""
from __future__ import annotations

import subprocess
from functools import lru_cache
from pathlib import Path

from . import __version__

TOOLSET = "chart-kit-b2"  # bump when the tool list / tool descriptions change in a way a client must re-read


@lru_cache(maxsize=1)
def commit() -> str:
    root = Path(__file__).resolve().parents[2]
    if not (root / ".git").exists():
        return "release"
    try:
        kw = {"cwd": root, "capture_output": True, "text": True, "timeout": 5,
              "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
        head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], **kw).stdout.strip()  # noqa: S607
        if not head:
            return "unknown"
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no", "--", "src"],  # noqa: S607
                               **kw).stdout.strip()
        return head + ("+dirty" if dirty else "")
    except Exception:  # noqa: BLE001
        return "unknown"


def describe() -> str:
    """e.g. ``0.1.0 (commit 0ba3a91, tools chart-kit-b1)``."""
    return f"{__version__} (commit {commit()}, tools {TOOLSET})"

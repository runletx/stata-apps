"""Native "choose a folder" dialog, run as its own process: ``python -I pickdir.py [initial] [title]``.

Started by :mod:`stata_apps.pick_tools` (``sa_pick_folder``) so that Tk gets its own main thread and never
touches the MCP server's event loop or the Stata worker. Prints one JSON line: ``{"path": "..."}`` (empty when
the user cancelled) or ``{"error": "..."}``. Standard library only; imports nothing from stata_apps.
"""

from __future__ import annotations

import json
import os
import sys


def _bring_to_front(root) -> None:
    # A process started in the background may not take the foreground on Windows; a topmost owner window
    # keeps the dialog above Claude Desktop / the browser anyway.
    try:
        root.attributes("-topmost", True)
        root.lift()
        root.focus_force()
    except Exception:  # noqa: BLE001
        pass
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.user32.AllowSetForegroundWindow(-1)  # ASFW_ANY
        except Exception:  # noqa: BLE001
            pass


def main(argv: list[str]) -> int:
    initial = argv[1] if len(argv) > 1 and argv[1] and os.path.isdir(argv[1]) else os.path.expanduser("~")
    title = argv[2] if len(argv) > 2 and argv[2] else "选择保存位置 / Choose a folder"
    try:
        import tkinter
        from tkinter import filedialog

        root = tkinter.Tk()
        root.withdraw()
        _bring_to_front(root)
        path = filedialog.askdirectory(parent=root, initialdir=initial, title=title, mustexist=True)
        root.destroy()
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}))
        return 1
    print(json.dumps({"path": os.path.normpath(path) if path else ""}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

"""Does this MCP client show embedded panels (MCP Apps)?

Decided from what the client declared at `initialize`, never from its name:

* ``"yes"``      the client declared the MCP Apps extension (``io.modelcontextprotocol/ui``) with the
                  ``text/html;profile=mcp-app`` MIME type (Claude Desktop, Codex desktop, Antigravity desktop);
* ``"no"``       the client declared its capabilities and the extension is not among them (OpenCode, CLI clients);
* ``"unknown"``  no capabilities at all (no request context, an anonymous stateless request), or the extension
                  without the MIME type.

Panel tools (stata_table, stata_chart, stata_graph_view, stata_event_study) take ``mode``:
``auto`` follows the table below, ``panel`` / ``browser`` are the user's explicit choice and always win.

=========  ======================================================================================
yes        embedded panel (unchanged behaviour)
no         a local browser link by default (single use, time limited, 127.0.0.1 only) with an instruction
           to the assistant to open it at once (its own browser first, else stata_open_panel = the
           user's default browser); the server opens it itself if still unopened after a delay
           (STATA_APPS_AUTO_OPEN, see below); the tool keeps its panel resource, so a host that embeds
           without declaring it still shows the panel
unknown    embedded panel plus one line: "if you cannot see the panel, call again with mode='browser'"
=========  ======================================================================================
"""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Any, Literal

from mcp.server.apps import APP_MIME_TYPE, EXTENSION_ID

log = logging.getLogger("stata_apps.client_ui")

Support = Literal["yes", "no", "unknown"]
Route = Literal["panel", "browser", "panel+hint"]


def _capabilities(ctx: Any) -> Any:
    caps = getattr(ctx, "client_capabilities", None)
    if caps is None and hasattr(ctx, "session"):
        caps = getattr(ctx.session, "client_capabilities", None)
    return caps


def client_name(ctx: Any) -> str:
    try:
        params = ctx.session.client_params
        info = getattr(params, "client_info", None) or getattr(params, "clientInfo", None)
        return f"{info.name} {getattr(info, 'version', '')}".strip() if info else "?"
    except Exception:  # noqa: BLE001 - no request context
        return "?"


def panel_support(ctx: Any) -> Support:
    """What the client declared about embedded panels (see the module docstring)."""
    try:
        caps = _capabilities(ctx)
    except Exception:  # noqa: BLE001 - no request context (direct call)
        return "unknown"
    if caps is None:
        return "unknown"
    extensions = getattr(caps, "extensions", None)
    if extensions is None and isinstance(caps, dict):
        extensions = caps.get("extensions")
    settings = (extensions or {}).get(EXTENSION_ID) if isinstance(extensions or {}, dict) else None
    if settings is None:
        return "no"
    mime = settings.get("mimeTypes") if isinstance(settings, dict) else None
    if isinstance(mime, (list, tuple)) and APP_MIME_TYPE in mime:
        return "yes"
    return "unknown"


def route(ctx: Any, mode: str, tool: str) -> tuple[Route, Support]:
    """Where `tool` shows its panel for this client and `mode` (explicit panel / browser always win)."""
    support = panel_support(ctx)
    if mode == "browser":
        r: Route = "browser"
    elif mode == "panel":
        r = "panel"
    else:
        r = {"yes": "panel", "no": "browser", "unknown": "panel+hint"}[support]
    line = f"{tool}: client {client_name(ctx)} declared MCP Apps={support}, mode={mode} -> {r}"
    log.info("%s", line)
    _append_routing_log(line)
    return r, support


ROUTING_LOG_MAX = 256 * 1024


def routing_log_path() -> Path:
    r"""One line per panel-tool call (which client, what it declared, where the panel went), kept in a fixed file
    because clients such as OpenCode do not keep the server's stderr: ``STATA_APPS_CLIENT_LOG`` if set, else
    ``clients.log`` next to the preferences (``%APPDATA%\stata-apps\clients.log`` on Windows)."""
    env = os.environ.get("STATA_APPS_CLIENT_LOG")
    if env:
        return Path(env)
    from .prefs import prefs_path

    return prefs_path().parent / "clients.log"


def _append_routing_log(line: str) -> None:
    try:
        p = routing_log_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists() and p.stat().st_size > ROUTING_LOG_MAX:
            p.replace(p.with_name(p.name + ".1"))      # keep one older file, never grow without bound
        with p.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [pid {os.getpid()}] {line}\n")
    except Exception as exc:  # noqa: BLE001 - logging must never break a tool call
        log.warning("routing log not written: %s", exc)


def lead(structured: dict, key: str, text: str) -> dict:
    """`structured` with `key: text` as its FIRST field. Some clients (OpenCode runs tools from code) give the model
    only the structuredContent JSON, not the text content, so the link and how to open it must lead the JSON
    instead of sitting at the end of a long spec."""
    return {key: text, **{k: v for k, v in structured.items() if k != key}}


# ------------------------------------------------------------------ opening the panel ----
# A client without embedded panels should open the panel by itself: the agent's own browser first (e.g. OpenCode's
# built-in browser tab), else the user's default browser, without the user clicking or asking for mode='browser'.
#   STATA_APPS_AUTO_OPEN = fallback (default) -- if nobody has opened the link after STATA_APPS_AUTO_OPEN_DELAY_S
#                                                (default 20 s), the server opens it in the default browser;
#                          now                -- the server opens it at once (the agent should then not open it);
#                          off                -- never; the agent opens it or calls stata_open_panel.
# "Opened" = the single-use token was redeemed, so the fallback never opens a second copy of a link the agent's
# browser already used. STATA_APPS_OPENER=record:<file> writes the URL to a file instead (tests).
AUTO_OPEN_MODES = ("fallback", "now", "off")


def auto_open_mode() -> str:
    m = (os.environ.get("STATA_APPS_AUTO_OPEN") or "fallback").strip().lower()
    return {"default": "now", "on": "now", "0": "off", "false": "off", "no": "off"}.get(m, m if m in AUTO_OPEN_MODES
                                                                                         else "fallback")


def auto_open_delay() -> float:
    try:
        return max(0.0, float(os.environ.get("STATA_APPS_AUTO_OPEN_DELAY_S", "20")))
    except ValueError:
        return 20.0


def open_in_default_browser(url: str, why: str) -> bool:
    """Open a link this server issued in the user's default browser (never logs the token)."""
    opener = os.environ.get("STATA_APPS_OPENER", "")
    try:
        if opener.startswith("record:"):
            with open(opener[7:], "a", encoding="utf-8") as f:
                f.write(url + "\n")
        else:
            import webbrowser

            if not webbrowser.open(url, new=2):
                raise RuntimeError("no default browser")
    except Exception as exc:  # noqa: BLE001
        _append_routing_log(f"default browser could not be opened ({why}): {exc}")
        return False
    _append_routing_log(f"opened {url.split('?')[0]} in the default browser ({why})")
    return True


_last: dict[str, Any] = {}      # the last link handed out: {"url", "tool", "what", "at"}


def remember_link(browser: Any, link: dict, tool: str, what: str) -> str:
    """Record the link and start the auto-open policy. Returns what the server will do, for the instruction."""
    _last.clear()
    _last.update(url=link["url"], tool=tool, what=what, at=time.strftime("%H:%M:%S"), browser=browser)
    mode = auto_open_mode()
    if mode == "now":
        open_in_default_browser(link["url"], f"{tool}, STATA_APPS_AUTO_OPEN=now")
        return "now"
    if mode == "fallback":
        import threading

        delay = auto_open_delay()

        def later():
            state, _ = browser.link_state(link["url"])
            if state == "unused":
                open_in_default_browser(link["url"], f"{tool}, not opened by the assistant within {delay:g} s")
            else:
                _append_routing_log(f"{tool}: link {state} before the fallback ({delay:g} s), not opened again")

        t = threading.Timer(delay, later)
        t.daemon = True
        t.start()
        return "fallback"
    return "off"


def previous_link_note() -> str | None:
    """A reminder when the previous panel link was never opened (token not redeemed)."""
    if not _last:
        return None
    state, _ = _last["browser"].link_state(_last["url"])
    if state in ("unused", "expired"):
        return (f"Note: the {_last['what']} link from {_last['tool']} at {_last['at']} was never opened "
                f"({'still valid' if state == 'unused' else 'now expired'}). Open panels for the user yourself "
                "(see open_in_browser) or call stata_open_panel.")
    return None


def browser_lines(what: str, link: dict, tool: str, support: Support, mode: str, auto: str = "off") -> str:
    """Instruction to the assistant (first) and to the user: open the panel now, by the assistant's browser first."""
    # neutral wording. Hosts that render MCP Apps resources without declaring the capability (the ext-apps
    # reference host, for one) show the panel and this text side by side; "does not show" confused users there.
    why = ("" if mode == "browser" else
           f"The {what} panel is shown inside the chat by clients that support MCP Apps; this client did not declare "
           "that support, so the panel is also offered as a browser link.\n")
    if auto == "now":
        act = ("The server has just opened it in the user's default browser. Do NOT open the link yourself (it is "
               "single-use); tell the user the panel is open in their browser.")
    else:
        act = ("ACTION FOR THE ASSISTANT, do it now without asking: open this link in your built-in browser or browser "
               "tool (for example a browser tab of this app). If you have no browser tool, call stata_open_panel "
               "and the server opens it in the user's default browser.")
        if auto == "fallback":
            act += (f" If the link is still unopened after {auto_open_delay():g} seconds, the server opens it in the "
                    "user's default browser by itself.")
    return (f"{why}{act}\nThe {what} panel: {link['url']}\n"
            f"Also give the user this link. Single-use, valid for {link['expires_in_s'] // 60} minutes, 127.0.0.1 "
            f"only. If it says the link was already used or expired, call stata_open_panel for a new one "
            f"(or {tool} again with mode='browser').")


def hint_line(tool: str) -> str:
    return (f"(If you cannot see the panel in this chat, call {tool} again with mode='browser' for a local browser "
            "link.)")


def handoff(browser: Any, link: dict, what: str, tool: str, support: Support, mode: str) -> str:
    """Everything a browser-route result says first: a reminder about an unopened previous link, then the
    instruction (and the server's auto-open policy starts for this link)."""
    prev = previous_link_note()
    auto = remember_link(browser, link, tool, what)
    how = browser_lines(what, link, tool, support, mode, auto)
    return f"{how}\n{prev}" if prev else how

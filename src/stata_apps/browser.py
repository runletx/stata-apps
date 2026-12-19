"""Companion browser mode: a loopback HTTP server inside the MCP main process.

For clients without embedded UI (Claude Code, Codex, ...). ``stata_event_study`` returns a short-lived
link; the page is the same single-file React build as the MCP Apps panel, served here, and it talks to the
same ``JobManager`` / Stata worker as the MCP tools (one process, one event loop, one session).

Security model
--------------
* Binds 127.0.0.1 only, on a port chosen by the OS (port 0), started on first use.
* **Host** must be ``127.0.0.1:<port>`` or ``localhost:<port>`` (DNS-rebinding defence); **Origin**, when
  present, must be exactly ``http://127.0.0.1:<port>`` / ``http://localhost:<port>``; every API call is a
  POST and must carry a matching Origin, ``Sec-Fetch-Site`` (if sent) must be ``same-origin``, the body must
  be ``application/json`` and a per-session CSRF header must match. Otherwise: 403.
* **Credentials**: the link carries a one-time token (32 random bytes, 10 minutes). ``GET /lab?t=...``
  exchanges it for an HttpOnly, SameSite=Lax session cookie (name contains the port, because cookies are
  shared across ports of one host) and redirects to ``/lab``, so the token leaves the address bar at once.
  Tokens and cookies are stored only as SHA-256 hashes, never logged (uvicorn access log is off).
  Sessions expire after 2 h idle / 12 h absolute and when the MCP process exits.
* **No CORS** (no Access-Control-* headers at all; preflights fail).
* **Only the panel's structured endpoints** exist: submit / submit_fixed / job / baseline / history /
  critical_value / context / export / figure / prefs (and, with the Mock engine, mock_open). There is no route that runs arbitrary
  Stata code; every body is validated against the same typed signature as the MCP tool.
* uvicorn logs go through the root logger to stderr (``log_config=None``); nothing is written to stdout.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import inspect
import json
import logging
import secrets
import socket
import time
from dataclasses import dataclass
from typing import Any, Callable

import uvicorn
from pydantic import ValidationError, validate_call
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

log = logging.getLogger("stata_apps.browser")

TOKEN_TTL_S = 600
SESSION_IDLE_S = 2 * 3600
SESSION_MAX_S = 12 * 3600
MAX_SESSIONS = 32
MAX_BODY = 64 * 1024
# the panel's figure export carries the SVG / PNG it drew (kit_export accepts up to 12 MB): a larger cap for that
# one endpoint (a facet scatter's SVG and every 300 dpi PNG were refused with HTTP 413 before)
MAX_BODY_EXPORT = 16 * 1024 * 1024
CSRF_HEADER = "x-stata-apps-csrf"


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


@dataclass
class _BrowserSession:
    csrf: str
    created: float
    last: float


class _QuietServer(uvicorn.Server):
    """Runs inside the MCP event loop: never touch the process's signal handlers."""

    @contextlib.contextmanager
    def capture_signals(self):  # type: ignore[override]
        yield


def _forbidden(why: str) -> Response:
    return JSONResponse({"error": "forbidden", "reason": why}, status_code=403)


_PAGE_403 = """<!doctype html><html><head><meta charset="utf-8"><title>stata-apps</title></head>
<body style="font-family:system-ui,sans-serif;max-width:40em;margin:3em auto;line-height:1.6">
<h1>链接已失效或已用过 / Link expired or already used</h1>
<p>面板链接是一次性的，10 分钟内有效。它可能已经在另一个浏览器窗口或 AI 的内置浏览器里打开了：请在那里继续。
否则请让 AI 调用 <code>stata_open_panel</code>，它会签发一个新链接并在默认浏览器里打开。</p>
<p>Panel links are single-use and valid for 10 minutes. This one may already be open in another browser window or
in the assistant's built-in browser: continue there. Otherwise ask the assistant to call
<code>stata_open_panel</code>; it issues a new link and opens it in your default browser.</p></body></html>"""


class BrowserServer:
    def __init__(self, html_loader: Callable[[], str], api: dict[str, Callable], *, engine: str = "stata",
                 pages: dict[str, tuple[Callable[[], str], dict[str, Callable]]] | None = None) -> None:
        """``html_loader`` + ``api``: the Event Study Lab at /lab (/api/es/<op>). ``pages``: more panels on the same
        server, path -> (html loader, api), e.g. {"/kit": (...)} served at /kit with /api/kit/<op>."""
        self._html_loader = html_loader
        self._api = {name: validate_call(fn, config={"arbitrary_types_allowed": True}) for name, fn in api.items()}
        self._pages: dict[str, Callable[[], str]] = {"/lab": html_loader}
        self._apis: dict[str, dict[str, Callable]] = {"es": self._api}
        for path, (loader, papi) in (pages or {}).items():
            self._pages[path] = loader
            self._apis[path.strip("/")] = {n: validate_call(fn, config={"arbitrary_types_allowed": True})
                                           for n, fn in papi.items()}
        self.engine = engine
        self.port: int | None = None
        self._server: _QuietServer | None = None
        self._task: asyncio.Task | None = None
        self._start_lock: asyncio.Lock | None = None
        self._tokens: dict[str, float] = {}           # sha256(token) -> expiry
        # every link issued by this process: sha256(token) -> {path, issued, expires, opened (time or None)};
        # lets stata_open_panel refuse links it did not issue and tell whether a link was ever opened
        self._issued: dict[str, dict] = {}
        self._sessions: dict[str, _BrowserSession] = {}  # sha256(cookie) -> session
        self.counters: dict[str, int] = {"links": 0, "exchanged": 0, "forbidden": 0, "api": 0}

    # ------------------------------------------------------------ lifecycle ----
    @property
    def started(self) -> bool:
        return self._server is not None and self._server.started

    async def ensure_started(self, port: int = 0) -> int:
        if self._start_lock is None:
            self._start_lock = asyncio.Lock()
        async with self._start_lock:
            if self.started and self.port:
                return self.port
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)  # type: ignore[attr-defined]
            sock.bind(("127.0.0.1", port))
            self.port = sock.getsockname()[1]
            cfg = uvicorn.Config(self.app(), host="127.0.0.1", port=self.port, log_config=None, access_log=False,
                                 lifespan="off", server_header=False, proxy_headers=False, ws="none")
            self._server = _QuietServer(cfg)
            self._task = asyncio.get_running_loop().create_task(self._server.serve(sockets=[sock]))
            for _ in range(200):
                if self._server.started or self._task.done():
                    break
                await asyncio.sleep(0.01)
            if not self._server.started:
                exc = self._task.exception() if self._task.done() else None
                raise RuntimeError(f"companion browser server failed to start: {exc!r}")
            log.info("companion browser server listening on 127.0.0.1:%d (engine %s)", self.port, self.engine)
            return self.port

    async def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._task is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._task, 5)

    # ---------------------------------------------------------- credentials ----
    @property
    def cookie_name(self) -> str:
        return f"stata_apps_{self.port}"

    def issue_link(self, path: str = "/lab", spec_id: str | None = None) -> dict:
        assert self.port, "server not started"
        assert path in self._pages, path
        now = time.time()
        self._tokens = {k: v for k, v in self._tokens.items() if v > now}
        token = secrets.token_urlsafe(32)
        self._tokens[_h(token)] = now + TOKEN_TTL_S
        self._issued = {k: v for k, v in self._issued.items() if v["expires"] > now - 86_400}
        self._issued[_h(token)] = {"spec_id": spec_id, "path": path, "issued": now, "expires": now + TOKEN_TTL_S, "opened": None}
        self.counters["links"] += 1
        log.info("browser link issued (single use, expires in %ds)", TOKEN_TTL_S)  # never log the token
        return {"url": f"http://127.0.0.1:{self.port}{path}?t={token}", "expires_in_s": TOKEN_TTL_S,
                "port": self.port}

    def link_spec(self, url):
        from urllib.parse import parse_qs, urlsplit
        return self._issued[_h(parse_qs(urlsplit(url).query)["t"][0])]["spec_id"]

    def _consume_token(self, token: str | None) -> bool:
        if not token or len(token) > 200:
            return False
        exp = self._tokens.pop(_h(token), None)
        ok = exp is not None and exp > time.time()
        if ok and _h(token) in self._issued:
            self._issued[_h(token)]["opened"] = time.time()
        return ok

    def link_state(self, url: str) -> tuple[str, str | None]:
        """("unused" | "opened" | "expired" | "foreign", path) for a link URL. "foreign" = not a link this server
        issued (other host / port / path, unknown token)."""
        from urllib.parse import parse_qs, urlsplit

        try:
            u = urlsplit(url)
            token = (parse_qs(u.query).get("t") or [None])[0]
        except ValueError:
            return "foreign", None
        if u.scheme != "http" or u.hostname != "127.0.0.1" or u.port != self.port or u.path not in self._pages:
            return "foreign", None
        rec = self._issued.get(_h(token)) if token and len(token) <= 200 else None
        if rec is None or rec["path"] != u.path:
            return "foreign", None
        if rec["opened"] is not None:
            return "opened", u.path
        if rec["expires"] <= time.time():
            return "expired", u.path
        return "unused", u.path

    def _new_session(self) -> tuple[str, _BrowserSession]:
        now = time.time()
        self._sessions = {k: s for k, s in self._sessions.items() if self._alive(s, now)}
        while len(self._sessions) >= MAX_SESSIONS:
            self._sessions.pop(min(self._sessions, key=lambda k: self._sessions[k].last))
        cookie = secrets.token_urlsafe(32)
        sess = _BrowserSession(csrf=secrets.token_urlsafe(24), created=now, last=now)
        self._sessions[_h(cookie)] = sess
        return cookie, sess

    @staticmethod
    def _alive(s: _BrowserSession, now: float) -> bool:
        return now - s.last < SESSION_IDLE_S and now - s.created < SESSION_MAX_S

    def _session_of(self, request: Request) -> _BrowserSession | None:
        cookie = request.cookies.get(self.cookie_name)
        if not cookie or len(cookie) > 200:
            return None
        s = self._sessions.get(_h(cookie))
        now = time.time()
        if s is None or not self._alive(s, now):
            return None
        s.last = now
        return s

    # -------------------------------------------------------------- checks ----
    def _allowed_hosts(self) -> set[str]:
        return {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}

    def _allowed_origins(self) -> set[str]:
        return {f"http://{h}" for h in self._allowed_hosts()}

    def _origin_problem(self, request: Request, *, required: bool) -> str | None:
        origin = request.headers.get("origin")
        if origin is None:
            return "missing Origin" if required else None
        if origin not in self._allowed_origins():
            return "bad Origin"
        site = request.headers.get("sec-fetch-site")
        if site is not None and site not in ("same-origin", "none"):
            return "cross-site request"
        return None

    # --------------------------------------------------------------- app ----
    def app(self) -> Callable:
        routes = [Route(p, self._lab, methods=["GET"]) for p in self._pages]
        routes.append(Route("/api/{group}/{op}", self._api_call, methods=["POST"]))
        inner = Starlette(routes=routes)
        hosts = self._allowed_hosts

        async def guard(scope, receive, send):
            if scope["type"] != "http":
                return await inner(scope, receive, send)
            headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
            if headers.get("host") not in hosts():
                self.counters["forbidden"] += 1
                return await _forbidden("bad Host")(scope, receive, send)

            async def send_secured(msg):
                if msg["type"] == "http.response.start":
                    h = list(msg.get("headers", []))
                    h += [(b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"no-referrer"),
                          (b"x-frame-options", b"DENY"), (b"cache-control", b"no-store"),
                          (b"cross-origin-resource-policy", b"same-origin")]
                    msg = {**msg, "headers": h}
                await send(msg)

            return await inner(scope, receive, send_secured)

        return guard

    def _page(self, sess: _BrowserSession, path: str = "/lab") -> str:
        html = self._pages.get(path, self._html_loader)()
        meta = (f'<meta name="stata-apps-transport" content="http">'
                f'<meta name="stata-apps-csrf" content="{sess.csrf}">'
                f'<meta name="stata-apps-engine" content="{self.engine}">'
                '<meta name="referrer" content="no-referrer">')
        return html.replace("<head>", "<head>" + meta, 1) if "<head>" in html else meta + html

    async def _lab(self, request: Request) -> Response:
        bad = self._origin_problem(request, required=False)
        if bad:
            self.counters["forbidden"] += 1
            return _forbidden(bad)
        token = request.query_params.get("t")
        if token is not None:
            if self._issued.get(_h(token), {}).get("path") != request.url.path or not self._consume_token(token):
                self.counters["forbidden"] += 1
                return HTMLResponse(_PAGE_403, status_code=403)
            sid = self._issued[_h(token)]["spec_id"]
            dest = request.url.path + (f"?spec_id={sid}" if sid else "")
            if self._session_of(request):
                self.counters["exchanged"] += 1
                return RedirectResponse(dest, status_code=303)
            cookie, _ = self._new_session()
            self.counters["exchanged"] += 1
            resp = RedirectResponse(dest, status_code=303)  # the token leaves the address bar
            resp.set_cookie(self.cookie_name, cookie, httponly=True, samesite="lax", path="/", max_age=SESSION_MAX_S)
            return resp
        sess = self._session_of(request)
        if sess is None:
            self.counters["forbidden"] += 1
            return HTMLResponse(_PAGE_403, status_code=403)
        csp = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
               "connect-src 'self'; font-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        return HTMLResponse(self._page(sess, request.url.path), headers={"content-security-policy": csp})

    async def _api_call(self, request: Request) -> Response:
        bad = self._origin_problem(request, required=True)
        sess = self._session_of(request) if not bad else None
        if not bad and sess is None:
            bad = "no valid session cookie"
        if not bad and not secrets.compare_digest(request.headers.get(CSRF_HEADER, ""), sess.csrf):  # type: ignore[union-attr]
            bad = "bad CSRF header"
        if not bad and not request.headers.get("content-type", "").startswith("application/json"):
            bad = "content-type must be application/json"
        if bad:
            self.counters["forbidden"] += 1
            return _forbidden(bad)
        op = request.path_params["op"]
        fn = self._apis.get(request.path_params["group"], {}).get(op)
        if fn is None:
            return JSONResponse({"error": "not_found", "reason": f"no endpoint {op!r}"}, status_code=404)
        body = await request.body()
        cap = MAX_BODY_EXPORT if (request.path_params["group"], op) == ("kit", "export") else MAX_BODY
        if len(body) > cap:
            return JSONResponse({"error": "too_large"}, status_code=413)
        try:
            args = json.loads(body or b"{}")
        except ValueError:
            return JSONResponse({"error": "bad_json"}, status_code=400)
        if not isinstance(args, dict):
            return JSONResponse({"error": "bad_json", "reason": "body must be a JSON object"}, status_code=400)
        self.counters["api"] += 1
        try:
            res = fn(**args)
            if inspect.isawaitable(res):
                res = await res
        except ValidationError as exc:
            return JSONResponse({"isError": True, "structuredContent": {
                "status": "invalid_arguments", "message": _short_validation(exc)}}, status_code=400)
        except TypeError as exc:
            return JSONResponse({"isError": True, "structuredContent": {
                "status": "invalid_arguments", "message": str(exc)}}, status_code=400)
        text = "".join(getattr(c, "text", "") for c in (res.content or []))
        return JSONResponse({"isError": bool(res.is_error), "structuredContent": res.structured_content, "text": text})


def _short_validation(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()[:5])


def api_routes() -> dict[str, Any]:
    """Endpoint name -> the same coroutine the MCP tool runs (imported lazily to avoid an import cycle)."""
    from . import export_tools as xt
    from . import figure_tools as ft
    from . import panel_tools as pt
    from . import pick_tools as pk

    routes = {"submit": pt.es_submit, "submit_fixed": pt.es_submit_fixed, "job": pt.es_job,
              "baseline": pt.es_pin_baseline, "history": pt.es_history, "critical_value": pt.es_critical_value,
              "context": pt.es_panel_context, "export": xt.es_export_do,
              "figure": ft.es_figure, "prefs": pt.es_prefs,
              "pick_folder": pk.sa_pick_folder, "reveal": pk.sa_reveal}
    if pt.engine_name() == "mock":
        routes["mock_open"] = pt.mock_open
    return routes

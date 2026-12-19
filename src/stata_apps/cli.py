"""Command line entry point: ``stata-apps serve | demo | setup | doctor``."""

from __future__ import annotations

import argparse
import os
import platform
import struct
import sys

from . import __version__
from .config import find_stata, setup_logging


# Python versions the wheel was verified with (smoke test in a clean venv, real Stata 18).
SUPPORTED_PY = ((3, 11), (3, 12))
_REQUIRED = ("reghdfe", "ftools")
_DEP_PROBE = "\n".join(
    f'capture findfile {d}.ado\nif _rc display "DEP {d} MISSING"\nelse display "DEP {d} " r(fn)' for d in _REQUIRED)
_TAG = {"ok": "正常 OK", "warn": "警告 WARN", "error": "错误 ERROR", "info": "信息 INFO"}


def _doctor(start_stata: bool) -> int:
    """One-shot environment check. Every line: status, what, detail, and a fix when something is wrong."""
    counts = {"ok": 0, "warn": 0, "error": 0, "info": 0}

    def line(status: str, what: str, detail: str = "", fix: str = "") -> None:
        counts[status] += 1
        # doctor is an interactive command, so stdout is fine here (it never runs under MCP).
        print(f"[{_TAG[status]:<8}] {what}" + (f": {detail}" if detail else ""))
        if fix:
            print(f"{'':11}修复 / fix: {fix}")

    from .buildinfo import describe as _build

    line("info", "stata-apps", _build() + "（非 StataCorp 官方 / not affiliated with StataCorp）")
    bits = struct.calcsize("P") * 8
    py = f"Python {sys.version.split()[0]} {bits}-bit ({sys.executable})"
    if bits != 64:
        line("error", "Python", py, "pystata 需要 64 位 Python / pystata needs a 64-bit Python")
    elif sys.version_info[:2] not in SUPPORTED_PY:
        line("warn", "Python", py + "; 只验证过 / verified only with " + ", ".join(f"{a}.{b}" for a, b in SUPPORTED_PY),
             "uv tool install --python 3.11 stata-apps")
    else:
        line("ok", "Python", py)
    line("info", "OS", platform.platform())

    loc = find_stata()
    stata_ok = loc.path is not None
    if not stata_ok:
        line("error", "Stata", "未找到 / not found: " + "; ".join(loc.problems),
             '设置环境变量 STATA_APPS_STATA_DIR 或 STATA_PATH，例如 / set STATA_APPS_STATA_DIR, e.g. '
             '"C:\\Program Files\\Stata18"')
    else:
        line("ok", "Stata 路径 / directory", f"{loc.path}（来源 / found via {loc.source}）")
        if loc.edition:
            line("ok", "Stata 版本类型 / edition", loc.edition.upper())
        else:
            line("error", "Stata 版本类型 / edition", "无法判断 / unknown", "设置 STATA_APPS_EDITION=mp|se|be")
        for p in loc.problems:
            line("warn", "Stata", p)
        if (loc.path / "utilities" / "pystata").is_dir():
            line("ok", "pystata", f"{loc.path / 'utilities' / 'pystata'}")
    try:
        import stata_setup  # noqa: F401  # type: ignore[import-not-found]

        line("ok", "stata_setup", "可导入 / importable")
    except ImportError:
        line("error", "stata_setup", "未安装 / not installed", "pip install stata-setup")

    _check_assets(line)

    if not start_stata:
        line("info", "启动 Stata / Stata start", "已跳过 / skipped (--no-stata)")
    elif stata_ok:
        _check_stata_runtime(line)
    _check_clients(line, loc)

    verdict = ("有错误 / errors found" if counts["error"] else
               "有警告 / warnings" if counts["warn"] else "全部正常 / all good")
    print(f"\n结论 / summary: {verdict}（正常 OK {counts['ok']}，警告 WARN {counts['warn']}，"
          f"错误 ERROR {counts['error']}）")
    return 1 if counts["error"] else 0


def _check_assets(line) -> None:
    from importlib import resources

    pkg = resources.files("stata_apps")
    ui = pkg / "ui" / "event_study.html"
    if ui.is_file() and len(ui.read_bytes()) > 50_000:
        line("ok", "前端 / panel", f"ui/event_study.html ({len(ui.read_bytes()) // 1024} KB)")
    else:
        line("error", "前端 / panel", "ui/event_study.html 缺失 / missing", "重新安装 stata-apps / reinstall stata-apps")
    names = ("main", "dgp", "no_never")
    missing = [n for n in names if not (pkg / "mock_data" / f"{n}.json.gz").is_file()]
    if missing:
        line("error", "Mock 数据 / data", "缺失 / missing: " + ", ".join(missing), "重新安装 stata-apps / reinstall")
    else:
        line("ok", "Mock 数据 / data", ", ".join(names))


def _check_stata_runtime(line) -> None:
    import asyncio

    from .session import StataSession, WorkerError

    async def probe() -> dict:
        s = StataSession()
        try:
            res, _, _ = await s.call("run", {"code": _DEP_PROBE, "echo": False, "max_output_chars": 4000}, timeout=180)
            info = await s.status()
            return {"run": res, "info": info}
        finally:
            s.shutdown()

    try:
        out = asyncio.run(probe())
    except WorkerError as exc:
        line("error", "pystata 加载 / load", str(exc)[:600],
             "确认 Stata 版本 17 以上、许可有效，Python 为 64 位 / check Stata 17+, licence, 64-bit Python")
        return
    info = out["info"]["stata"] or {}
    line("ok", "pystata 加载 / load", f"Stata {info.get('stata_version')}（{info.get('init_seconds')}s，"
         f"Job Object: {out['info']['job_object']}）")
    found = {}
    for ln in out["run"]["output"].splitlines():
        if ln.startswith("DEP "):
            _, name, val = ln.split(" ", 2)
            found[name] = val.strip()
    for name in _REQUIRED:
        where = found.get(name, "")
        if where and where != "MISSING":
            line("ok", f"ado: {name}", where)
        else:
            line("error", f"ado: {name}", "未安装 / not installed（stata-apps 不会自动安装 / never installs packages）",
                 f"在 Stata 里运行 / run in Stata: ssc install {name}, replace")


def _check_clients(line, loc) -> None:
    from . import setup_clients as sc

    cmd = sc.server_command()
    for t in sc.resolve_targets(list(sc.CLIENTS), {}, use_cli=False):
        what = f"客户端 / client: {t.label}"
        if not t.installed:
            line("info", what, "未检测到 / not found")
            continue
        pl = sc.make_plan(t, sc.desired_entry(t.client, loc, cmd))
        others = f"；其他条目 / others: {', '.join(pl.other_servers)}" if pl.other_servers else ""
        if pl.action == "error":
            line("warn", what, f"{t.path}: {pl.message}", "手动检查配置文件 / check the file by hand")
        elif pl.action == "unchanged":
            line("ok", what, f"已配置 / configured ({t.path}){others}")
        elif pl.action == "update":
            line("warn", what, f"已配置但与当前安装不一致 / configured, but differs from this install ({t.path}){others}",
                 "stata-apps setup（先预览 / preview first）")
        else:
            line("warn", what, f"未配置 / not configured ({t.path}){others}", "stata-apps setup（先预览 / preview first）")


def _demo(dataset: str, port: int, open_browser: bool) -> int:
    """Mock workbench in the browser: no Stata needed (recorded real-Stata snapshots)."""
    import asyncio
    import os

    os.environ["STATA_APPS_ENGINE"] = "mock"
    os.environ["STATA_APPS_MOCK_DATASET"] = dataset
    from . import panel_tools  # noqa: F401  (imports server with the mock engine)
    from .mock_engine import NOTICE_ZH, available_datasets

    async def run() -> None:
        res = await panel_tools.mock_open(dataset)
        if res.is_error:
            raise SystemExit("".join(getattr(c, "text", "") for c in res.content))
        b = await panel_tools.browser_server(port)

        def show() -> None:
            link = b.issue_link()
            # demo is an interactive command, not an MCP server: stdout is fine here
            print(f"\n  {link['url']}\n  (一次性链接，{link['expires_in_s'] // 60} 分钟内有效 / single-use, "
                  f"{link['expires_in_s'] // 60} min; 按回车生成新链接 / press Enter for a new link, Ctrl+C to quit)",
                  flush=True)
            if open_browser:
                import webbrowser

                webbrowser.open(link["url"])

        print(f"stata-apps {__version__} demo — {NOTICE_ZH} / Mock data, not a live Stata result.")
        print("预置数据 / datasets: " + ", ".join(f"{d['name']} ({d['title_zh']})" for d in available_datasets()))
        print(f"Event Study Lab (Mock) on http://127.0.0.1:{b.port}/ — only this computer can connect.")
        show()
        loop = asyncio.get_running_loop()
        while True:
            line = await loop.run_in_executor(None, sys.stdin.readline)
            if not line:  # stdin closed: keep serving
                await asyncio.Event().wait()
            show()

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="stata-apps", description="Stata MCP server with interactive econometrics "
                                 "(not affiliated with StataCorp).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sv = sub.add_parser("serve", help="run the stdio MCP server")
    sv.add_argument("--http", type=int, metavar="PORT", default=None,
                    help=argparse.SUPPRESS)  # developer test mode (ext-apps basic-host); needs STATA_APPS_DEV=1
    sv.add_argument("--mock", action="store_true",
                    help="use the Mock engine (recorded snapshots, no Stata); same as STATA_APPS_ENGINE=mock")
    dm = sub.add_parser("demo", help="Mock Event Study Lab in the browser (no Stata needed)")
    dm.add_argument("--dataset", choices=("main", "dgp", "no_never"), default="main")
    dm.add_argument("--port", type=int, default=0, help="loopback port (default: chosen by the OS)")
    dm.add_argument("--open", action="store_true", help="open the link in the default browser")
    from .setup_clients import add_parser as _add_setup

    _add_setup(sub)
    d = sub.add_parser("doctor", help="check the local environment")
    d.add_argument("--no-stata", action="store_true", help="do not start Stata")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)
    if a.cmd == "serve":
        setup_logging("stata-apps")
        if a.mock:
            os.environ["STATA_APPS_ENGINE"] = "mock"
        if a.http is not None and os.environ.get("STATA_APPS_DEV") != "1":
            print("stata-apps: --http is a developer test mode (set STATA_APPS_DEV=1 to use it).", file=sys.stderr)
            return 2
        from .server import serve

        serve(http_port=a.http)
        return 0
    if a.cmd in ("doctor", "setup"):
        os.environ.setdefault("STATA_APPS_LOG_LEVEL", "WARNING")  # their own output is the report
    setup_logging("stata-apps")
    if a.cmd == "demo":
        return _demo(a.dataset, a.port, a.open)
    if a.cmd == "setup":
        from .setup_clients import run as _setup

        return _setup(a)
    return _doctor(start_stata=not a.no_stata)


if __name__ == "__main__":
    sys.exit(main())

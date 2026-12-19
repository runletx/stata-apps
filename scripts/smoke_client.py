"""Minimal clients for scripts/smoke_wheel.ps1 (runs inside the clean venv, never imports the repo's source).

    python -I smoke_client.py mcp  <stata-apps.exe> <es_main.csv>   # stdio MCP: stata_run + event study
    python -I smoke_client.py demo <url>                            # HTTP: the demo page opens

Prints one summary line; exit code 0 on success. On failure the details go to stderr.
"""

from __future__ import annotations

import asyncio
import http.client
import json
import math
import re
import sys
from urllib.parse import urlsplit


def _text(res) -> str:
    return "".join(getattr(c, "text", "") for c in res.content)


async def mcp_check(exe: str, csv: str) -> str:
    from mcp import Client, StdioServerParameters
    from mcp.client.stdio import stdio_client

    import os

    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "STATA_APPS_LOG_LEVEL": "WARNING"}
    env.pop("STATA_APPS_DEV", None)  # a normal install: no developer-only tools
    params = StdioServerParameters(command=exe, args=["serve"], env=env)
    with open(os.devnull, "w") as devnull:
        async with Client(stdio_client(params, errlog=devnull), read_timeout_seconds=300) as client:
            tools = {t.name for t in (await client.list_tools()).tools}
            need = {"stata_run", "stata_inspect", "stata_session", "stata_event_study", "stata_event_study_export",
                    "stata_table", "kit_export"}
            assert need <= tools, f"missing tools: {need - tools}"
            dev = {t for t in tools if "gate" in t.lower() or t in ("es_estimate", "es_fixed_sample")}
            assert not dev, f"developer-only tools in a normal install: {dev}"
            # 1. stata_run: sysuse auto + regress (known textbook numbers)
            r = await client.call_tool("stata_run", {"code": "sysuse auto, clear\nregress price mpg weight\n"
                                                     'display "SMOKE " e(N) " " %12.6f _b[weight] " " %12.6f _b[mpg]'})
            t = _text(r)
            assert not r.is_error, t[-2000:]
            m = re.search(r"SMOKE (\d+)\s+(-?[\d.]+)\s+(-?[\d.]+)", t)
            assert m, t[-2000:]
            n, bw, bm = int(m.group(1)), float(m.group(2)), float(m.group(3))
            assert n == 74 and abs(bw - 1.746559) < 1e-5 and abs(bm - (-49.51222)) < 1e-4, (n, bw, bm)
            # 1b. Table Kit: a regression table and a Word export (python-docx / XlsxWriter from the wheel's dependencies)
            r = await client.call_tool("stata_run", {"code": "estimates store smoke_m1"})
            assert not r.is_error, _text(r)[-2000:]
            r = await client.call_tool("stata_table", {"kind": "regression", "estimates": ["smoke_m1"]})
            assert not r.is_error and "| Weight (lbs.) | 1.747*** |" in _text(r), _text(r)[-2000:]
            ksc = r.structured_content or {}
            r = await client.call_tool("kit_export", {"spec_id": ksc["spec"]["id"], "format": "docx", "content": True,
                                                      "session_id": ksc["session_id"]})
            assert not r.is_error and (r.structured_content or {}).get("content_b64", "").startswith("UEsD"), _text(r)
            # 2. event study on the test data (same path the panel takes, through the MCP server)
            r = await client.call_tool("stata_run", {"code": f'import delimited using "{csv}", clear'})
            assert not r.is_error, _text(r)[-2000:]
            roles = {"outcome": "y", "id": "id", "time": "year", "first_treat": "g"}
            r = await client.call_tool("stata_event_study", roles)
            assert not r.is_error, _text(r)[-2000:]
            cfg = r.structured_content or {}
            # the panel's own path: async job (es_submit) polled with es_job
            r = await client.call_tool("es_submit", {**roles, "panel_id": "smoke", "req_version": 1,
                                                     "session_id": cfg["session_id"], "epoch": cfg["epoch"]})
            assert not r.is_error, _text(r)[-2000:]
            job_id = (r.structured_content or {})["job_id"]
            for _ in range(240):
                r = await client.call_tool("es_job", {"job_id": job_id, "wait_ms": 1500})
                st = r.structured_content or {}
                if st.get("state") not in ("queued", "running"):
                    break
            assert st.get("state") == "done", st
            sc = st["result"]
            pt = sc["pretrend_test"]
            assert sc["N"] == 3388, sc["N"]  # default spec, bin, e(N) = 3388
            assert abs(pt["F"] - 1.152918) < 1e-5 and abs(pt["p"] - 0.332357) < 1e-5, pt
            est = [c for c in sc["coefficients"] if not c["omitted"]]
            assert len(est) >= 8, sc["coefficients"]
            for c in est:
                assert math.isfinite(c["coef"]) and c["ci_low"] <= c["coef"] <= c["ci_high"], c
            # the user's data are untouched by the event study (no temporary variables left)
            r = await client.call_tool("stata_inspect", {"what": "data"})
            names = [v["name"] for v in (r.structured_content or {}).get("variables", [])]
            assert "y" in names and not any(n.startswith(("_es_", "__es_", "__sa_")) for n in names), names
    return (f"{len(tools)} tools; regress N=74 b_weight={bw:.6f}; event study N={sc['N']} "
            f"pre-trend F={pt['F']:.6f} p={pt['p']:.6f}")


def demo_check(url: str) -> str:
    u = urlsplit(url)
    c = http.client.HTTPConnection("127.0.0.1", u.port, timeout=30)
    c.request("GET", u.path + "?" + u.query, headers={"Host": f"127.0.0.1:{u.port}"})
    r = c.getresponse()
    r.read()
    assert r.status == 303, f"link exchange: HTTP {r.status}"
    cookie = r.getheader("Set-Cookie").split(";", 1)[0]
    c.request("GET", "/lab", headers={"Host": f"127.0.0.1:{u.port}", "Cookie": cookie})
    r = c.getresponse()
    body = r.read().decode("utf-8", "replace")
    assert r.status == 200 and "<html" in body.lower() and len(body) > 50_000, f"/lab: HTTP {r.status}, {len(body)} B"
    c.close()
    return f"/lab HTTP 200, {len(body) // 1024} KB"


_REQUIRED_FILES = ("stata_apps/ui/event_study.html", "stata_apps/ui/chart.html", "stata_apps/mock_data/kit.json.gz",
                   "stata_apps/mock_data/main.json.gz",
                   "stata_apps/mock_data/dgp.json.gz", "stata_apps/mock_data/no_never.json.gz", "stata_apps/cli.py",
                   "stata_apps/licenses/OFL-1.1-Inter.txt", "stata_apps/licenses/THIRD_PARTY_NOTICES.txt")
# Local paths and StataCorp material must not ship. Patterns are checked in every file (gzip data decompressed).
# (built from pieces, so that this file passes the release scan for local paths itself)
_FORBIDDEN = (b"Admin" + b"istrator", b"Q:" + rb"\\", b"Q:" + b"/", rb"\\" + rb"Users\\", rb"\\\\" + rb"Users\\\\",
              b"/" + b"Users/", rb"stata.lic",
              rb"StataCorp LLC. All rights")
_FORBIDDEN_NAMES = re.compile(r"(?i)(\.dll|\.exe|\.lic|\.ado|\.dta|pystata|sfi|/tests?/|_artifacts|__pycache__|"
                             r"spikes|prototypes|dev_tools)")


def wheel_check(path: str) -> str:
    import gzip
    import zipfile

    z = zipfile.ZipFile(path)
    names = z.namelist()
    missing = [f for f in _REQUIRED_FILES if f not in names]
    assert not missing, f"missing in wheel: {missing}"
    bad_names = [n for n in names if _FORBIDDEN_NAMES.search(n)]
    assert not bad_names, f"files that must not ship: {bad_names}"
    hits = []
    for n in names:
        b = z.read(n)
        if n.endswith(".gz"):
            b = gzip.decompress(b)
        hits += [(n, p.decode()) for p in _FORBIDDEN if p in b]
    assert not hits, f"local paths / StataCorp material: {hits}"
    # per-file soft cap 1.5 MiB: both single-file panels embed an Inter variable-font subset (SIL OFL 1.1) with
    # Latin / Greek / Cyrillic / symbols, about +145 KB each as base64 (chart.html about 1.14 MB)
    big = [(n, z.getinfo(n).file_size) for n in names if z.getinfo(n).file_size > 1_572_864]
    assert not big, f"unexpected big files: {big}"
    total = sum(z.getinfo(n).file_size for n in names)
    import os

    return (f"{len(names)} files, {os.path.getsize(path) // 1024} KB compressed / {total // 1024} KB unpacked; "
            "panel + 3 Mock snapshots present; no local paths, no StataCorp files, no spikes / dev tools")


def main() -> int:
    try:
        if sys.argv[1] == "wheel":
            print(wheel_check(sys.argv[2]))
        elif sys.argv[1] == "mcp":
            print(asyncio.run(mcp_check(sys.argv[2], sys.argv[3])))
        elif sys.argv[1] == "demo":
            print(demo_check(sys.argv[2]))
        else:
            raise SystemExit(__doc__)
    except BaseException as exc:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        print(f"FAILED: {exc!r}"[:400])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

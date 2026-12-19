"""Stata Core everyday use (needs Stata): errors, help, long output, graphs."""

from __future__ import annotations

import asyncio
import base64
import shutil

import pytest

from helpers import ARTIFACTS, call, mcp_client, text_of

pytestmark = pytest.mark.real_stata

OUT = ARTIFACTS / "core"
SMCL_TAGS = ("{p_end}", "{cmd:", "{opt ", "{marker", "{title:", "{synopt", "{it:")


def test_core_everyday():
    stray: list = []

    async def scenario():
        shutil.rmtree(OUT, ignore_errors=True)
        OUT.mkdir(parents=True)
        async with mcp_client("core", stray) as client:
            # --- errors: r() code, failing command, its line, readable message, hint
            r, sc = await call(client, "stata_run", {"code": 'sysuse auto, clear\nsummarize price\n'
                                                              'regress price nosuchvar\ndisplay "after"'})
            t = text_of(r)
            assert r.is_error and sc["rc"] == 111
            assert "r(111) at line 3: `regress price nosuchvar`" in t, t
            assert "message: variable nosuchvar not found" in t and "hint:" in t
            assert "b'" not in t and "\\n" not in t  # no bytes repr leaking from pystata
            ei = sc["error_info"]
            assert ei["line"] == 3 and ei["command"] == "regress price nosuchvar"
            r, sc = await call(client, "stata_run", {"code": "foreach v in a b {\n  nosuchcmd `v'\n}"})
            assert sc["rc"] == 199 and sc["error_info"]["in_block"] and sc["error_info"]["line"] == 1
            assert "command nosuchcmd is unrecognized" in text_of(r)
            r, sc = await call(client, "stata_run", {"code": "gen = "})
            assert sc["rc"] == 198 and "line 1" in text_of(r)

            # --- help: plain text, no SMCL, no epoch bump
            _, st0 = await call(client, "stata_session")
            r, sc = await call(client, "stata_run", {"code": "help regress"})
            t = text_of(r)
            assert not r.is_error and "Linear regression" in t and "Syntax" in t
            assert not any(tag in t for tag in SMCL_TAGS), [tag for tag in SMCL_TAGS if tag in t]
            assert sc["epoch"] == st0["epoch"]
            r, sc = await call(client, "stata_run", {"code": "help nosuchthing_xyz"})
            assert "search nosuchthing_xyz" in text_of(r)
            r, sc = await call(client, "stata_run", {"code": "help r(601)"})
            assert "r(601): file not found" in text_of(r)

            # --- long output: truncated with a hint, full text via stata_output
            r, sc = await call(client, "stata_run", {"code": "help reghdfe", "max_output_chars": 3000})
            t = text_of(r)
            assert sc["truncated"] and sc["output_id"] and "stata_output(output_id=" in t
            total = sc["output_chars_total"]
            parts, off = [], 0
            while True:
                r2, s2 = await call(client, "stata_output", {"output_id": sc["output_id"], "offset": off,
                                                             "max_chars": 15000})
                assert not r2.is_error
                parts.append(text_of(r2).split("\n", 1)[1].rsplit("\n", 1)[0])
                off = s2["end"]
                if off >= s2["total"]:
                    break
            full = "".join(parts)
            assert abs(len(full) - total) <= 2 and "absorb(absvars)" in full and "Title" in full
            r2, _ = await call(client, "stata_output", {"output_id": "nope"})
            assert r2.is_error

            # --- graphs: list, export png / svg / pdf, preview as image content
            await call(client, "stata_run", {"code": "sysuse auto, clear\nscatter price mpg, name(g1)\n"
                                                     "histogram mpg, name(g2)"})
            r, sc = await call(client, "stata_graph", {"action": "list"})
            assert sc["graphs"] == ["g1", "g2"] and "g1, g2" in text_of(r)
            for fmt in ("png", "svg", "pdf"):
                path = OUT / f"g1.{fmt}"
                r, sc = await call(client, "stata_graph", {"action": "export", "name": "g1", "path": str(path)})
                assert not r.is_error, text_of(r)
                assert path.exists() and path.stat().st_size > 1000 and str(path) in text_of(r)
                imgs = [c for c in r.content if getattr(c, "type", "") == "image"]
                assert len(imgs) == 1 and imgs[0].mime_type == "image/png"
                assert base64.b64decode(imgs[0].data)[:8] == b"\x89PNG\r\n\x1a\n"
            assert (OUT / "g1.svg").read_text(encoding="utf-8", errors="replace").lstrip().startswith("<?xml")
            assert (OUT / "g1.pdf").read_bytes()[:4] == b"%PDF"
            r, _ = await call(client, "stata_graph", {"action": "export", "name": "g1", "path": str(OUT / "g1.png")})
            assert r.is_error and "already exists" in text_of(r)
            r, sc = await call(client, "stata_graph", {"action": "export"})  # current graph, temp file
            assert not r.is_error and sc["name"] in ("g1", "g2") and "temporary" in text_of(r)
            r, _ = await call(client, "stata_graph", {"action": "export", "name": "nope", "path": str(OUT / "x.png")})
            assert r.is_error and "not in memory" in text_of(r)
            # C3.1: "current" is the most recent graph (not the alphabetically last), and r() is left alone
            await call(client, "stata_run", {"code": "scatter mpg weight, name(zz)\nhistogram price, name(aa)\n"
                                                     "quietly summarize mpg"})
            r, sc = await call(client, "stata_graph", {"action": "list"})
            assert sc["current"] == "aa", sc
            r, sc = await call(client, "stata_graph", {"action": "export"})
            assert not r.is_error and sc["name"] == "aa"
            r, _ = await call(client, "stata_run", {"code": "display %7.4f r(mean)"})
            assert "21.2973" in text_of(r), text_of(r)

    asyncio.run(scenario())
    assert not stray, stray

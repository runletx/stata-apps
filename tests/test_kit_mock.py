"""Table Kit with the Mock engine (no Stata; runs in CI): tools, recorded specs, session gate, exports read back
(python-docx / openpyxl), Markdown reply, release surface of the panel tools."""

from __future__ import annotations

import asyncio
import base64
import io

import pytest

from helpers import ARTIFACTS, MOCK_ENV, call, mcp_client, text_of

pytestmark = pytest.mark.mock
V6 = ["resilience", "slack", "size", "lev", "roa", "kz"]


def _run(coro):
    return asyncio.run(coro)


async def _session(fn):
    stray: list = []
    async with mcp_client("kit-mock", stray, MOCK_ENV) as c:
        out = await fn(c)
    assert not stray, stray
    return out


def test_tables_from_recordings_and_gate():
    async def go(c):
        r, sc = await call(c, "stata_table", {"kind": "regression", "estimates": ["baseline", "controls", "full"],
                                              "model_labels": ["Baseline", "Controls", "Full model"]})
        assert not r.is_error, text_of(r)
        sp = sc["spec"]
        assert sp["kind"] == "table.models" and [m["label"]["en"] for m in sp["models"]] == ["Baseline", "Controls", "Full model"]
        assert sp["warnings"][0]["code"] == "mock"
        assert "| Treat × Post |" in text_of(r)
        sid = sc["session_id"]
        # recipe change (re-run) and the no-session / reset gate
        r2, sc2 = await call(c, "kit_data", {"spec_id": sp["id"], "session_id": sid, "patch": {"estimates": ["baseline", "controls"]}})
        assert not r2.is_error and len(sc2["spec"]["models"]) == 2
        r3, sc3 = await call(c, "kit_data", {"spec_id": sp["id"], "session_id": "other", "patch": {}})
        assert r3.is_error and sc3["status"] == "session_reset"
        r4, sc4 = await call(c, "kit_data", {"spec_id": sp["id"], "session_id": sid, "patch": {"vars": ["x"]}})
        assert r4.is_error and sc4["status"] == "invalid_arguments"
        r5, sc5 = await call(c, "stata_table", {"kind": "correlation", "vars": V6, "method": "spearman", "sample": "listwise"})
        assert not r5.is_error and sc5["spec"]["method"] == "spearman"
        assert all(c2["n"] == sc5["spec"]["cells"][0][0]["n"] for row in sc5["spec"]["cells"] for c2 in row)
        r6, sc6 = await call(c, "stata_table", {"kind": "summary", "vars": V6, "by": "soe"})
        assert [g["label"]["en"] for g in sc6["spec"]["col_groups"]] == ["Non-SOE", "SOE", "Total"]
        r7, sc7 = await call(c, "stata_table", {"kind": "summary", "vars": ["price"]})
        assert r7.is_error and "not recorded" in text_of(r7)
        r8, sc8 = await call(c, "stata_table", {"kind": "summary", "vars": ["a b"]})
        assert r8.is_error and sc8["status"] == "invalid_arguments"
        r9, sc9 = await call(c, "kit_spec", {"session_id": sid})
        assert sc9["spec"]["id"] == sc6["spec"]["id"] or sc9["current"]
        rv, scv = await call(c, "kit_estimates", {"session_id": sid})
        assert {"baseline", "controls", "full"} <= set(scv["names"])
        return sp, sid

    _run(_session(go))


def test_exports_read_back():
    docx = pytest.importorskip("docx")
    openpyxl = pytest.importorskip("openpyxl")
    out = ARTIFACTS / "kit-mock-export"
    out.mkdir(parents=True, exist_ok=True)
    for f in out.iterdir():
        f.unlink()

    async def go(c):
        r, sc = await call(c, "stata_table", {"kind": "regression", "estimates": ["baseline", "controls", "full"]})
        sp, sid = sc["spec"], sc["session_id"]
        res = {}
        for fmt in ("docx", "xlsx", "tex", "md", "csv"):
            p = out / f"reg.{fmt}"
            rr, scx = await call(c, "kit_export", {"spec_id": sp["id"], "format": fmt, "session_id": sid,
                                                   "view": {"mode": "paper", "table_number": "3"}, "path": str(p), "write": True})
            assert not rr.is_error, text_of(rr)
            assert scx["written"] and p.exists()
            res[fmt] = p
        # never overwrite
        rr, scx = await call(c, "kit_export", {"spec_id": sp["id"], "format": "md", "session_id": sid, "path": str(res["md"]), "write": True})
        assert rr.is_error and "already exists" in scx["message"]
        # download content for clients without a folder
        rr, scx = await call(c, "kit_export", {"spec_id": sp["id"], "format": "docx", "session_id": sid, "content": True})
        assert base64.b64decode(scx["content_b64"])[:2] == b"PK"
        return sp, res

    sp, res = _run(_session(go))
    from stata_apps.kit import layout

    lay = layout.layout(sp, {"mode": "paper", "table_number": "3"}, "en")
    # Word: one real table, cell text = layout, exactly the three rules, no vertical rules, fonts
    d = docx.Document(str(res["docx"]))
    assert len(d.tables) == 1
    t = d.tables[0]
    assert len(t.rows) == len(lay["head"]) + len(lay["body"]) and len(t.columns) == lay["ncols"]
    for bi, brow in enumerate(lay["body"]):
        assert [c.text for c in t.rows[len(lay["head"]) + bi].cells] == [c["t"] for c in brow["cells"]]
    assert d.paragraphs[0].text == "Table 3. Regression results"
    assert any("p < 0.10" in p.text for p in d.paragraphs)
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    rules = []
    for ri, row in enumerate(t.rows):
        for ci, cell in enumerate(row.cells):
            b = cell._tc.tcPr.find(f"{ns}tcBorders") if cell._tc.tcPr is not None else None
            for e in (b if b is not None else []):
                if e.get(f"{ns}val") == "single":
                    rules.append((ri, e.tag.split("}")[1], e.get(f"{ns}sz")))
                    assert e.tag.split("}")[1] in ("top", "bottom")
    nh, last = len(lay["head"]), len(t.rows) - 1
    assert {(r, s, z) for r, s, z in rules} == {(0, "top", "12"), (nh - 1, "bottom", "6"), (last, "bottom", "12")}
    rpr = d.styles["Normal"].element.rPr
    assert rpr.rFonts.get(f"{ns}eastAsia") == "宋体" and d.styles["Normal"].font.size.pt == 10.5
    # Excel: numbers are numbers with bracket / star formats; data sheet with full precision
    wb = openpyxl.load_workbook(res["xlsx"])
    ws = wb["table"]
    vals = [c for row in ws.iter_rows() for c in row if isinstance(c.value, float)]
    b1 = sp["rows"][0]["est"]["m1"]
    near = lambda a, b: abs(a - b) <= 1e-15 * max(1.0, abs(b))  # noqa: E731  (XlsxWriter writes 16 significant digits)
    hit = [c for c in vals if near(c.value, b1["b"])]
    assert hit and '"***"' in hit[0].number_format
    assert any(near(c.value, b1["se"]) and c.number_format.startswith('"("') for c in vals)
    assert hit[0].border.bottom.style is None
    data = list(wb["data"].iter_rows(values_only=True))
    assert data[0][:5] == ("model", "estimates", "cmd", "eq", "term") and any(isinstance(r[6], float) and near(r[6], b1["b"]) for r in data[1:])
    # LaTeX booktabs, Markdown, CSV
    tex = res["tex"].read_text(encoding="utf-8")
    assert tex.count("\\toprule") == 1 and tex.count("\\bottomrule") == 1 and "\\sym{***}" in tex and "|" not in tex.split("tabular}")[1][:20]
    md = res["md"].read_text(encoding="utf-8")
    assert "| Treat × Post |" in md
    import csv as _csv

    rows = list(_csv.DictReader(io.StringIO(res["csv"].read_text(encoding="utf-8-sig"))))
    r0 = next(r for r in rows if r["model"] == "m1" and r["term"] == "treat_post")
    assert float(r0["b"]) == b1["b"] and float(r0["p"]) == b1["p"]

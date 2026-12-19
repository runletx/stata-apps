"""Files from a TableLayout: Word (.docx), Excel (.xlsx), LaTeX (booktabs), Markdown, CSV.

All writers take the layout made by :func:`.layout.layout` from the stored spec and the user's view, so the
file says exactly what the panel shows (names, order, decimals, stars, brackets).

* Word: python-docx. A real, editable Word table (not an image) styled as a three-line table: only three
  horizontal rules (top of the header 1.5 pt, under the header 0.75 pt, bottom 1.5 pt) plus short rules under
  grouped column headers; no vertical rules, no shading. Times New Roman + SimSun (宋体) 10.5 pt, header row
  repeated across pages, title above, notes below. Wide tables switch the section to landscape.
* Excel: XlsxWriter. Numbers stay numbers; a number format shows the brackets and stars (``0.000"***"``,
  ``"("0.000")"``); the same three rules as cell borders; a second sheet ``data`` with the raw numbers.
* LaTeX: ``booktabs`` + ``threeparttable``; stars as ``\\sym{}``; optional ``siunitx`` S columns.
* CSV: the raw numbers in long format (UTF-8 with BOM, so Excel opens it with the right encoding).
"""

from __future__ import annotations

import csv
import io
from typing import Any

from .layout import MINUS, plain, to_markdown

FONT_LATIN = "Times New Roman"
FONT_EAST_ASIA = "宋体"
FONT_PT = 10.5
NOTE_PT = 9
RULE_THICK = 12  # eighths of a point: 1.5 pt
RULE_THIN = 6    # 0.75 pt
RULE_CMID = 4    # 0.5 pt


# --------------------------------------------------------------------------------- Word ----
def _expand(row: list[dict]) -> list[tuple[dict, int]]:
    out, c = [], 0
    for cell in row:
        out.append((cell, c))
        c += cell.get("span", 1)
    return out


def _set_borders(cell, **edges: int | None) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tcPr = cell._tc.get_or_add_tcPr()
    b = tcPr.find(qn("w:tcBorders"))
    if b is None:
        b = OxmlElement("w:tcBorders")
        tcPr.append(b)
    for edge in ("top", "left", "bottom", "right"):
        sz = edges.get(edge, "keep")
        if sz == "keep":
            continue
        el = b.find(qn(f"w:{edge}"))
        if el is None:
            el = OxmlElement(f"w:{edge}")
            b.append(el)
        if sz:
            el.set(qn("w:val"), "single")
            el.set(qn("w:sz"), str(sz))
            el.set(qn("w:space"), "0")
            el.set(qn("w:color"), "000000")
        else:
            el.set(qn("w:val"), "nil")


def _fonts(run, size: float, *, bold: bool = False, italic: bool = False) -> None:
    from docx.oxml.ns import qn
    from docx.shared import Pt

    run.font.name = FONT_LATIN
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    rfonts.set(qn("w:eastAsia"), FONT_EAST_ASIA)
    rfonts.set(qn("w:ascii"), FONT_LATIN)
    rfonts.set(qn("w:hAnsi"), FONT_LATIN)


def _para(p, text: str, size: float, align: str, *, bold=False, italic=False) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    p.alignment = {"l": WD_ALIGN_PARAGRAPH.LEFT, "c": WD_ALIGN_PARAGRAPH.CENTER,
                   "r": WD_ALIGN_PARAGRAPH.RIGHT}[align]
    pf = p.paragraph_format
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.line_spacing = 1.0
    if text:
        _fonts(p.add_run(text), size, bold=bold, italic=italic)


def to_docx(lay: dict) -> bytes:
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = FONT_LATIN
    st.font.size = Pt(FONT_PT)
    st.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), FONT_EAST_ASIA)
    ncols = lay["ncols"]
    if ncols > 8:
        sec = doc.sections[0]
        sec.orientation = WD_ORIENT.LANDSCAPE
        sec.page_width, sec.page_height = sec.page_height, sec.page_width
    if lay.get("caption"):
        p = doc.paragraphs[0] if doc.paragraphs else doc.add_paragraph()
        _para(p, lay["caption"], FONT_PT, "c", bold=True)
        p.paragraph_format.space_after = Pt(6)
        p.paragraph_format.keep_with_next = True
    nh, nb = len(lay["head"]), len(lay["body"])
    table = doc.add_table(rows=nh + nb, cols=ncols)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    tblPr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "nil")
        borders.append(el)
    tblPr.append(borders)
    for r in range(nh):  # header rows repeat on every page
        trPr = table.rows[r]._tr.get_or_add_trPr()
        h = OxmlElement("w:tblHeader")
        trPr.append(h)
    for ri, hrow in enumerate(lay["head"]):
        for cell, c in _expand(hrow):
            span = cell.get("span", 1)
            tc = table.cell(ri, c)
            if span > 1:
                tc = tc.merge(table.cell(ri, c + span - 1))
            _para(tc.paragraphs[0], cell["t"], FONT_PT, cell.get("a", "c"))
    for bi, brow in enumerate(lay["body"]):
        ri = nh + bi
        for c, cell in enumerate(brow["cells"]):
            _para(table.cell(ri, c).paragraphs[0], cell["t"], FONT_PT, cell.get("a", "c"),
                  italic=brow["kind"] == "group" and c == 0)
    # the three rules (+ short rules under grouped headers)
    for c in range(ncols):
        _set_borders(table.cell(0, c), top=RULE_THICK)
        _set_borders(table.cell(nh - 1, c), bottom=RULE_THIN)
        _set_borders(table.cell(nh + nb - 1, c), bottom=RULE_THICK)
    for cm in lay.get("cmid") or []:
        if cm["r"] < nh - 1:
            for c in range(cm["c0"], cm["c1"] + 1):
                _set_borders(table.cell(cm["r"], c), bottom=RULE_CMID)
    for n in lay.get("notes") or []:
        p = doc.add_paragraph()
        _para(p, n, NOTE_PT, "l")
    if lay.get("notes"):
        doc.paragraphs[-len(lay["notes"])].paragraph_format.space_before = Pt(4)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# -------------------------------------------------------------------------------- Excel ----
def _numfmt(x: dict) -> str:
    d = int(x.get("d", 0))
    core = ("#,##0" if d == 0 and not x.get("pre") else "0") + (("." + "0" * d) if d > 0 else "")
    pre = x.get("pre") or ""
    suf = x.get("suf") or ""
    q = lambda s: ('"' + s.replace('"', "") + '"') if s else ""  # noqa: E731
    return f"{q(pre)}{core}{q(suf)}"


def to_xlsx(lay: dict, data_rows: list[dict] | None = None) -> bytes:
    import xlsxwriter

    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    ws = wb.add_worksheet("table")
    base = {"font_name": FONT_LATIN, "font_size": FONT_PT, "valign": "vcenter"}
    cache: dict[tuple, Any] = {}

    def fmt(align: str, *, top=0, bottom=0, num: str | None = None, bold=False, italic=False, size=None, wrap=False):
        key = (align, top, bottom, num, bold, italic, size, wrap)
        if key not in cache:
            d = {**base, "align": {"l": "left", "c": "center", "r": "right"}[align]}
            if top:
                d["top"] = top
            if bottom:
                d["bottom"] = bottom
            if num:
                d["num_format"] = num
            if bold:
                d["bold"] = True
            if italic:
                d["italic"] = True
            if size:
                d["font_size"] = size
            if wrap:
                d["text_wrap"] = True
            cache[key] = wb.add_format(d)
        return cache[key]

    ncols = lay["ncols"]
    row = 0
    if lay.get("caption"):
        ws.merge_range(row, 0, row, ncols - 1, lay["caption"], fmt("c", bold=True))
        row += 2
    nh, nb = len(lay["head"]), len(lay["body"])
    cmid = {(cm["r"], c) for cm in lay.get("cmid") or [] for c in range(cm["c0"], cm["c1"] + 1)}
    widths = [6] * ncols
    for ri, hrow in enumerate(lay["head"]):
        for cell, c in _expand(hrow):
            span = cell.get("span", 1)
            top = 2 if ri == 0 else 0
            bottom = 1 if ri == nh - 1 or (ri, c) in cmid else 0
            f = fmt(cell.get("a", "c"), top=top, bottom=bottom)
            if span > 1:
                ws.merge_range(row + ri, c, row + ri, c + span - 1, cell["t"], f)
            else:
                ws.write_string(row + ri, c, cell["t"], f)
                widths[c] = max(widths[c], len(cell["t"]) + 2)
            if span > 1 and ri == 0:
                pass
        # empty cells of a header row still carry the rules
        covered = {c + k for cell, c in _expand(hrow) for k in range(cell.get("span", 1))}
        for c in range(ncols):
            if c not in covered:
                ws.write_blank(row + ri, c, None, fmt("c", top=2 if ri == 0 else 0, bottom=1 if ri == nh - 1 else 0))
    row += nh
    for bi, brow in enumerate(lay["body"]):
        last = bi == nb - 1
        for c, cell in enumerate(brow["cells"]):
            a = cell.get("a", "c")
            x = cell.get("x")
            italic = brow["kind"] == "group" and c == 0
            if x is not None and x.get("v") is not None:
                ws.write_number(row + bi, c, float(x["v"]), fmt(a, bottom=2 if last else 0, num=_numfmt(x)))
            elif cell["t"]:
                ws.write_string(row + bi, c, plain(cell["t"]), fmt(a, bottom=2 if last else 0, italic=italic))
            else:
                ws.write_blank(row + bi, c, None, fmt(a, bottom=2 if last else 0))
            widths[c] = max(widths[c], len(cell["t"]) + 2)
    row += nb
    notes = lay.get("notes") or []
    for i, n in enumerate(notes):
        ws.merge_range(row + 1 + i, 0, row + 1 + i, ncols - 1, plain(n), fmt("l", size=NOTE_PT))
    for c, w in enumerate(widths):
        ws.set_column(c, c, min(max(w, 8), 60 if c == 0 else 22))
    ws.hide_gridlines(2)
    if data_rows:
        ds = wb.add_worksheet("data")
        cols = list(data_rows[0].keys())
        for c, k in enumerate(cols):
            ds.write_string(0, c, k)
        for r, d in enumerate(data_rows, start=1):
            for c, k in enumerate(cols):
                v = d.get(k)
                if isinstance(v, bool):
                    ds.write_boolean(r, c, v)
                elif isinstance(v, (int, float)):
                    ds.write_number(r, c, float(v))
                elif v is not None:
                    ds.write_string(r, c, str(v))
    wb.close()
    return buf.getvalue()


# -------------------------------------------------------------------------------- LaTeX ----
_TEX = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{",
        "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}


def tex_escape(s: str) -> str:
    return "".join(_TEX.get(ch, ch) for ch in s)


def _tex_cell(t: str) -> str:
    """Escape, typeset negative numbers with a math minus and stars with \\sym{}."""
    import re

    m = re.fullmatch(r"([(\[]?)(−?)([\d,.]+)([)\]]?)(\**)", t)
    if m:
        pre, neg, num, post, stars = m.groups()
        out = f"{pre}{'$-$' if neg else ''}{num}{post}"
        return out + (f"\\sym{{{stars}}}" if stars else "")
    m = re.fullmatch(r"\[(−?[\d.]+), (−?[\d.]+)\]", t)
    if m:
        return "[" + ", ".join(x.replace(MINUS, "$-$") for x in m.groups()) + "]"
    return tex_escape(t.replace(MINUS, "-"))


def to_latex(lay: dict, *, siunitx: bool = False) -> str:
    n = lay["ncols"]
    body_cols = "".join({"l": "l", "c": "c", "r": "r"}[a] for a in lay["align"][1:])
    if siunitx:
        body_cols = "".join("S[table-format=-1.3, input-symbols=()]" for _ in lay["align"][1:])
    out = ["% stata-apps Table Kit (numbers computed by Stata). Needs in the preamble:",
           "%   \\usepackage{booktabs}  \\usepackage{threeparttable}" + ("  \\usepackage{siunitx}" if siunitx else ""),
           "%   \\newcommand{\\sym}[1]{\\ensuremath{^{#1}}}",
           "%   Chinese text needs ctex / xeCJK (XeLaTeX).",
           "\\begin{table}[htbp]\\centering", "\\begin{threeparttable}"]
    if lay.get("caption"):
        out.append(f"\\caption{{{tex_escape(plain(lay['caption']))}}}")
    out.append(f"\\begin{{tabular}}{{{lay['align'][0]}{body_cols}}}")
    out.append("\\toprule")

    def wrap(t: str, numeric: bool) -> str:
        return f"{{{t}}}" if siunitx and not numeric else t

    for ri, hrow in enumerate(lay["head"]):
        cells = []
        for cell, _c in _expand(hrow):
            span = cell.get("span", 1)
            t = tex_escape(plain(cell["t"]))
            cells.append(f"\\multicolumn{{{span}}}{{c}}{{{t}}}" if span > 1 else wrap(t, False))
        out.append(" & ".join(cells) + " \\\\")
        rules = [cm for cm in lay.get("cmid") or [] if cm["r"] == ri]
        if rules:
            out.append(" ".join(f"\\cmidrule(lr){{{cm['c0'] + 1}-{cm['c1'] + 1}}}" for cm in rules))
    out.append("\\midrule")
    for brow in lay["body"]:
        if brow.get("sep"):
            out.append("\\addlinespace")
        if brow["kind"] == "group":
            out.append(f"\\multicolumn{{{n}}}{{l}}{{\\textit{{{tex_escape(plain(brow['cells'][0]['t']))}}}}} \\\\")
            continue
        cells = [tex_escape(plain(brow["cells"][0]["t"]))]
        for cell in brow["cells"][1:]:
            x = cell.get("x")
            if siunitx and x is not None and not x.get("suf") and not x.get("pre"):
                cells.append(plain(cell["t"]).replace(",", ""))  # a bare number: let S align it
            else:
                cells.append(wrap(_tex_cell(cell["t"]) if cell["t"] else "", False))
        out.append(" & ".join(cells) + " \\\\")
    out.append("\\bottomrule")
    out.append("\\end{tabular}")
    if lay.get("notes"):
        out.append("\\begin{tablenotes}[flushleft]\\footnotesize")
        out += [f"\\item {tex_escape(plain(x))}" for x in lay["notes"]]
        out.append("\\end{tablenotes}")
    out += ["\\end{threeparttable}", "\\end{table}", ""]
    return "\n".join(out)


# ---------------------------------------------------------------------------- Markdown ----
def to_md(lay: dict) -> str:
    return to_markdown(lay)


# ---------------------------------------------------------------------------------- CSV ----
def data_rows(spec: dict) -> list[dict]:
    """Raw numbers in long format (the CSV export and the Excel ``data`` sheet)."""
    out: list[dict] = []
    if spec["kind"] == "table.grid":
        for r in spec["rows"]:
            for col in spec["columns"]:
                out.append({"variable": r["key"], "label": r["label"]["en"], "group": col.get("group") or "",
                            "statistic": col["stat"], "value": r["cells"].get(col["key"])})
    elif spec["kind"] == "table.matrix":
        for i, a in enumerate(spec["vars"]):
            for j, b in enumerate(spec["vars"]):
                c = spec["cells"][i][j]
                out.append({"row": a["key"], "col": b["key"], "r": c.get("v"), "p": c.get("p"), "n": c.get("n"),
                            "method": spec["method"], "sample": spec["sample"], "correction": spec["correction"]})
    else:
        mods = {m["key"]: m for m in spec["models"]}
        for r in spec["rows"]:
            for mk, e in r["est"].items():
                if not e:
                    continue
                m = mods[mk]
                out.append({"model": mk, "estimates": m["estimates_name"], "cmd": m["cmd"], "eq": r["eq"],
                            "term": r["term"], "label": r["label"]["en"], "b": e.get("b"), "se": e.get("se"),
                            "stat": e.get("stat"), "p": e.get("p"), "ll": e.get("ll"), "ul": e.get("ul"),
                            "df": e.get("df"), "dist": e.get("dist"), "omitted": e.get("omitted") or "",
                            "inference": e.get("source"), "N": m.get("N")})
        for s in spec.get("stats") or []:
            for mk, v in s["values"].items():
                if v is not None:
                    out.append({"model": mk, "estimates": mods[mk]["estimates_name"], "cmd": mods[mk]["cmd"],
                                "eq": "", "term": s["key"], "label": s["label"]["en"], "b": v, "se": None,
                                "stat": None, "p": None, "ll": None, "ul": None, "df": None, "dist": "",
                                "omitted": "", "inference": "e()", "N": mods[mk].get("N")})
    return out


def to_csv(spec: dict) -> str:
    rows = data_rows(spec)
    buf = io.StringIO()
    if rows:
        w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()), lineterminator="\r\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if v is None else (repr(v) if isinstance(v, float) else v)) for k, v in r.items()})
    return "﻿" + buf.getvalue()

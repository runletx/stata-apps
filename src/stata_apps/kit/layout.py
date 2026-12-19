"""Formatting engine: ``layout(spec, view, lang) -> TableLayout`` (pure, no Stata).

Twin of ``frontend/src/kit/layout.ts``: the panel formats with the TypeScript copy, every export (Word, Excel,
LaTeX, Markdown, CSV, the text reply) with this one; both must produce identical layouts for the golden cases
in ``tests/golden/kit_layout.json`` (checked by tests/test_kit_layout.py and kit/layout.test.ts).

Rules shared by both copies:
* rounding is done on the shortest decimal representation of the double (``repr`` / ``String``), half away from
  zero; a value that rounds to zero has no sign; negatives use the true minus sign U+2212 (exports to CSV /
  LaTeX / Excel use ``-``);
* stars: ``p < threshold`` (strict); p = 0.05 with thresholds .10/.05/.01 gets one star;
* integers (N) get thousands separators; decimals do not.

TableLayout = {kind, title, subtitle, caption, ncols, align, head, cmid, body, notes, warnings}. A body row is
``{key, kind, cells, focus, sep}``; a cell ``{t, a, x?, h?, tip?}`` where ``x`` describes the number for Excel
(``{v, d, pre, suf}``) and ``h`` is the heat value of a matrix cell.
"""

from __future__ import annotations

import copy
import re
from typing import Any

MINUS = "−"
DASH = "—"

DEFAULT_VIEW: dict[str, Any] = {
    "mode": "browse", "decimals": 3,
    "stars": {"on": True, "thresholds": [0.1, 0.05, 0.01], "symbols": ["*", "**", "***"]},
    "paren": "se", "order": None, "rename": {}, "hidden": [], "triangle": "lower", "matrix_view": "table",
    "audit_note": False, "show_p": False, "show_n": False, "focus_row": None, "table_number": None, "eform": None, "stats": None,
    "collapse_fe": True, "show_omitted": False, "col_head": "names",
}

L = {
    "en": {"variables": "Variables", "variable": "Variable", "yes": "Yes", "no": "No", "dep": "Dependent variable",
           "se": "{d} in parentheses.", "t": "t statistics in parentheses.", "z": "z statistics in parentheses.",
           "tz": "t / z statistics in parentheses.", "p": "p-values in parentheses.",
           "ci": "{l}% confidence intervals in brackets.", "stars": "{s}.", "table": "Table {n}. {t}",
           "col": "Column ({i}): {d}", "eform": "Exponentiated coefficients ({k}).", "pn": "p-values in parentheses",
           "nn": "N in brackets", "and": "; "},
    "zh": {"variables": "变量", "variable": "变量", "yes": "是", "no": "否", "dep": "被解释变量",
           "se": "括号内为{d}。", "t": "括号内为 t 统计量。", "z": "括号内为 z 统计量。", "tz": "括号内为 t / z 统计量。",
           "p": "括号内为 p 值。", "ci": "方括号内为 {l}% 置信区间。", "stars": "{s}。", "table": "表 {n} {t}",
           "col": "第 ({i}) 列：{d}", "eform": "系数为指数形式（{k}）。", "pn": "圆括号内为 p 值",
           "nn": "方括号内为观测数", "and": "；"},
}


# --------------------------------------------------------------------------- numbers ----
def _digits(v: float) -> tuple[bool, str, int]:
    """Shortest round-trip decimal of v as (negative, digit string, exponent): v = 0.d1d2... * 10**exp."""
    s = repr(float(v)).lower()
    neg = s.startswith("-")
    if neg:
        s = s[1:]
    exp = 0
    if "e" in s:
        s, e = s.split("e")
        exp = int(e)
    if "." in s:
        ip, fp = s.split(".")
    else:
        ip, fp = s, ""
    digits = (ip + fp).lstrip("0")
    lead = len(ip + fp) - len((ip + fp).lstrip("0"))
    point = len(ip) - lead + exp  # position of the decimal point relative to the first significant digit
    if not digits:
        return neg, "0", 1
    return neg, digits.rstrip("0") or "0", point


def round_str(v: float, d: int) -> str:
    """|v| rounded to d decimals (half away from zero) as a plain digit string; sign handled by the caller."""
    neg, digits, point = _digits(v)
    if digits == "0":
        return "0" + ("." + "0" * d if d > 0 else "")
    # integer of all digits up to d decimals: digits shifted so that the decimal point is after (point + d)
    keep = point + d
    if keep < 0:
        n = 0
    else:
        head = digits[:keep] if keep <= len(digits) else digits + "0" * (keep - len(digits))
        nxt = digits[keep] if keep < len(digits) else "0"
        n = int(head or "0") + (1 if nxt >= "5" else 0)
    s = str(n).rjust(d + 1, "0")
    return (s[:-d] + "." + s[-d:]) if d > 0 else s


def fmt_num(v: float | None, d: int, *, group: bool = False) -> str:
    if v is None:
        return ""
    s = round_str(v, d)
    if group:
        ip, _, fp = s.partition(".")
        ip = re.sub(r"(?<=\d)(?=(\d{3})+$)", ",", ip)
        s = ip + ("." + fp if fp else "")
    zero = not any(ch in "123456789" for ch in s)
    return (MINUS + s) if (v < 0 and not zero) else s


def stars_of(p: float | None, st: dict) -> str:
    if p is None or not st.get("on"):
        return ""
    th = sorted(st.get("thresholds") or [], reverse=True)
    sy = st.get("symbols") or ["*", "**", "***"]
    n = sum(1 for t in th if p < t)
    return sy[min(n, len(sy)) - 1] if n else ""


def stars_note(st: dict, lang: str) -> str | None:
    if not st.get("on"):
        return None
    th = sorted(st.get("thresholds") or [], reverse=True)
    sy = st.get("symbols") or ["*", "**", "***"]
    parts = [f"{sy[min(i, len(sy) - 1)]} p < {_thr(t)}" for i, t in enumerate(th)]
    return L[lang]["stars"].format(s=", ".join(parts))


def _thr(t: float) -> str:
    s = f"{t:.3f}".rstrip("0")
    return s + "0" if s.endswith(".") or len(s.split(".")[1]) < 2 else s


def pick(o: dict | None, lang: str) -> str:
    if not o:
        return ""
    return (o.get(lang) or o.get("en") or o.get("zh") or "") if isinstance(o, dict) else str(o)


def merge_view(kind: str, view: dict | None) -> dict:
    v = copy.deepcopy(DEFAULT_VIEW)
    if kind == "table.matrix":
        v["stars"]["on"] = False
    for k, val in (view or {}).items():
        if k == "stars" and isinstance(val, dict):
            v["stars"].update({kk: vv for kk, vv in val.items() if vv is not None})
        elif k in v and val is not None:
            v[k] = val
    d = v["decimals"]
    v["decimals"] = max(0, min(6, int(d))) if isinstance(d, (int, float)) else 3
    return v


def _cell(t: str, a: str = "c", **kw) -> dict:
    c = {"t": t, "a": a}
    c.update({k: val for k, val in kw.items() if val is not None})
    return c


def _xnum(v: float | None, d: int, pre: str = "", suf: str = "") -> dict | None:
    return None if v is None else {"v": v, "d": d, "pre": pre, "suf": suf}


def _ordered(keys: list[str], view: dict) -> list[str]:
    order = view.get("order") or []
    hidden = set(view.get("hidden") or [])
    first = [k for k in order if k in keys]
    rest = [k for k in keys if k not in first]
    return [k for k in first + rest if k not in hidden]


def _label(key: str, lab: dict | None, view: dict, lang: str) -> str:
    rn = (view.get("rename") or {}).get(key)
    return rn if rn else pick(lab, lang)


def _caption(spec: dict, view: dict, lang: str) -> str | None:
    title = pick(spec.get("title"), lang)
    n = view.get("table_number")
    if view["mode"] == "paper" and n:
        return L[lang]["table"].format(n=n, t=title)
    return title or None


# ------------------------------------------------------------------------------ grid ----
def layout_grid(spec: dict, view: dict, lang: str) -> dict:
    d = view["decimals"]
    cols = spec["columns"]
    groups = spec.get("col_groups") or []
    head, cmid = [], []
    if groups:
        row = [_cell("", "l")]
        c = 1
        for g in groups:
            n = sum(1 for col in cols if col.get("group") == g["key"])
            row.append(_cell(pick(g["label"], lang), "c", span=n))
            cmid.append({"r": 0, "c0": c, "c1": c + n - 1})
            c += n
        head.append(row)
    head.append([_cell(L[lang]["variable"], "l")] + [_cell(pick(col["label"], lang), "r") for col in cols])
    rows_by = {r["key"]: r for r in spec["rows"]}
    body = []
    for key in _ordered([r["key"] for r in spec["rows"]], view):
        r = rows_by[key]
        cells = [_cell(_label(key, r["label"], view, lang), "l")]
        for col in cols:
            v = r["cells"].get(col["key"])
            if col["fmt"] == "int":
                cells.append(_cell(fmt_num(v, 0, group=True) if v is not None else DASH, "r", x=_xnum(v, 0)))
            else:
                cells.append(_cell(fmt_num(v, d) if v is not None else DASH, "r", x=_xnum(v, d)))
        body.append({"key": key, "kind": "data", "cells": cells, "focus": key == view.get("focus_row"), "sep": False})
    notes = [pick(n, lang) for n in spec.get("notes") or []]
    return _finish(spec, view, lang, head, cmid, body, notes, ["l"] + ["r"] * len(cols))


# ---------------------------------------------------------------------------- matrix ----
def layout_matrix(spec: dict, view: dict, lang: str) -> dict:
    d = view["decimals"]
    st = view["stars"]
    keys = _ordered([v["key"] for v in spec["vars"]], view)
    idx = {v["key"]: i for i, v in enumerate(spec["vars"])}
    labs = {v["key"]: v["label"] for v in spec["vars"]}
    tri = view.get("triangle") or "lower"
    k = len(keys)
    if view.get("col_head") == "numbers":
        head = [[_cell("", "l")] + [_cell(f"({j + 1})", "c") for j in range(k)]]
    else:
        head = [[_cell("", "l")] + [_cell(_label(kk, labs[kk], view, lang), "c") for kk in keys]]
    body = []
    for i, ki in enumerate(keys):
        row = [_cell(f"{i + 1}. {_label(ki, labs[ki], view, lang)}", "l")]
        prow = [_cell("", "l")]
        nrow = [_cell("", "l")]
        for j, kj in enumerate(keys):
            blank = (tri == "lower" and j > i) or (tri == "upper" and j < i)
            c = spec["cells"][idx[ki]][idx[kj]]
            if blank:
                row.append(_cell("", "c"))
                prow.append(_cell("", "c"))
                nrow.append(_cell("", "c"))
                continue
            v, p, n = c.get("v"), c.get("p"), c.get("n")
            s = stars_of(p, st) if i != j else ""
            row.append(_cell((fmt_num(v, d) if v is not None else DASH) + s, "c", x=_xnum(v, d, suf=s), h=v))
            prow.append(_cell(f"({fmt_num(p, d)})" if (p is not None and i != j) else "", "c",
                              x=_xnum(p, d, "(", ")") if (p is not None and i != j) else None))
            nrow.append(_cell(f"[{fmt_num(n, 0, group=True)}]" if n is not None else "", "c",
                              x=_xnum(n, 0, "[", "]")))
        body.append({"key": ki, "kind": "matrix", "cells": row, "focus": False, "sep": False})
        if view.get("show_p"):
            body.append({"key": ki + "#p", "kind": "matrix_p", "cells": prow, "focus": False, "sep": False})
        if view.get("show_n"):
            body.append({"key": ki + "#n", "kind": "matrix_n", "cells": nrow, "focus": False, "sep": False})
    notes = [pick(n, lang) for n in spec.get("notes") or []]
    extra = []
    if view.get("show_p"):
        extra.append(L[lang]["pn"])
    if view.get("show_n"):
        extra.append(L[lang]["nn"])
    if extra:
        notes.append(L[lang]["and"].join(extra) + ("." if lang == "en" else "。"))
    sn = stars_note(st, lang)
    if sn:
        notes.append(sn)
    return _finish(spec, view, lang, head, [], body, notes, ["l"] + ["c"] * k)


# ---------------------------------------------------------------------------- models ----
def eform_on(m: dict, view: dict) -> bool:
    """Exponentiated display for model m: only when the command has one (OR / IRR / RRR / HR); default = how the
    user ran it (``logit, or``, ``logistic``); the view can switch all of them on or off."""
    if not m.get("eform"):
        return False
    ev = view.get("eform")
    return bool(m.get("eform_default")) if ev is None else bool(ev)


def _est_vals(e: dict, eform: bool) -> tuple:
    if eform and e.get("eb") is not None:
        return e["eb"], e.get("ese"), e.get("ell"), e.get("eul")
    return e.get("b"), e.get("se"), e.get("ll"), e.get("ul")


def layout_models(spec: dict, view: dict, lang: str) -> dict:
    d = view["decimals"]
    st = view["stars"]
    paren = view.get("paren") or "se"
    models = spec["models"]
    k = len(models)
    ef = {m["key"]: eform_on(m, view) for m in models}
    head, cmid = [], []
    groups = spec.get("col_groups") or []
    if groups:
        row = [_cell("", "l")]
        c = 1
        for g in groups:
            n = sum(1 for m in models if m.get("group") == g["key"])
            if n:
                row.append(_cell(pick(g["label"], lang), "c", span=n))
                cmid.append({"r": len(head), "c0": c, "c1": c + n - 1})
                c += n
        head.append(row)
    head.append([_cell(L[lang]["variables"], "l")] + [_cell(f"({i + 1})", "c") for i in range(k)])
    head.append([_cell("", "l")] + [_cell(_label(m["key"], m["label"], view, lang), "c") for m in models])
    if not spec.get("subtitle"):
        head.append([_cell(L[lang]["dep"], "l")] + [_cell(pick(m["depvar"]["label"], lang), "c") for m in models])
    rows_by = {r["key"]: r for r in spec["rows"]}
    visible = []
    for r in spec["rows"]:
        ests = [r["est"].get(m["key"]) for m in models]
        present = [e for e in ests if e]
        if not view.get("show_omitted") and present and all(e.get("omitted") for e in present):
            continue
        if view.get("collapse_fe", True) and r.get("fe_of"):
            continue
        visible.append(r["key"])
    body = []
    eq_labels = spec.get("eq_labels") or {}
    focus_key = view.get("focus_row") if view.get("focus_row") is not None else _first_coef(spec)
    cur_eq = None
    for key in _ordered(visible, view):
        r = rows_by[key]
        if r["eq"] != cur_eq and r["eq"]:
            body.append({"key": "eq:" + r["eq"], "kind": "group",
                         "cells": [_cell(pick(eq_labels.get(r["eq"]), lang) or r["eq"], "l")] + [_cell("", "c")] * k,
                         "focus": False, "sep": False})
        cur_eq = r["eq"]
        cells = [_cell(_label(key, r["label"], view, lang), "l")]
        pcells = [_cell("", "l")]
        for m in models:
            e = r["est"].get(m["key"])
            if not e:
                cells.append(_cell(DASH, "c"))
                pcells.append(_cell("", "c"))
                continue
            if e.get("omitted"):
                cells.append(_cell(DASH, "c", tip=e["omitted"]))
                pcells.append(_cell("", "c"))
                continue
            b, se, ll, ul = _est_vals(e, ef[m["key"]])
            s = stars_of(e.get("p"), st)
            cells.append(_cell(fmt_num(b, d) + s, "c", x=_xnum(b, d, suf=s)))
            if paren == "se":
                pcells.append(_cell(f"({fmt_num(se, d)})" if se is not None else "", "c", x=_xnum(se, d, "(", ")")))
            elif paren == "t":
                pcells.append(_cell(f"({fmt_num(e.get('stat'), d)})" if e.get("stat") is not None else "", "c",
                                    x=_xnum(e.get("stat"), d, "(", ")")))
            elif paren == "p":
                pcells.append(_cell(f"({fmt_num(e.get('p'), d)})" if e.get("p") is not None else "", "c",
                                    x=_xnum(e.get("p"), d, "(", ")")))
            elif paren == "ci":
                pcells.append(_cell(f"[{fmt_num(ll, d)}, {fmt_num(ul, d)}]" if ll is not None else "", "c"))
        focus = key == focus_key
        body.append({"key": key, "kind": "coef", "cells": cells, "focus": focus, "sep": False})
        if paren != "none":
            body.append({"key": key + "#paren", "kind": "paren", "cells": pcells, "focus": focus, "sep": False})
    first = True
    for ind in spec.get("indicators") or []:
        if ind["key"] in set(view.get("hidden") or []):
            continue
        if ind.get("source") == "factor" and not view.get("collapse_fe", True):
            continue
        cells = [_cell(_label(ind["key"], ind["label"], view, lang), "l")]
        for m in models:
            v = ind["values"].get(m["key"])
            cells.append(_cell("" if v is None else (L[lang]["yes"] if v else L[lang]["no"]), "c"))
        body.append({"key": ind["key"], "kind": "indicator", "cells": cells, "focus": False, "sep": first})
        first = False
    show = view.get("stats")
    if show is None:
        show = spec.get("default_stats") or ["N"]
    stats_by = {s["stat"]: s for s in spec.get("stats") or []}
    first_stat = True
    for sk in show:
        s = stats_by.get(sk)
        if not s:
            continue
        cells = [_cell(_label(s["key"], s["label"], view, lang), "l")]
        for m in models:
            v = s["values"].get(m["key"])
            if s["fmt"] == "int":
                cells.append(_cell(fmt_num(v, 0, group=True), "c", x=_xnum(v, 0)))
            else:
                cells.append(_cell(fmt_num(v, d), "c", x=_xnum(v, d)))
        body.append({"key": s["key"], "kind": "stat", "cells": cells, "focus": False, "sep": first_stat})
        first_stat = False
    notes = _model_notes(spec, view, lang, paren, ef)
    if view.get("audit_note"):
        n = (spec.get("sample_check") or {}).get("common")
        n = "—" if n is None else n
        counts = " / ".join(_g(m["vce"]["n_clust"]) if m["vce"].get("n_clust") is not None else "—"
                            for m in spec["models"])
        notes.append(f"共同 N = {n}，各列聚类数 = {counts}。" + spec["sample_check"].get("audit", {}).get("zh", "无法核对估计时的数据版本。") if lang == "zh" else
                     f"Common N = {n}. Clusters by column = {counts}." + " " + spec["sample_check"].get("audit", {}).get("en", "Data at estimation time unverified."))
    return _finish(spec, view, lang, head, cmid, body, notes, ["l"] + ["c"] * k)


def _first_coef(spec: dict) -> str | None:
    for r in spec["rows"]:
        if r["role"] == "coef" and not r.get("fe_of") and any(e and not e.get("omitted") for e in r["est"].values()):
            return r["key"]
    return None


def _model_notes(spec: dict, view: dict, lang: str, paren: str, ef: dict) -> list[str]:
    models = spec["models"]
    out = []
    if paren == "se":
        descs = [pick(m["se_desc"], lang) for m in models]
        if len(set(descs)) == 1:
            d0 = descs[0]
            out.append(L[lang]["se"].format(d=(d0[0].upper() + d0[1:]) if lang == "en" else d0))
        else:
            parts = [L[lang]["col"].format(i=i + 1, d=dd) for i, dd in enumerate(descs)]
            sep = "; " if lang == "en" else "；"
            out.append((L[lang]["se"].format(d="Standard errors") if lang == "en" else "括号内为标准误。") + " "
                       + sep.join(parts) + ("." if lang == "en" else "。"))
    elif paren == "t":
        dist = {m["dist"] for m in models}
        out.append(L[lang]["t" if dist == {"t"} else "z" if dist == {"z"} else "tz"])
    elif paren == "p":
        out.append(L[lang]["p"])
    elif paren == "ci":
        lv = spec.get("level") or 95
        out.append(L[lang]["ci"].format(l=_g(lv)))
    if any(ef.values()):
        kinds = sorted({m["eform"] for m in models if ef.get(m["key"])})
        out.append(L[lang]["eform"].format(k=", ".join(kinds)))
    sn = stars_note(view["stars"], lang)
    if sn:
        out.append(sn)
    out += [pick(n, lang) for n in spec.get("notes") or []]
    return out


def _g(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else f"{x:g}"


# ----------------------------------------------------------------------------- shared ----
def _finish(spec, view, lang, head, cmid, body, notes, align) -> dict:
    return {"kind": spec["kind"], "title": pick(spec.get("title"), lang) or None,
            "subtitle": pick(spec.get("subtitle"), lang) or None, "caption": _caption(spec, view, lang),
            "ncols": len(align), "align": align, "head": head, "cmid": cmid, "body": body, "notes": notes,
            "warnings": [pick(w, lang) for w in spec.get("warnings") or []], "mode": view["mode"]}


def layout(spec: dict, view: dict | None = None, lang: str = "en") -> dict:
    lang = "zh" if lang == "zh" else "en"
    v = merge_view(spec["kind"], view)
    if spec["kind"] == "table.grid":
        return layout_grid(spec, v, lang)
    if spec["kind"] == "table.matrix":
        return layout_matrix(spec, v, lang)
    if spec["kind"] == "table.models":
        return layout_models(spec, v, lang)
    raise ValueError(f"not a table spec: {spec.get('kind')!r}")


def plain(text: str) -> str:
    """Display text -> file text: the true minus becomes '-' (CSV, LaTeX, Excel)."""
    return text.replace(MINUS, "-")


def to_markdown(lay: dict) -> str:
    """GitHub-flavoured Markdown table (also the text reply for clients without a panel)."""
    def esc(s: str) -> str:
        return s.replace("|", "\\|")
    rows = []
    for hr in lay["head"]:
        cells = []
        for c in hr:
            cells.append(esc(c["t"]))
            cells += [""] * (c.get("span", 1) - 1)
        rows.append(cells)
    hdr = [" ".join(x for x in col if x).strip() for col in zip(*rows)] if rows else []
    out = []
    if lay.get("caption"):
        out.append(f"**{lay['caption']}**")
        out.append("")
    if lay.get("subtitle"):
        out.append(lay["subtitle"])
        out.append("")
    al = {"l": ":---", "c": ":---:", "r": "---:"}
    out.append("| " + " | ".join(hdr) + " |")
    out.append("| " + " | ".join(al[a] for a in lay["align"]) + " |")
    for r in lay["body"]:
        cells = [esc(c["t"]) for c in r["cells"]]
        if r["kind"] == "group":
            cells[0] = f"*{cells[0]}*"
        out.append("| " + " | ".join(cells) + " |")
    if lay["notes"]:
        out.append("")
        out += [f"{n}  " for n in lay["notes"]]
    return "\n".join(out).rstrip() + "\n"

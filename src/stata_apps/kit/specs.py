"""Raw recipe results -> ResultSet and TableSpec (main process, no Stata).

Every number in a spec was computed by Stata (the recipes in :mod:`.ops`); this module only arranges them,
adds labels, notes and warnings (bilingual), and the provenance. The formatting (decimals, stars, brackets,
order, renames) is a *view* applied later by :mod:`.layout`.
"""

from __future__ import annotations

import math
import re
import uuid
from typing import Any

SPEC_VERSION = 1


def T(en: str, zh: str | None = None) -> dict:
    return {"en": en, "zh": zh if zh is not None else en}


def W(code: str, en: str, zh: str) -> dict:
    return {"code": code, "en": en, "zh": zh}


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def provenance(raw: dict, *, session_id: str | None, epoch: int | None, rule: str, n: float | None,
               n_range: list | None, source: str, commands: list[str], if_: str | None = None) -> dict:
    m = raw.get("meta") or {}
    return {"session_id": session_id, "epoch": epoch, "stata_version": m.get("stata_version"),
            "data": {"file": m.get("filename"), "datasignature": m.get("datasignature"), "changed": m.get("changed"),
                     "frame": m.get("frame"), "N": m.get("N")},
            "commands": commands, "source": source,
            "sample": {"rule": rule, "if": if_, "n": n, "n_range": n_range}}


def _label(info: dict | None, name: str) -> dict:
    lab = (info or {}).get("label") or name
    return T(lab)


# ------------------------------------------------------------------------ summary ----
STAT_LABELS = {
    "n": T("N"), "mean": T("Mean", "均值"), "sd": T("SD", "标准差"), "min": T("Min", "最小值"),
    "max": T("Max", "最大值"), "p1": T("P1"), "p5": T("P5"), "p10": T("P10"), "p25": T("P25"),
    "p50": T("Median", "中位数"), "p75": T("P75"), "p90": T("P90"), "p95": T("P95"), "p99": T("P99"),
    "sum": T("Sum", "合计"), "var": T("Variance", "方差"), "cv": T("CV", "变异系数"),
    "semean": T("SE of mean", "均值标准误"), "skewness": T("Skewness", "偏度"), "kurtosis": T("Kurtosis", "峰度"),
    "iqr": T("IQR", "四分位距"), "range": T("Range", "极差"),
}


def summary_spec(raw: dict, *, session_id, epoch) -> dict:
    vars_, stats = raw["vars"], raw["stats"]
    info = raw["var_info"]
    by = raw.get("by")
    groups = [{"key": f"g{j + 1}", "label": T(g["name"]), "values": g["values"]} for j, g in enumerate(raw["groups"])]
    blocks = groups + [{"key": "total", "label": T("Total", "合计"), "values": raw["total"]}] if by else \
        [{"key": "", "label": None, "values": raw["total"]}]
    columns, rows = [], []
    for g in blocks:
        for st in stats:
            columns.append({"key": f"{g['key']}:{st}" if by else st, "stat": st, "label": STAT_LABELS[st],
                            "fmt": "int" if st == "n" else "dec", "group": g["key"] or None})
    for vi, v in enumerate(vars_):
        cells = {}
        for g in blocks:
            for si, st in enumerate(stats):
                cells[f"{g['key']}:{st}" if by else st] = g["values"][si][vi]
        rows.append({"key": v, "var": v, "label": _label(info.get(v), v), "cells": cells})
    listwise = raw["sample"] == "listwise"
    ns = [r["cells"].get("total:n" if by else "n") for r in rows if "n" in stats]
    notes = []
    if listwise:
        notes.append(T(f"Statistics use the {_int(raw.get('n_used'))} observations with no missing value in any of "
                       "these variables (casewise).",
                       f"统计量只用所有变量都不缺失的 {_int(raw.get('n_used'))} 个观测（统一样本，casewise）。"))
    else:
        notes.append(T("Each variable uses its own non-missing observations (N column).",
                       "每个变量使用各自的非缺失观测（见 N 列）。"))
    if by:
        bl = (raw.get("by_info") or {}).get("label") or by
        notes.append(T(f"Groups by {bl}; observations with a missing {by} are not in any group but are in Total.",
                       f"按 {bl} 分组；{by} 缺失的观测不属于任何组，但计入合计。"))
    if raw.get("if_"):
        notes.append(T(f"Sample: if {raw['if_']}.", f"样本：if {raw['if_']}。"))
    n_known = [x for x in ns if x is not None]
    spec = {
        "spec_version": SPEC_VERSION, "kind": "table.grid", "id": new_id("tk"), "recipe": "summary",
        "title": T("Summary statistics", "描述性统计"), "subtitle": None, "notes": notes, "warnings": [],
        "provenance": provenance(raw, session_id=session_id, epoch=epoch,
                                 rule="listwise" if listwise else "per-variable",
                                 n=raw.get("n_used") if listwise else None,
                                 n_range=[min(n_known), max(n_known)] if n_known else None,
                                 source="tabstat", commands=raw["commands"], if_=raw.get("if_")),
        "columns": columns,
        "col_groups": [{"key": g["key"], "label": g["label"]} for g in blocks] if by else None,
        "row_groups": None, "rows": rows,
        "args": {"vars": vars_, "stats": stats, "by": by, "sample": raw["sample"], "if_": raw.get("if_")},
        "by": {"name": by, "label": (raw.get("by_info") or {}).get("label") or by} if by else None,
    }
    return spec


def _int(x) -> str:
    return "—" if x is None else f"{int(round(x)):,}"


# -------------------------------------------------------------------- correlation ----
def correlation_spec(raw: dict, *, session_id, epoch) -> dict:
    vars_ = raw["vars"]
    info = raw["var_info"]
    k = len(vars_)
    cells = [[{"v": raw["r"][i][j], "p": raw["p"][i][j] if i != j else None, "n": raw["n"][i][j]} for j in range(k)]
             for i in range(k)]
    off = [raw["n"][i][j] for i in range(k) for j in range(k) if i != j and raw["n"][i][j] is not None]
    lo, hi = (min(off), max(off)) if off else (None, None)
    pearson = raw["method"] == "pearson"
    pair = raw["sample"] == "pairwise"
    notes = [T("Pearson correlation coefficients." if pearson else "Spearman rank correlation coefficients.",
               "Pearson 相关系数。" if pearson else "Spearman 秩相关系数。")]
    if pair:
        rng = f"{_int(lo)}" if lo == hi else f"{_int(lo)}–{_int(hi)}"
        notes.append(T(f"Pairwise deletion: each pair uses its own non-missing observations (N = {rng}).",
                       f"逐对删除缺失值：每一对变量使用各自的非缺失观测（N = {rng}）。"))
    else:
        notes.append(T(f"Listwise deletion: all pairs use the same observations (N = {_int(hi)}).",
                       f"统一样本（逐行删除缺失值）：所有变量对使用同样的观测（N = {_int(hi)}）。"))
    if raw["correction"] != "none":
        nm = {"bonferroni": "Bonferroni", "sidak": "Šidák"}[raw["correction"]]
        notes.append(T(f"p-values are {nm}-adjusted for multiple comparisons.", f"p 值经过 {nm} 多重比较校正。"))
    if raw.get("if_"):
        notes.append(T(f"Sample: if {raw['if_']}.", f"样本：if {raw['if_']}。"))
    return {
        "spec_version": SPEC_VERSION, "kind": "table.matrix", "id": new_id("tk"), "recipe": "correlation",
        "title": T("Correlation matrix", "相关系数矩阵"),
        "subtitle": T(f"{'Pearson' if pearson else 'Spearman'} · {'pairwise' if pair else 'listwise'}",
                      f"{'Pearson' if pearson else 'Spearman'} · {'逐对样本' if pair else '统一样本'}"),
        "notes": notes, "warnings": [],
        "provenance": provenance(raw, session_id=session_id, epoch=epoch, rule="pairwise" if pair else "listwise",
                                 n=hi if not pair else None, n_range=[lo, hi] if lo is not None else None,
                                 source="pwcorr" if pearson else "spearman", commands=raw["commands"],
                                 if_=raw.get("if_")),
        "method": raw["method"], "sample": raw["sample"], "correction": raw["correction"],
        "vars": [{"key": v, "label": _label(info.get(v), v)} for v in vars_], "symmetric": True, "cells": cells,
        "scale": {"type": "diverging", "domain": [-1, 1]},
        "args": {"vars": vars_, "method": raw["method"], "sample": raw["sample"], "correction": raw["correction"],
                 "if_": raw.get("if_")},
    }


# --------------------------------------------------------------------- regression ----
EFORM = {"logit": "OR", "logistic": "OR", "poisson": "IRR", "nbreg": "IRR", "mlogit": "RRR", "ologit": "OR",
         "clogit": "OR", "xtlogit": "OR", "xtpoisson": "IRR", "stcox": "HR", "cloglog": "exp(b)"}
EFORM_OPT = {"OR": ("or",), "IRR": ("irr",), "RRR": ("rrr",), "HR": ("hr",), "exp(b)": ("eform",)}
STAT_DEFS = [  # key, label, fmt, e() names (first available wins)
    ("N", T("Observations", "观测数"), "int", ("N",)),
    ("r2", T("R²"), "dec", ("r2",)),
    ("r2_a", T("Adjusted R²", "调整 R²"), "dec", ("r2_a",)),
    ("r2_within", T("Within R²", "组内 R²"), "dec", ("r2_within", "r2_w")),
    ("r2_p", T("Pseudo R²", "伪 R²"), "dec", ("r2_p",)),
    ("N_clust", T("Clusters", "聚类数"), "int", ("N_clust",)),
    ("F", T("F"), "dec", ("F",)),
    ("chi2", T("χ²"), "dec", ("chi2",)),
    ("ll", T("Log likelihood", "对数似然"), "dec", ("ll",)),
    ("first_F", T("First-stage F", "第一阶段 F"), "dec", ()),
]
DEFAULT_STATS = ["N", "r2", "r2_p", "r2_within"]
FE_MIN_LEVELS = 8  # a factor variable with at least this many levels is shown as one "FE: Yes" row by default


def _rel(a, b) -> float:
    if a is None or b is None:
        return 0.0 if a is None and b is None else math.inf
    return abs(a - b) / max(1.0, abs(a), abs(b))


def _se_desc(m: dict) -> dict:
    mac = m["macros"]
    vce, cv = (mac.get("vce") or "").lower(), mac.get("clustvar") or ""
    if vce == "cluster" or cv:
        return T(f"standard errors clustered by {cv}", f"聚类到 {cv} 层面的稳健标准误")
    if vce in ("robust",) or (mac.get("vcetype") or "").lower().startswith("robust"):
        return T("robust standard errors", "稳健标准误")
    if vce == "bootstrap":
        return T("bootstrap standard errors", "自助法标准误")
    if vce == "jackknife":
        return T("jackknife standard errors", "刀切法标准误")
    return T("standard errors", "标准误")


def _main_eq(m: dict) -> str | None:
    eqs = []
    for c in m["coefs"]:
        if c["eq"] not in ("", "/") and c["eq"] not in eqs:
            eqs.append(c["eq"])
    if len(eqs) == 1:
        return eqs[0]
    dv = (m["macros"].get("depvar") or "").split()
    if eqs and dv and eqs[0] == dv[0]:
        return eqs[0]
    return None


def _term_label(term: str, m: dict) -> tuple[dict, str | None]:
    """Readable label of an e(b) term; second value = the factor variable when it is a single factor level."""
    if term == "_cons":
        return T("Constant", "常数项"), None
    parts = term.split("#")
    labs = []
    fvar = None
    for p in parts:
        op, var = p.rsplit(".", 1) if "." in p else ("", p)
        vl = m["var_labels"].get(var) or var
        lvl = "".join(ch for ch in op if ch.isdigit())
        if lvl:
            ll = m["level_labels"].get(f"{var}={lvl}")
            if ll:
                labs.append(f"{vl} = {ll}")
            elif lvl == "1":
                labs.append(vl)
            else:
                labs.append(f"{vl} = {lvl}")
            if len(parts) == 1:
                fvar = var
        else:
            labs.append(vl)
    return T(" × ".join(labs)), fvar


def _fe_names(m: dict) -> list[str]:
    mac = m["macros"]
    out: list[str] = []
    if m["cmd"] == "reghdfe":
        for a in (mac.get("extended_absvars") or mac.get("absvars") or "").split():
            out.append(re.sub(r"\bi\.", "", a).replace("#", "#"))
    elif m["cmd"] == "areg" and mac.get("absvar"):
        out.append(mac["absvar"])
    elif m["cmd"].startswith("xt") and (mac.get("model") or "") == "fe" and mac.get("ivar"):
        out.append(mac["ivar"])
    return [o for o in out if o and o != "_cons"]


def build_resultset(raw: dict) -> dict:
    """ResultSet: the coefficients of every model with Stata's inference, shared by the
    regression table now and by the coefficient plot / path diagram later."""
    models, coefs, derived = [], [], []
    for i, m in enumerate(raw["models"]):
        key = f"m{i + 1}"
        main = _main_eq(m)
        rt = m.get("rtable")
        rt_idx = {c: j for j, c in enumerate(rt["cols"])} if rt else {}
        rows = {r: j for j, r in enumerate(rt["rows"])} if rt else {}
        agree = bool(rt) and all(n in rows for n in ("b", "se", "pvalue", "ll", "ul"))
        used_rt, mismatch = False, []
        ests = []
        for c in m["coefs"]:
            full = (f"{c['eq']}:{c['term']}" if c["eq"] not in ("", "/") else
                    (f"/{c['term']}" if c["eq"] == "/" else c["term"]))
            e = {k: c[k] for k in ("b", "se", "stat", "p", "ll", "ul", "df", "dist")}
            e["omitted"] = c["omitted"]
            e["source"] = "e(b)/e(V)"
            j = rt_idx.get(full)
            if agree and j is not None:
                rb, rse = rt["values"][rows["b"]][j], rt["values"][rows["se"]][j]
                if _rel(rb, c["b"]) <= 1e-9 and (_rel(rse, c["se"]) <= 1e-9 or (not c["se"] and not rse)):
                    stat_row = rt["rows"][2] if len(rt["rows"]) > 2 else "t"
                    rp = rt["values"][rows["pvalue"]][j]
                    if c["p"] is not None and rp is not None and _rel(rp, c["p"]) > 1e-8:
                        mismatch.append(full)
                    if c["se"]:
                        e.update(p=rp, ll=rt["values"][rows["ll"]][j], ul=rt["values"][rows["ul"]][j],
                                 stat=rt["values"][2][j], dist="z" if stat_row == "z" else "t",
                                 df=rt["values"][rows["df"]][j] if "df" in rows else c["df"])
                        e["source"] = "r(table)"
                        used_rt = True
                else:
                    mismatch.append(full)
            ef = EFORM.get(m["cmd"])
            if ef and e["b"] is not None and e["se"]:
                eb = math.exp(e["b"])
                e.update(eb=eb, ese=eb * e["se"], ell=math.exp(e["ll"]) if e["ll"] is not None else None,
                         eul=math.exp(e["ul"]) if e["ul"] is not None else None)
            eq = "" if (c["eq"] == main or c["eq"] == "") else c["eq"]
            ests.append({"model": key, "eq": eq, "raw_eq": c["eq"], "term": c["term"], "full": full, "est": e})
        coefs += ests
        # columns of r(table) that are not in e(b) (e.g. heckman's rho / sigma / lambda): derived by Stata
        if rt:
            have = {x["full"] for x in ests}
            for j, col in enumerate(rt["cols"]):
                if col in have:
                    continue
                g = {r: rt["values"][rows[r]][j] for r in ("b", "se", "pvalue", "ll", "ul") if r in rows}
                eq, term = col.split(":", 1) if ":" in col else ("", col)
                derived.append({"model": key, "key": col, "label": T(term), "expr": col, "source": "r(table)",
                                "est": {"b": g.get("b"), "se": g.get("se"), "stat": rt["values"][2][j],
                                        "p": g.get("pvalue"), "ll": g.get("ll"), "ul": g.get("ul"),
                                        "df": None, "dist": "z" if rt["rows"][2] == "z" else "t",
                                        "omitted": None, "source": "r(table)"}})
        scal = m["scalars"]
        stats = {}
        for sk, _, _, names in STAT_DEFS:
            stats[sk] = next((scal.get(n) for n in names if scal.get(n) is not None), None)
        if m.get("first_stage"):
            fs = [f["F"] for f in m["first_stage"] if f.get("F") is not None]
            stats["first_F"] = min(fs) if fs else None
        elif m["cmd"] == "ivreg2" and scal.get("widstat") is not None:
            stats["first_F"] = scal["widstat"]
        mac = m["macros"]
        models.append({
            "key": key, "estimates_name": m["name"], "cmd": m["cmd"], "cmdline": mac.get("cmdline") or "",
            "title": mac.get("title") or "",
            "depvar": {"name": (mac.get("depvar") or "").split()[0] if mac.get("depvar") else "",
                       "label": T(m.get("depvar_label") or ((mac.get("depvar") or "").split() or [""])[0])},
            "vce": {"vce": mac.get("vce") or "", "vcetype": mac.get("vcetype") or "",
                    "clustvar": (mac.get("clustvar") or "").split() or None, "n_clust": scal.get("N_clust")},
            "se_desc": _se_desc(m), "dist": "z" if all(c["dist"] == "z" for c in m["coefs"]) else "t",
            "df_r": scal.get("df_r"), "weight": (f"[{mac['wtype']}{mac.get('wexp') or ''}]" if mac.get("wtype") else None),
            "inference": "r(table)" if used_rt else "e(b)/e(V)", "inference_mismatch": mismatch,
            "replay_ok": m["replay_rc"] == 0 and rt is not None, "tested": m["tested"], "eform": EFORM.get(m["cmd"]),
            "eform_default": bool(EFORM.get(m["cmd"])) and (m["cmd"] == "logistic" or bool(
                re.search(r",.*\b(or|irr|rrr|hr|eform)\b", mac.get("cmdline") or ""))),
            "eqs": [e for e in dict.fromkeys(x["eq"] for x in ests) if e],
            "fe": _fe_names(m), "stats": stats, "first_stage": m.get("first_stage"),
            "var_labels": m["var_labels"], "level_labels": m["level_labels"], "N": scal.get("N"),
            "xtset": (f"{mac.get('ivar') or ''} {mac.get('tvar') or ''}".strip()
                      if m["cmd"].startswith("xt") and mac.get("ivar") else None),
        })
    return {"id": new_id("rs"), "models": models, "coefs": coefs, "derived": derived, "level": raw["level"],
            "sample": raw["sample"]}


def _paren_dist(models: list[dict]) -> str:
    ds = {m["dist"] for m in models}
    return ds.pop() if len(ds) == 1 else "t/z"


def models_spec(raw: dict, *, session_id, epoch, labels: list[str] | None = None) -> tuple[dict, dict]:
    rs = build_resultset(raw)
    models = rs["models"]
    k = len(models)
    raw_by_key = {f"m{i + 1}": m for i, m in enumerate(raw["models"])}
    # rows: union of (eq, term) in first-appearance order; per equation, _cons last; main equation first
    order: list[tuple[str, str]] = []
    for c in rs["coefs"]:
        kk = (c["eq"], c["term"])
        if kk not in order:
            order.append(kk)
    eqs = list(dict.fromkeys(e for e, _ in order))
    eqs.sort(key=lambda e: (e != "", e == "/"))
    rows_out = []
    fe_counts: dict[str, int] = {}
    for c in rs["coefs"]:
        if c["eq"] == "" and "#" not in c["term"] and re.match(r"^\d+[bno]*\.", c["term"]):
            v = c["term"].split(".", 1)[1]
            fe_counts[(c["model"], v)] = fe_counts.get((c["model"], v), 0) + 1  # type: ignore[index]
    fe_factor = {v for (mk, v), n in fe_counts.items() if n >= FE_MIN_LEVELS}  # type: ignore[misc]
    for eq in eqs:
        terms = [t for e, t in order if e == eq]
        terms = [t for t in terms if t != "_cons"] + (["_cons"] if "_cons" in terms else [])
        for t in terms:
            key = f"{eq}:{t}" if eq else t
            est = {}
            label = None
            fvar = None
            for c in rs["coefs"]:
                if c["eq"] == eq and c["term"] == t:
                    est[c["model"]] = c["est"]
                    if label is None:
                        label, fvar = _term_label(t, raw_by_key[c["model"]])
            role = "cons" if t == "_cons" else ("aux" if eq == "/" else "coef")
            rows_out.append({"key": key, "eq": eq, "term": t, "label": label or T(t), "role": role,
                             "fe_of": fvar if fvar in fe_factor else None,
                             "est": {m["key"]: est.get(m["key"]) for m in models}})
    eq_labels = {e: (T("Ancillary parameters", "辅助参数") if e == "/" else T(e)) for e in eqs if e}
    # fixed-effect indicator rows: absorbed variables + factor variables with many levels
    fe_rows: dict[str, dict] = {}
    for m in models:
        for f in m["fe"]:
            fe_rows.setdefault(f, {}).update({m["key"]: True})
    for v in fe_factor:
        for m in models:
            if any(r["fe_of"] == v and r["est"].get(m["key"]) for r in rows_out):
                fe_rows.setdefault(v, {})[m["key"]] = True
    indicators = []
    for f, vals in fe_rows.items():
        parts = f.split("#")
        labs = []
        for p in parts:
            p = re.sub(r"^[ic]\.", "", p)
            lab = ""
            for m in models:
                lab = lab or m["var_labels"].get(p, "")
            labs.append(lab or p)
        name = " × ".join(labs)
        indicators.append({"key": f"fe:{f}", "label": T(f"{name} FE", f"{name} 固定效应"),
                           "values": {m["key"]: bool(vals.get(m["key"])) for m in models},
                           "source": "factor" if f in fe_factor and not any(f in m["fe"] for m in models) else "absorb"})
    stats = []
    for sk, lab, fmt, _ in STAT_DEFS:
        vals = {m["key"]: m["stats"].get(sk) for m in models}
        if any(v is not None for v in vals.values()):
            stats.append({"key": f"stat:{sk}", "stat": sk, "label": lab, "values": vals, "fmt": fmt})
    # labels of the columns
    mods_out = []
    for i, m in enumerate(models):
        lab = (labels[i] if labels and i < len(labels) and labels[i] else
               (m["estimates_name"] if m["estimates_name"] != "." else m["cmd"]))
        mods_out.append({**{k2: m[k2] for k2 in ("key", "estimates_name", "cmd", "cmdline", "title", "depvar", "vce",
                                                 "se_desc", "dist", "df_r", "weight", "inference", "replay_ok",
                                                 "tested", "eform", "eform_default", "eqs", "N", "xtset")},
                         "label": T(lab), "group": None})
    warnings, notes = [], []
    sample = rs["sample"]
    n_es = sample["n_esample"]
    Ns = [m["N"] for m in models]
    differs = any(sample["same"][i][j] is False for i in range(k) for j in range(k))
    same_n_diff = [(i, j) for i in range(k) for j in range(i + 1, k)
                   if sample["same"][i][j] is False and Ns[i] is not None and Ns[i] == Ns[j]]
    rerun = None
    statuses = sample.get("versions") or dict.fromkeys(raw.get("estimates") or ["."], "unknown")
    audit = []
    for state in dict.fromkeys(statuses.values()):
        name = ", ".join(n for n, status in statuses.items() if status == state)
        if state == "changed":
            item = W("version_changed", f"Data changed after fitting {name}. Current data cannot reproduce this column.",
                     f"模型 {name} 估计后数据已改变，当前数据无法复现这一列。")
            warnings.append(item)
        elif state == "verified":
            item = W("version_verified", f"{name}: Data unchanged since estimation (verified).",
                     f"{name} 估计后数据未改变（已核对）。")
        else:
            item = W("version_unknown", f"{name}: Data at estimation time unverified.",
                     f"{name} 无法核对估计时的数据版本。")
            warnings.append(item)
        audit.append(item)
    sample["audit"] = T(" ".join(a["en"] for a in audit), "".join(a["zh"] for a in audit))
    if differs:
        if sample["common"] and all(n_es) and all(
                raw_by_key[m["key"]]["macros"].get("wtype") == "fweight" or m["N"] == n_es[i]
                for i, m in enumerate(models)):
            rerun = rerun_code(models)
        if sample["common"] == 0 and all(n_es):
            en, zh = "Disjoint groups. Keep the separate samples.", "分组互斥，请保留各组样本。"
        elif not rerun:
            en, zh = ("Copy disabled: unknown sample, missing or unsupported e(cmdline), or unsafe names.",
                      "无法复制：样本未知、命令缺失、无法可靠改写或估计名冲突。")
        else:
            en, zh = "Run together in one do-file before changing estimates or data.", "请在估计和数据不变时整段运行。"
        warnings.append(W("sample_differs",
                          f"Different samples (common sample: {_int(sample['common'])} observations). {en}",
                          f"各列的估计样本不同（共同样本 {_int(sample['common'])} 个观测）。{zh}"))
    if same_n_diff:
        pairs = ", ".join(f"({i + 1}) & ({j + 1})" for i, j in same_n_diff)
        warnings.append(W("same_n_different_sample",
                          f"Columns {pairs} have the same N but NOT the same observations.",
                          f"第 {pairs} 列的观测数相同，但用到的观测并不相同。"))
    unknown = [i for i in range(k) if not n_es[i]]
    if unknown:
        cols = ", ".join(f"({i + 1})" for i in unknown)
        warnings.append(W("sample_unknown", f"The estimation sample of column {cols} is not available "
                          "(e.g. estimates loaded from a file), so samples could not be compared.",
                          f"第 {cols} 列没有可用的 e(sample)（例如从文件读入的估计结果），无法比较样本。"))
    for i, m in enumerate(models):
        w = raw_by_key[m["key"]]["macros"].get("wtype")
        if n_es[i] and m["N"] is not None and w != "fweight" and int(round(m["N"])) != n_es[i]:
            warnings.append(W("data_changed", f"Column ({i + 1}): e(sample) marks {n_es[i]:,} rows but e(N) = "
                              f"{int(m['N']):,}: the sample cannot be verified.",
                              f"第 ({i + 1}) 列：e(sample) 标记了 {n_es[i]:,} 行，但 e(N) = {int(m['N']):,}："
                              "无法确认估计样本。"))
    descs = {m["se_desc"]["en"] for m in models}
    if len(descs) > 1:
        warnings.append(W("vce_differs", "The columns use different kinds of standard errors (see the notes).",
                          "各列的标准误类型不同（见注释）。"))
    for i, m in enumerate(models):
        if not m["tested"]:
            warnings.append(W("untested_command",
                              f"Column ({i + 1}): {m['cmd']} is not on the tested list; coefficients come from e(b) "
                              f"and e(V) (inference from {m['inference']}). Compare with Stata's own output.",
                              f"第 ({i + 1}) 列：{m['cmd']} 不在已测试的命令清单里；系数取自 e(b) 和 e(V)"
                              f"（推断来自 {m['inference']}），请和 Stata 自己的输出核对。"))
        if not m["replay_ok"]:
            how = f"t({_g(m['df_r'])})" if m["df_r"] is not None else "the normal distribution"
            howz = f"t({_g(m['df_r'])}) 分布" if m["df_r"] is not None else "正态分布"
            warnings.append(W("no_rtable",
                              f"Column ({i + 1}): estimates replay gave no r(table); p-values and intervals were "
                              f"computed by Stata from e(b), e(V) with {how}.",
                              f"第 ({i + 1}) 列：estimates replay 没有给出 r(table)；p 值和置信区间由 Stata 按 e(b)、"
                              f"e(V) 和{howz}计算。"))
        mm = rs["models"][i]["inference_mismatch"]
        if mm:
            warnings.append(W("inference_mismatch",
                              f"Column ({i + 1}): for {', '.join(mm[:4])} Stata's displayed r(table) differs from "
                              "the e(df_r)-based computation; the table follows r(table).",
                              f"第 ({i + 1}) 列：{', '.join(mm[:4])} 的 r(table) 与按 e(df_r) 计算的结果不同，"
                              "表格采用 r(table)（Stata 显示的结果）。"))
        if m["eqs"]:
            notes.append(T(f"Column ({i + 1}) ({m['cmd']}) has several equations; they are shown as separate blocks.",
                           f"第 ({i + 1}) 列（{m['cmd']}）有多个方程，分块显示。"))
        if m["cmd"] in ("ivregress", "ivreg2"):
            notes.append(T(f"Column ({i + 1}): second-stage coefficients; first-stage F from "
                           f"{'estat firststage' if m['cmd'] == 'ivregress' else 'e(widstat)'}.",
                           f"第 ({i + 1}) 列为第二阶段系数；第一阶段 F 来自 "
                           f"{'estat firststage' if m['cmd'] == 'ivregress' else 'e(widstat)'}。"))
    depvars = {m["depvar"]["name"] for m in models}
    sub = (T(f"Dependent variable: {models[0]['depvar']['label']['en']}",
             f"被解释变量：{models[0]['depvar']['label']['zh']}") if len(depvars) == 1 else None)
    ncommon = sample["common"] if not differs else None
    known_n = [x for x in n_es if x]
    spec = {
        "spec_version": SPEC_VERSION, "kind": "table.models", "id": new_id("tk"), "recipe": "regression",
        "results_id": rs["id"], "title": T("Regression results", "回归结果"), "subtitle": sub,
        "notes": notes, "warnings": warnings,
        "provenance": provenance(raw, session_id=session_id, epoch=epoch, rule="e(sample)", n=ncommon,
                                 n_range=[min(known_n), max(known_n)] if known_n else None,
                                 source="estimates " + " ".join(m["estimates_name"] for m in models),
                                 commands=[m["cmdline"] for m in models]),
        "level": rs["level"], "models": mods_out, "col_groups": None, "rows": rows_out,
        "eq_labels": eq_labels, "indicators": indicators, "stats": stats, "tests": [],
        "derived": rs["derived"], "sample_check": sample, "rerun_code": rerun,
        "default_stats": [s for s in DEFAULT_STATS if any(x["stat"] == s for x in stats)],
        "eform_available": any(m["eform"] for m in models), "eform_default": all(m["eform_default"] for m in models)
        and any(m["eform"] for m in models),
        "args": {"estimates": raw["estimates"], "level": raw["level"], "labels": labels},
    }
    return spec, rs


def _g(x) -> str:
    return "." if x is None else (str(int(x)) if float(x).is_integer() else f"{x:g}")


def rerun_code(models: list[dict]) -> str | None:
    names = [m["estimates_name"] for m in models]
    outputs = [(n if n != "." else "m_current") + "_common" for n in names]
    cmds = [add_if(m.get("cmdline") or "", "`common'") for m in models]
    if not all(cmds) or len(set(outputs)) != len(outputs) or any(
            not re.fullmatch(r"[A-Za-z_]\w{0,31}", n) for n in outputs):
        return None
    lines = ["* Run as one do-file. Keep data and estimates unchanged.",
             "tempvar common", "generate byte `common' = " + ("e(sample)" if "." in names else "1"),
             "quietly estimates dir", "local existing `r(names)'"]
    for n in outputs:
        lines += [f'if strpos(" `existing\' ", " {n} ") {{', f'    display as error "{n} already exists"',
                  "    exit 110", "}"]
    lines += ["tempname active", "_estimates hold `active', copy restore nullok"]
    for n in names:
        if n != ".":
            lines += [f"estimates restore {n}", "quietly replace `common' = 0 if !e(sample)"]
    # Absorbing fixed effects can remove additional singletons. Iterate to a fixed point.
    lines += ["local changed 1", "while `changed' {", "    local changed 0"]
    for cmd in cmds:
        lines += [f"    quietly {cmd}", "    quietly count if `common' & !e(sample)",
                  "    if r(N) > 0 {", "        local changed 1", "        quietly replace `common' = 0 if !e(sample)", "    }"]
    lines += ["}"]
    for cmd, n in zip(cmds, outputs):
        lines += [cmd, "assert e(sample) == `common'", f"estimates store {n}"]
    lines.append("_estimates unhold `active'")
    return "\n".join(lines)


def add_if(cmdline: str, marker: str) -> str | None:
    """Accept simple Stata qualifiers only. Reject prefixes, macros, comments and ambiguous syntax."""
    if not re.fullmatch(r"(?:reg(?:ress)?|reghdfe|logit|probit|xtreg) [\w .,#()+*/=<>!~&|%\[\]-]+", cmdline):
        return None
    if any(c in cmdline for c in ("//", "/*", "*/", "*", "..")):
        return None
    head, comma, options = cmdline, "", ""
    depth = 0
    for i, char in enumerate(cmdline):
        depth += (char == "(") - (char == ")")
        if depth < 0:
            return None
        if not depth and char == ",":
            head, comma, options = cmdline[:i], ",", cmdline[i+1:]
            break
    if head.count("(") != head.count(")") or re.search(r"\b(?:save|gen|resid|residuals|savefe)\w*\b|=", options):
        return None
    weight = re.search(r"\[\s*[aipf]w(?:eight)?\s*=\s*\w+\s*\]", head)
    tail = ""
    if weight:
        tail = " " + weight[0]
        head = head[:weight.start()] + head[weight.end():]
    if "[" in head or "]" in head:
        return None
    limit = re.search(r"\s+in\s+[-\dfl/]+\s*$", head)
    if limit:
        tail = limit[0].rstrip() + tail
        head = head[:limit.start()]
    if re.search(r"\s+in\s+", head):
        return None
    parts = re.split(r"\s+if\s+", head.strip())
    if len(parts) > 2 or "-" in parts[0]:
        return None
    condition = f"({parts[1]}) & " if len(parts) == 2 else ""
    return f"{parts[0]} if {condition}{marker}{tail}{comma}{options}"

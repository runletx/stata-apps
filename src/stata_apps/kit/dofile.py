"""Readable, standalone do-file for a Table Kit table (main process, no Stata).

Structure: header (where the numbers come from, data source, versions) -> load the data (snapshot /
unchanged original .dta / placeholder, the same rules as the Event Study export, :func:`stata_apps.dofile.
data_source`) -> the Stata commands that produced the numbers -> ``assert`` lines that check the numbers in the
table (a reviewer who runs it sees at once whether they match) -> for regressions, Stata's own table
(``etable``, Stata 17+) as an alternative to the exported file.

At most ``MAX_ASSERTS`` values are checked per export: descriptive / correlation cells in table order; for
regressions, coefficient and standard-error values in column order (each model's N is checked in addition).
The header and the closing ``display`` state "checked X of Y" and say so when only part of the table is covered.
"""

from __future__ import annotations

import re
import time

from .. import __version__

RULE = "* " + "=" * 72
TOL = "1e-8"
MAX_ASSERTS = 400
COMMUNITY = {"reghdfe": ["reghdfe", "ftools"], "ivreg2": ["ivreg2", "ranktest"]}


def _q(path: str) -> str:
    return '"' + path.replace("\\", "/") + '"'


def _r(x: float) -> str:
    return repr(float(x))


def _coverage(what: str, n: int, total: int, extra: str = "") -> list[str]:
    """Header lines: how many of the table's values the asserts below check."""
    L = [f"* 数值核对：已校验 {n}/{total} 个{what}（每次导出最多 {MAX_ASSERTS} 个）{extra}。"]
    if n < total:
        L.append(f"* 注意：这张表超过上限，下方 assert 只覆盖前 {n} 个{what}（按表格顺序），其余 {total - n} 个没有核对。")
    return L


def _done(label: str, what: str, n: int, total: int) -> str:
    tail = "" if n == total else f"（只覆盖部分数值，其余 {total - n} 个未核对）"
    return f'display as text "{label}：已校验 {n}/{total} 个{what}，均与表格一致{tail}"'


def _header(spec: dict, meta: dict | None, source: dict, origin: dict, no_snapshot: bool,
            coverage: list[str]) -> list[str]:
    pv = spec["provenance"]
    title = spec["title"]["zh"] + " / " + spec["title"]["en"]
    L = [RULE, f"* stata-apps Table Kit 导出的 do-file（stata-apps {__version__}）：{title}",
         f"* 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
         f"* 来源：会话 {origin.get('session_id')}，数据版本（epoch）{origin.get('epoch')}，表格 {spec['id']}",
         f"* 产生这些数字的 Stata 命令：{pv['source']}",
         f"* 导出时的 Stata：{pv.get('stata_version') or '?'}；数据 datasignature {pv['data'].get('datasignature') or '?'}"]
    if spec["kind"] == "table.models":
        L.append("* " + spec.get("sample_check", {}).get("audit", {}).get("zh", "无法核对估计时的数据版本。"))
        L.append("* 下方 assert 核对系数、标准误和各模型的 N，不验证星号、排版或其他推断统计量。")
    if no_snapshot:
        L.append("* 注意：导出时选择了不保存数据快照。不保存快照时，这个 .do 只有在原始数据不变时才能复现。")
    L += coverage
    L += ["* 用法：do 本文件。被核对的数字和面板 / 导出的表格一致时，所有 assert 都会通过。", RULE, ""]
    ver = str((meta or {}).get("stata_version") or pv.get("stata_version") or "").split(".")[0]
    if ver.isdigit():
        L.append(f"version {ver}")
    L += ["set more off", ""]
    return L


def _data(source: dict, meta: dict | None) -> list[str]:
    L = ["* ---- 1. 加载数据 ---------------------------------------------------------"]
    if (meta or {}).get("N") is not None:
        L.append(f"* 制表时内存中的数据：{meta['N']} 个观测，datasignature {meta.get('datasignature') or '?'}")
    if source["kind"] == "snapshot":
        L += ["* 导出时把用到的变量另存成了快照（和这个 do-file 放在一起）：", f"use {_q(source['path'])}, clear"]
    elif source["kind"] == "file":
        L += ["* 用的就是这个文件（导出时内存中的数据和文件一致，未修改）：", f"use {_q(source['path'])}, clear"]
    else:
        L += ["* >>> 请在此加载你的数据 <<<", f"* 原因：{source.get('why')}。"]
        if source.get("hint"):
            L.append(f"* 最近一次读入的文件：{source['hint']}")
        L += ['* 例如：use "你的数据.dta", clear', "* 加载后的数据必须和制表时完全相同，数字才会一致。"]
    return L + [""]


def _assert(expr: str, val: float | None) -> str | None:
    if val is None:
        return f"assert missing({expr})"
    return f"assert reldif({expr}, {_r(val)}) < {TOL}"


def _summary(spec: dict) -> tuple[list[str], int, int]:
    a = spec["args"]
    cmd = spec["provenance"]["commands"][0]
    L = ["* ---- 2. 描述性统计（tabstat 的 r(StatTotal) / r(Stat#) 就是表里的数）-----------", cmd]
    stats, vars_ = a["stats"], a["vars"]
    blocks = [("r(StatTotal)", "total" if a.get("by") else "")]
    if a.get("by"):
        blocks += [(f"r(Stat{j + 1})", g["key"]) for j, g in enumerate(spec["col_groups"][:-1])]
    n = 0
    total = len(blocks) * len(vars_) * len(stats)
    mats = []
    for mname, gkey in blocks:
        tm = "_tk_" + (gkey or "total")
        L.append(f"matrix {tm} = {mname}")
        mats.append(tm)
        for vi, v in enumerate(vars_):
            row = next(r for r in spec["rows"] if r["key"] == v)
            for si, st in enumerate(stats):
                if n >= MAX_ASSERTS:
                    break
                key = f"{gkey}:{st}" if gkey else st
                line = _assert(f"el({tm}, {si + 1}, {vi + 1})", row["cells"].get(key))
                L.append(line)
                n += 1
    L.append(f"matrix drop {' '.join(mats)}")
    L.append(_done("描述统计", "数字", n, total))
    return L + [""], n, total


def _correlation(spec: dict) -> tuple[list[str], int, int]:
    cmd = spec["provenance"]["commands"][0]
    k = len(spec["vars"])
    L = ["* ---- 2. 相关系数（表里的系数、p 值和观测数就是下面命令的返回值）-------------", cmd]
    pearson = spec["method"] == "pearson"
    n = 0
    if not pearson and k == 2:
        c = spec["cells"][1][0]
        L += [_assert("r(rho)", c["v"]), _assert("r(p)", c["p"]), _assert("r(N)", c["n"])]
        n = total = 3
    else:
        names = ("r(C)", "r(sig)", "r(Nobs)") if pearson else ("r(Rho)", "r(P)", "r(Nobs)")
        L += [f"matrix _tk_r = {names[0]}", f"matrix _tk_p = {names[1]}", f"matrix _tk_n = {names[2]}"]
        total = 3 * k * (k + 1) // 2 - k   # lower triangle: coefficient, p and N, no p on the diagonal
        for i in range(k):
            for j in range(i + 1):
                c = spec["cells"][i][j]
                for m, key in (("_tk_r", "v"), ("_tk_p", "p"), ("_tk_n", "n")):
                    if i == j and key == "p":
                        continue
                    if n < MAX_ASSERTS:
                        L.append(_assert(f"el({m}, {i + 1}, {j + 1})", c.get(key)))
                        n += 1
        L.append("matrix drop _tk_r _tk_p _tk_n")
    L.append(_done("相关系数", "数字", n, total))
    return L + [""], n, total


def _bname(eq: str, raw_eq: str, term: str) -> str:
    if raw_eq == "/":
        return f"/{term}"
    return f"{raw_eq}:{term}" if raw_eq else term


def _regression(spec: dict, rs: dict | None) -> tuple[list[str], int, int]:
    L = ["* ---- 2. 估计各列的模型（命令就是当时的 e(cmdline)）------------------------"]
    cmds = {m["cmd"] for m in spec["models"]}
    pk = sorted({p for c in cmds for p in COMMUNITY.get(c, [])})
    if pk:
        L += [f"foreach cmd in {' '.join(pk)} {{", "    capture which `cmd'", "    if _rc {",
              '        display as error "需要先安装 `cmd\'：ssc install `cmd\'"', "        exit 199", "    }", "}"]
    coefs = (rs or {}).get("coefs") or []
    names = []
    n = 0
    keys = {m["key"] for m in spec["models"] if m["cmdline"]}
    total = 2 * sum(1 for c in coefs if c["model"] in keys and not c["est"].get("omitted") and c["est"].get("se"))
    for i, m in enumerate(spec["models"]):
        nm = m["estimates_name"] if m["estimates_name"] != "." else f"tk_m{i + 1}"
        nm = nm if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,26}", nm) else f"tk_m{i + 1}"
        names.append(nm)
        L.append(f"* ({i + 1}) {m['label']['en']}：{m['cmd']}")
        if m["cmd"].startswith("xt") and m.get("xtset"):
            L.append(f"xtset {m['xtset']}")
        if not m["cmdline"]:
            L.append(f"* （e(cmdline) 不可用，请手动写出第 ({i + 1}) 列的命令）")
            continue
        L.append(m["cmdline"])
        L.append(f"estimates store {nm}")
        for c in coefs:
            if c["model"] != m["key"] or c["est"].get("omitted") or not c["est"].get("se"):
                continue
            if n >= MAX_ASSERTS:
                break
            bn = _bname(c["eq"], c["raw_eq"], c["term"])
            L.append(_assert(f"_b[{bn}]", c["est"]["b"]))
            L.append(_assert(f"_se[{bn}]", c["est"]["se"]))
            n += 2
        if m.get("N") is not None:
            L.append(_assert("e(N)", m["N"]))
        L.append("")
    L.append(_done("回归", "系数和标准误数值", n, total))
    L += ["", "* ---- 3. （可选）用 Stata 自己的 etable 生成同样的表（Stata 17+）-------------",
          "* 星号阈值与面板默认一致：* p<0.10, ** p<0.05, *** p<0.01",
          f"quietly etable, estimates({' '.join(names)}) cstat(_r_b, nformat(%9.3f)) "
          f"cstat(_r_se, nformat(%9.3f)) mstat(N) mstat(r2) "
          f'stars(.1 "*" .05 "**" .01 "***", attach(_r_b)) showstars showstarsnote',
          "etable",
          '* collect export "table.docx", replace   // 也可以导出 .xlsx / .tex / .md', ""]
    return L, n, total


def build(spec: dict, *, rs: dict | None, meta: dict | None, source: dict, origin: dict,
          no_snapshot: bool = False) -> str:
    if spec["kind"] == "table.grid":
        body, n, total = _summary(spec)
        what, extra = "数字", ""
    elif spec["kind"] == "table.matrix":
        body, n, total = _correlation(spec)
        what, extra = "数字", ""
    else:
        body, n, total = _regression(spec, rs)
        what, extra = "系数和标准误数值", "，各模型的 N 另外核对"
    L = _header(spec, meta, source, origin, no_snapshot, _coverage(what, n, total, extra)) + _data(source, meta) + body
    return "\n".join(x for x in L if x is not None) + "\n"


def needed_vars(spec: dict) -> list[str] | None:
    """Variables the do-file needs from the data (None = all of them: model command lines may use any)."""
    a = spec.get("args") or {}
    if spec["kind"] == "table.models":
        return None
    vs = list(a.get("vars") or [])
    if a.get("by"):
        vs.append(a["by"])
    from .guard import check_if

    vs += check_if(a.get("if_"))[1]
    return list(dict.fromkeys(vs))

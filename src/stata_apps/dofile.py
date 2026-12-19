"""Readable, standalone Stata do-file for an Event Study Lab result (main process, no Stata needed).

The do-file reproduces exactly what :mod:`stata_apps.event_study` computes, written out in plain Stata:

1. dependency check (reghdfe, ftools) and version notes;
2. data loading (a snapshot / the original .dta when known, otherwise a clear placeholder);
3. event time ``rel = time - first_treat`` (missing for never-treated units) and the absorbing check;
4. sample restriction (missing unit/time excluded; ``trim`` excludes treated observations outside the
   window) and the event-time dummies (``bin`` closes the endpoint dummies);
5. the reghdfe specification (dynamic sample), or the fixed-sample algorithm (each spec on its own sample,
   intersection, iterative re-estimation until every e(sample) equals the common sample);
6. the joint pre-trend test, stored as scalars;
7. the publication figure (same rules as the panel's SVG/PNG export, :mod:`stata_apps.figure`), left as graph
   ``es_figure`` with commented ``graph export`` lines (PDF / EPS / PNG). Skipped for under-identified results.

Variables created by the script start with ``_es_`` / ``_es<j>_`` (dropped again at the top). Results are left as
``estimates store es_current`` (and ``es_baseline`` in fixed-sample mode), ``_es_sample`` (= e(sample) of
the current spec) and the scalars ``es_pretrend_F`` / ``es_pretrend_p``.
"""

from __future__ import annotations

import time
from typing import Any

from . import __version__
from .event_study import FIXED_SAMPLE_MAX_ITER
from .figure import dofile_block

RULE = "* " + "=" * 72
LABEL_ZH = {"current": "当前规格", "baseline": "基准"}


def _q(path: str) -> str:
    return '"' + path.replace("\\", "/") + '"'


def _dname(prefix: str, k: int) -> str:
    return f"{prefix}m{-k}" if k < 0 else f"{prefix}p{k}"


def _periods(s: dict) -> list[int]:
    return [k for k in range(s["lead_min"], s["lag_max"] + 1) if k != s["base"]]


def _spec_text(s: dict) -> str:
    ep = "端点合并（bin）" if s["endpoints"] == "bin" else "剔除窗口外的处理组观测（trim）"
    return (f"窗口 {s['lead_min']}..{s['lag_max']}，基期 {s['base']}，{ep}；"
            f"控制变量 {' '.join(s['controls']) or '无'}；固定效应 {' '.join(s['absorb']) or '无'}；"
            f"聚类 {' '.join(s['cluster'])}")


def _reg(roles: dict, s: dict, dummies: list[str], ifc: str, quietly: bool = False) -> str:
    absorb = f"absorb({' '.join(s['absorb'])})" if s["absorb"] else "noabsorb"
    rhs = " ".join(dummies + list(s["controls"]))
    q = "quietly " if quietly else ""
    return f"{q}reghdfe {s['outcome']} {rhs} if {ifc}, {absorb} vce(cluster {' '.join(s['cluster'])})"


def _lead_times(s: dict, res: dict | None) -> tuple[list[int], str | None]:
    """Pre-periods used by the panel's joint test (non-omitted leads), or ([], reason)."""
    if res:
        pt = res.get("pretrend_test") or res.get("exploratory_pretrend_test")
        if pt and pt.get("rel_times"):
            return [int(k) for k in pt["rel_times"]], None
        reason = (res.get("pretrend_unavailable_reason") or {}).get("zh")
        if reason:
            return [], reason
        omitted = {int(k) for k in res.get("omitted_periods") or []}
    else:
        omitted = set()
    leads = [k for k in _periods(s) if k < 0 and k not in omitted]
    return leads, (None if leads else "窗口里除了基期以外没有前期")


def _dummy_block(roles: dict, s: dict, prefix: str, keep: str) -> list[str]:
    lo, hi, base = s["lead_min"], s["lag_max"], s["base"]
    out = [f"generate byte {keep} = _es_ok"]
    if s["endpoints"] == "trim":
        out.append(f"* trim：窗口 [{lo}, {hi}] 以外的处理组观测不进入估计（从未处理组全部保留）")
        out.append(f"replace {keep} = 0 if !missing(_es_rel) & !inrange(_es_rel, {lo}, {hi})")
    out.append(f"* 基期 {base} 不设虚拟变量（参照期）；从未处理的个体所有虚拟变量都是 0")
    for k in _periods(s):
        n = _dname(prefix, k)
        if s["endpoints"] == "bin" and k == lo:
            cond, lab, note = f"_es_rel <= {k}", f"rel <= {k}", f"   // 端点合并：事件时间 <= {k}"
        elif s["endpoints"] == "bin" and k == hi:
            cond, lab, note = f"_es_rel >= {k}", f"rel >= {k}", f"   // 端点合并：事件时间 >= {k}"
        else:
            cond, lab, note = f"_es_rel == {k}", f"rel == {k}", ""
        out.append(f"generate byte {n} = !missing(_es_rel) & {cond}{note}")
        out.append(f'label variable {n} "{lab}"')
    return out


def _test_block(prefix: str, s: dict, res: dict | None, scal: str) -> list[str]:
    leads, reason = _lead_times(s, res)
    if not leads:
        return [f"* 前期联合检验不可用：{reason}", f"scalar {scal}_F = .", f"scalar {scal}_p = ."]
    names = " ".join(_dname(prefix, k) for k in leads)
    return [
        "* H0：前期系数联合为零。不拒绝 H0 并不等于平行趋势成立。",
        f"test {names}",
        f"scalar {scal}_F = r(F)",
        f"scalar {scal}_p = r(p)",
        f'display as text "前期联合检验：F = " %9.4f {scal}_F "，p = " %6.4f {scal}_p',
    ]


def data_source(meta: dict | None, snapshot_path: str | None, *, epoch_ok: bool = True) -> dict:
    """How the do-file loads the data: snapshot > unchanged original .dta > placeholder."""
    if snapshot_path:
        return {"kind": "snapshot", "path": snapshot_path}
    fn = (meta or {}).get("filename")
    if meta and epoch_ok and fn and not meta.get("changed") and fn.lower().endswith(".dta"):
        return {"kind": "file", "path": fn}
    why = []
    if not epoch_ok:
        why.append("期间执行过命令，未确认数据相同")
    elif not fn:
        why.append("内存中的数据不是从 .dta 文件读入的（例如 import csv），或者没有保存过")
    elif meta and meta.get("changed"):
        why.append(f"内存中的数据读入（{fn}）之后被修改过，还没有保存")
    return {"kind": "placeholder", "hint": fn, "why": "；".join(why) or "不知道数据文件的位置"}


def build(*, kind: str, roles: dict, specs: list[dict], results: list[dict | None], meta: dict | None,
          source: dict, origin: dict | None = None, no_snapshot: bool = False) -> str:
    """The do-file text. ``specs``/``results``: one entry (dynamic) or baseline + current (fixed)."""
    fixed = kind == "fixed"
    i, t, g, d = roles["id"], roles["time"], roles["first_treat"], roles.get("treat")
    meta = meta or {}
    L: list[str] = []
    add = L.append

    # ------------------------------------------------------------------ header ----
    add(RULE)
    add(f"* Event Study Lab 导出的 do-file（stata-apps {__version__}）")
    add(f"* 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}")
    if origin:
        add(f"* 来源：会话 {origin.get('session_id')}，数据版本（epoch）{origin.get('epoch')}，作业 {origin.get('job_id')}")
    add(f"* 结果变量 {roles['outcome']}；个体 {i}；时间 {t}；首次处理时间 {g}" + (f"；处理指示 {d}" if d else ""))
    add("* 样本：" + ("固定样本（基准和当前规格用同一批观测，按 个体+时间 识别）" if fixed else "动态样本（这个规格自己的估计样本）"))
    for s in specs:
        add(f"*   {LABEL_ZH.get(s.get('label'), s.get('label') or '规格')}：{_spec_text(s)}")
    if meta:
        add(f"* 软件版本（导出时）：Stata {meta.get('stata_version')} {meta.get('edition') or ''}"
            f"（{meta.get('born_date') or '?'}）")
        add(f"*   reghdfe {meta.get('reghdfe') or '未安装'}；ftools {meta.get('ftools') or '未安装'}")
    for r in results:
        if r and (r.get("withheld") or r.get("exploratory")):
            add("* 注意：面板判定这个规格识别不足（reghdfe 额外删掉了事件期虚拟变量），系数不能按通常含义解读。")
            break
    if no_snapshot:
        add("* 注意：导出时选择了不保存数据快照。不保存快照时，这个 .do 只有在原始数据不变时才能复现。")
    add("* 用法：do 本文件。脚本会新建以 _es_ 开头的变量，结果保存在 estimates es_current、")
    add("*       变量 _es_sample（当前规格的 e(sample)）和标量 es_pretrend_F / es_pretrend_p。")
    add(RULE)
    add("")
    ver = str(meta.get("stata_version") or "").split(".")[0]
    if ver.isdigit():
        add(f"version {ver}")
    add("set more off")
    add("")

    # --------------------------------------------------------------- 0. deps ----
    add("* ---- 0. 检查需要的命令 -------------------------------------------------")
    add("foreach cmd in reghdfe ftools {")
    add("    capture which `cmd'")
    add("    if _rc {")
    add('        display as error "需要先安装 `cmd\'：ssc install `cmd\'"')
    add("        exit 199")
    add("    }")
    add("}")
    add("")

    # --------------------------------------------------------------- 1. data ----
    add("* ---- 1. 加载数据 ---------------------------------------------------------")
    if meta.get("N") is not None:
        add(f"* 估计时内存中的数据：{meta.get('N')} 个观测，datasignature {meta.get('datasignature') or '?'}")
    if source["kind"] == "snapshot":
        add("* 导出时把估计用到的变量另存成了快照（和这个 do-file 放在一起）：")
        add(f"use {_q(source['path'])}, clear")
    elif source["kind"] == "file":
        add("* 估计用的就是这个文件（导出时内存中的数据和文件一致，未修改）：")
        add(f"use {_q(source['path'])}, clear")
    else:
        add("* >>> 请在此加载你的数据 <<<")
        add(f"* 原因：{source.get('why')}。")
        if source.get("hint"):
            add(f"* 最近一次读入的文件：{source['hint']}")
        add('* 例如：use "你的数据.dta", clear')
        add("* 加载后的数据必须和在面板里估计时的数据完全相同，结果才会一致。")
    add("")

    # ---------------------------------------------------- 2. event time ----
    add("* ---- 2. 事件时间 ---------------------------------------------------------")
    add("* 删除上一次运行这个脚本留下的变量（只删脚本自己建的 _es_ / _es1_ / _es2_ ... 开头的变量）")
    for pat in ["_es_*"] + ([f"_es{j + 1}_*" for j in range(len(specs))] if fixed else []):
        add(f"capture drop {pat}")
    add("* 个体或时间缺失的观测不进入估计")
    add(f"generate byte _es_ok = !missing({i}) & !missing({t})")
    add(f"* 吸收型处理：首次处理时间 {g} 在个体内必须不变")
    add(f"bysort _es_ok {i} ({g}): assert {g}[1] == {g}[_N] if _es_ok")
    if d:
        add(f"* 处理指示 {d} 必须是 0/1，并且正好在 {t} >= {g} 时等于 1（从未处理的个体为 0）")
        add(f"assert inlist({d}, 0, 1) if !missing({d}) & _es_ok")
        add(f"assert {d} == (!missing({g}) & {t} >= {g}) if !missing({d}) & _es_ok")
    add(f"* 事件时间 = {t} - {g}；从未处理的个体（{g} 缺失）事件时间也是缺失")
    add(f"generate double _es_rel = {t} - {g}")
    add("")

    # ---------------------------------------- 3. sample + dummies ----
    add("* ---- 3. 样本限制和事件时间虚拟变量 ---------------------------------------")
    prefixes = ["_es_"] if not fixed else [f"_es{j + 1}_" for j in range(len(specs))]
    keeps = ["_es_keep"] if not fixed else [f"_es{j + 1}_keep" for j in range(len(specs))]
    dummies: list[list[str]] = []
    for j, s in enumerate(specs):
        if fixed:
            add(f"* 规格 {j + 1}（{LABEL_ZH.get(s.get('label'), s.get('label'))}）")
        L.extend(_dummy_block(roles, s, prefixes[j], keeps[j]))
        dummies.append([_dname(prefixes[j], k) for k in _periods(s)])
        add("")

    if not fixed:
        s, res = specs[0], results[0]
        add("* ---- 4. 估计（动态样本）-------------------------------------------------")
        add(_reg(roles, {**s, **roles}, dummies[0], keeps[0]))
        add("estimates store es_current")
        add("generate byte _es_sample = e(sample)")
        add("")
        add("* ---- 5. 前期联合检验 -----------------------------------------------------")
        L.extend(_test_block(prefixes[0], s, res, "es_pretrend"))
        add("estimates restore es_current")
        add("")
        L.extend(_figure(results, [s], ["es_current"], prefixes))
        add("* 完成。")
        return "\n".join(L) + "\n"

    # ------------------------------------------------------- fixed sample ----
    n = len(specs)
    regs = [lambda ifc, q=False, j=j: _reg(roles, {**specs[j], **roles}, dummies[j], ifc, quietly=q)
            for j in range(n)]
    add("* ---- 4. 共同样本（固定样本）---------------------------------------------")
    add("* 4a. 每个规格先在自己的样本上估计，记下 e(sample)")
    for j in range(n):
        add(regs[j](keeps[j], True))
        add(f"generate byte _es_d{j + 1} = e(sample)")
    add("* 4b. 候选共同样本 = 各规格 e(sample) 的交集")
    add("generate byte _es_common = " + " & ".join(f"_es_d{j + 1}" for j in range(n)))
    add("* 4c. 在共同样本上重新估计。reghdfe 仍会剔除新出现的 singleton，所以共同样本要反复缩小，")
    add(f"*     直到每个规格用的观测和共同样本完全相同（最多 {FIXED_SAMPLE_MAX_ITER} 轮）。")
    add("local es_achieved = 0")
    add(f"forvalues es_it = 1/{FIXED_SAMPLE_MAX_ITER} {{")
    add("    capture drop " + " ".join(f"_es_f{j + 1}" for j in range(n)))
    for j in range(n):
        add("    " + regs[j](f"{keeps[j]} & _es_common", True))
        add(f"    generate byte _es_f{j + 1} = e(sample)")
    add("    quietly count if " + " | ".join(f"_es_f{j + 1} != _es_common" for j in range(n)))
    add("    if r(N) == 0 {")
    add("        local es_achieved = 1")
    add("        continue, break")
    add("    }")
    add("    quietly replace _es_common = " + " & ".join(f"_es_f{j + 1}" for j in range(n)))
    add("}")
    add("quietly count if _es_common")
    add('display as text "共同样本 N = " r(N)')
    add("if !`es_achieved' {")
    add('    display as error "固定样本未实现：迭代到上限后各规格的估计样本仍然不同，结果不能当作固定样本比较。"')
    add("}")
    add("")
    add("* ---- 5. 在共同样本上的最终估计和前期联合检验 -----------------------------")
    order = list(range(n))
    cur = next((j for j, s in enumerate(specs) if s.get("label") == "current"), n - 1)
    order.remove(cur)
    order.append(cur)  # the current spec last, so its e() is what remains active
    for j in order:
        lab = specs[j].get("label") or f"spec{j + 1}"
        store = "es_current" if j == cur else f"es_{lab}" if lab.isidentifier() else f"es_spec{j + 1}"
        add(f"* {LABEL_ZH.get(lab, lab)}")
        add(regs[j](f"{keeps[j]} & _es_common"))
        add(f"estimates store {store}")
        if j == cur:
            add("generate byte _es_sample = e(sample)")
        L.extend(_test_block(prefixes[j], specs[j], results[j], "es_pretrend" if j == cur else f"{store}_pretrend"))
        add("")
    add("estimates restore es_current")
    add("")
    others = [j for j in order if j != cur]
    figs = [cur] + others
    stores = ["es_current"] + [f"es_{specs[j].get('label')}" if (specs[j].get("label") or "").isidentifier()
                               else f"es_spec{j + 1}" for j in others]
    L.extend(_figure([results[j] for j in figs], [specs[j] for j in figs], stores, [prefixes[j] for j in figs]))
    add("* 完成。")
    return "\n".join(L) + "\n"


def _figure(results: list[dict | None], specs: list[dict], stores: list[str], prefixes: list[str]) -> list[str]:
    if any(r and (r.get("withheld") or r.get("exploratory")) for r in results):
        return ["* ---- 6. 事件研究图 -------------------------------------------------------",
                "* 不画图：面板判定识别不足，不能生成一张看起来正常的事件研究图。", ""]
    return dofile_block(specs, stores, prefixes, dname=_dname) + [""]


def needed_vars(roles: dict, specs: list[dict]) -> list[str]:
    names: list[Any] = [roles["outcome"], roles["id"], roles["time"], roles["first_treat"], roles.get("treat")]
    for s in specs:
        names += [s.get("outcome"), *s["controls"], *s["absorb"], *s["cluster"]]
    return [n for n in dict.fromkeys(names) if n]

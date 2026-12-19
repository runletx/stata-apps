"""Table Kit do-file: at most MAX_ASSERTS value checks per export, stated as "已校验 X/Y" in the header and the
closing display, with an explicit partial-coverage note when a table is larger. Pure generator, no Stata.
"""

from __future__ import annotations

import re

import pytest

from stata_apps.kit import dofile as kd

pytestmark = pytest.mark.mock

SRC = {"kind": "none", "why": "test"}
ORIGIN = {"session_id": "s", "epoch": 1}


def _spec(kind: str, **kw) -> dict:
    return {"id": "t1", "kind": kind, "title": {"zh": "表", "en": "Table"},
            "provenance": {"source": "test", "stata_version": "18.0", "data": {}, "commands": ["tabstat x"]}, **kw}


def _count(text: str) -> int:
    return sum(1 for ln in text.splitlines() if ln.startswith("assert "))


def _coverage(text: str) -> tuple[int, int]:
    m = re.search(r"已校验 (\d+)/(\d+) 个", text)
    assert m, text[:800]
    return int(m.group(1)), int(m.group(2))


def _summary(nvars: int, stats: list[str]) -> dict:
    vars_ = [f"v{i}" for i in range(nvars)]
    rows = [{"key": v, "cells": {s: float(i + j) for j, s in enumerate(stats)}} for i, v in enumerate(vars_)]
    return _spec("table.grid", args={"stats": stats, "vars": vars_, "by": None}, rows=rows)


def test_small_summary_is_fully_checked():
    text = kd.build(_summary(6, ["mean", "sd", "n"]), rs=None, meta=None, source=SRC, origin=ORIGIN)
    assert _count(text) == 18 and _coverage(text) == (18, 18)
    assert "只覆盖" not in text and "没有核对" not in text


def test_summary_over_the_cap_says_it_is_partial():
    text = kd.build(_summary(100, ["mean", "sd", "min", "max", "n"]), rs=None, meta=None, source=SRC, origin=ORIGIN)
    assert _count(text) == kd.MAX_ASSERTS == 400
    assert _coverage(text) == (400, 500)
    assert "只覆盖前 400 个数字" in text and "其余 100 个没有核对" in text
    assert re.search(r'display as text "描述统计：已校验 400/500 个数字.*只覆盖部分数值', text)


def test_correlation_over_the_cap():
    k = 20
    cells = [[{"v": 0.5, "p": 0.01, "n": 100} for _ in range(k)] for _ in range(k)]
    spec = _spec("table.matrix", vars=[f"v{i}" for i in range(k)], method="pearson", cells=cells)
    text = kd.build(spec, rs=None, meta=None, source=SRC, origin=ORIGIN)
    total = 3 * k * (k + 1) // 2 - k   # lower triangle incl. diagonal, no p on the diagonal: 610
    assert _count(text) == 400 and _coverage(text) == (400, total) == (400, 610)
    assert "只覆盖前 400 个数字" in text


def _models(ncoef: list[int]) -> tuple[dict, dict]:
    models, coefs = [], []
    for i, n in enumerate(ncoef):
        key = f"m{i + 1}"
        models.append({"key": key, "cmd": "regress", "estimates_name": f"est{i + 1}", "label": {"en": f"({i + 1})"},
                       "cmdline": f"regress y x1-x{n}", "N": 1000 + i})
        coefs += [{"model": key, "eq": "", "raw_eq": "", "term": f"x{j}", "est": {"b": 0.1 * j, "se": 0.01}}
                  for j in range(1, n + 1)]
    return _spec("table.models", models=models), {"coefs": coefs}


def test_regression_fully_checked_with_n_per_model():
    spec, rs = _models([3, 5])
    text = kd.build(spec, rs=rs, meta=None, source=SRC, origin=ORIGIN)
    assert _coverage(text) == (16, 16)
    assert text.count("assert reldif(e(N)") == 2
    assert _count(text) == 16 + 2


def test_multi_model_regression_truncated_but_every_n_checked():
    spec, rs = _models([150, 150, 150])       # 900 coefficient / SE values
    text = kd.build(spec, rs=rs, meta=None, source=SRC, origin=ORIGIN)
    assert _coverage(text) == (400, 900)
    assert text.count("assert reldif(e(N)") == 3      # N of every model, outside the cap
    assert _count(text) == 400 + 3
    assert "只覆盖前 400 个系数和标准误数值" in text and "其余 500 个没有核对" in text
    # the third model is still estimated and stored, it just has no coefficient asserts left
    assert "estimates store est3" in text
    third = text.split("estimates store est3", 1)[1].split("display as text", 1)[0]
    assert "_b[" not in third

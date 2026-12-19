"""Argument checks for the Kit recipes (main process, no Stata).

Everything the user / model can pass ends up inside a fixed Stata code template, so only *checked* pieces
are allowed in:

* variable names: ``^[A-Za-z_][A-Za-z0-9_]{0,31}$`` (no wildcards, no varlist ranges); the worker also checks
  that they exist and are numeric;
* ``estimates store`` names: the same pattern, and the worker checks they are listed by ``estimates dir``;
* ``if``: a restricted expression -- variables, numbers, short double-quoted strings, comparison and logical
  operators, parentheses and missing values. No functions, macros (`` ` `` ``'`` ``$``), ``;``, comments or
  line breaks: complex conditions go into a marker variable built with ``stata_run`` first;
* size limits (rows, variables, models, groups).
"""

from __future__ import annotations

import re

NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,31}$")
RESERVED = {"_all", "_b", "_coef", "_cons", "_n", "_N", "_pi", "_pred", "_rc", "_se", "_skip", "byte", "double",
            "float", "if", "in", "int", "long", "using", "with", "str", "strL"}

MAX_SUMMARY_VARS = 100
MAX_GROUPS = 40
MAX_CORR_VARS = 30
MAX_MODELS = 12
MAX_TERMS = 600
MAX_IF_LEN = 400

# tabstat statistics offered as columns; value = tabstat keyword
SUMMARY_STATS = ["n", "mean", "sd", "min", "max", "p1", "p5", "p10", "p25", "p50", "p75", "p90", "p95", "p99",
                 "sum", "var", "cv", "semean", "skewness", "kurtosis", "iqr", "range"]
DEFAULT_SUMMARY_STATS = ["n", "mean", "sd", "min", "max"]


class KitInputError(ValueError):
    """Bad arguments: reported to the caller, nothing ran. ``zh``: the same message in Chinese for the panel."""

    def __init__(self, message: str, zh: str | None = None):
        super().__init__(message)
        self.zh = zh


def check_name(name: object, what: str = "variable") -> str:
    if not isinstance(name, str) or not NAME_RE.fullmatch(name) or name in RESERVED:
        raise KitInputError(f"{what} name {name!r} is not allowed (plain Stata names only: letters, digits and _, "
                            "at most 32 characters, no wildcards or ranges)")
    return name


def check_names(names: object, what: str = "variable", *, lo: int = 1, hi: int = MAX_SUMMARY_VARS) -> list[str]:
    if not isinstance(names, list) or not names:
        raise KitInputError(f"give at least {lo} {what} name(s)")
    out = [check_name(n, what) for n in names]
    if len(set(out)) != len(out):
        raise KitInputError(f"duplicate {what} names: {', '.join(sorted({n for n in out if out.count(n) > 1}))}")
    if not lo <= len(out) <= hi:
        raise KitInputError(f"between {lo} and {hi} {what}s are allowed (got {len(out)})")
    return out


_TOKEN_RE = re.compile(r"""
    (?P<ws>\s+)
  | (?P<str>"[^"`$\\\n\r]{0,80}")
  | (?P<num>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)
  | (?P<miss>\.[a-z]?(?![A-Za-z0-9_]))
  | (?P<name>[A-Za-z_][A-Za-z0-9_]{0,31})
  | (?P<op>==|!=|~=|>=|<=|[<>&|!~()])
""", re.X)


def check_if(cond: object) -> tuple[str | None, list[str]]:
    """Validate a restricted ``if`` condition. Returns (normalised text or None, variable names used)."""
    if cond is None:
        return None, []
    if not isinstance(cond, str):
        raise KitInputError("if_ must be a string")
    s = cond.strip()
    if s.lower().startswith("if "):
        s = s[3:].strip()
    if not s:
        return None, []
    if len(s) > MAX_IF_LEN:
        raise KitInputError(f"if_ condition is too long (max {MAX_IF_LEN} characters)")
    bad = [c for c in ("`", "'", "$", ";", "//", "/*", "\n", "\r", "\\") if c in s]
    if bad:
        raise KitInputError(f"if_ condition contains {bad[0]!r}: only variables, numbers, short quoted text, "
                            "comparisons, &, |, ! and parentheses are allowed. Build a marker variable with "
                            "stata_run for anything more complex.")
    pos, names, depth, prev = 0, [], 0, None
    while pos < len(s):
        m = _TOKEN_RE.match(s, pos)
        if m is None:
            raise KitInputError(f"if_ condition: unexpected text at {s[pos:pos + 12]!r} (functions, arithmetic and "
                                "macros are not allowed; build a marker variable with stata_run instead)")
        kind = m.lastgroup
        tok = m.group(kind)
        pos = m.end()
        if kind == "ws":
            continue
        if kind == "name":
            nxt = s[pos:].lstrip()
            if nxt.startswith("("):
                match = re.search(r"missing\(\s*(\w+)\s*\)", s, re.I)
                if match:
                    raise KitInputError(f"if_ condition: function calls not allowed. For numeric variables use "
                                        f"{match[1]} >= . or create a flag first / 不支持函数，数值变量请用 "
                                        f"{match[1]} >= . 或先生成标记变量")
                raise KitInputError(f"if_ condition: function calls ({tok}(...)) are not allowed")
            check_name(tok)
            names.append(tok)
        elif kind == "op" and tok == "(":
            depth += 1
        elif kind == "op" and tok == ")":
            depth -= 1
            if depth < 0:
                raise KitInputError("if_ condition: unbalanced parentheses")
        prev = kind
    if depth != 0:
        raise KitInputError("if_ condition: unbalanced parentheses")
    if prev == "op" and not s.endswith(")"):
        raise KitInputError("if_ condition ends with an operator")
    return re.sub(r"\s+", " ", s), sorted(set(names))


def check_stats(stats: object) -> list[str]:
    if stats is None:
        return list(DEFAULT_SUMMARY_STATS)
    if not isinstance(stats, list) or not stats:
        raise KitInputError("stats must be a non-empty list")
    out = []
    for st in stats:
        k = str(st).lower().strip()
        k = {"count": "n", "N": "n", "median": "p50", "se(mean)": "semean", "skew": "skewness", "kurt": "kurtosis",
             "variance": "var"}.get(k, k)
        if k not in SUMMARY_STATS:
            raise KitInputError(f"unknown statistic {st!r}; allowed: {', '.join(SUMMARY_STATS)} (median = p50)")
        if k not in out:
            out.append(k)
    return out


RECIPE_KEYS = {"summary": ("vars", "stats", "by", "sample", "if_"),
               "correlation": ("vars", "method", "sample", "correction", "if_"),
               "regression": ("estimates", "level", "labels")}


def validate_recipe(recipe: str, a: dict) -> dict:
    """Format checks before Stata runs (the worker checks existence and types again)."""
    out = {k: a.get(k) for k in RECIPE_KEYS[recipe]}
    if recipe == "summary":
        out["vars"] = check_names(out["vars"], hi=MAX_SUMMARY_VARS)
        out["stats"] = check_stats(out["stats"])
        if out["by"]:
            check_name(out["by"])
        out["sample"] = out["sample"] or "per-variable"
        if out["sample"] not in ("per-variable", "listwise"):
            raise KitInputError("summary: sample must be per-variable or listwise")
    elif recipe == "correlation":
        out["vars"] = check_names(out["vars"], lo=2, hi=MAX_CORR_VARS)
        out["method"] = out["method"] or "pearson"
        out["sample"] = out["sample"] or "pairwise"
        out["correction"] = out["correction"] or "none"
        if out["method"] not in ("pearson", "spearman") or out["sample"] not in ("pairwise", "listwise") or \
                out["correction"] not in ("none", "bonferroni", "sidak"):
            raise KitInputError("correlation: method pearson|spearman, sample pairwise|listwise, "
                                      "correction none|bonferroni|sidak")
    else:
        est = out["estimates"] or ["."]
        if not isinstance(est, list) or len(est) > MAX_MODELS:
            raise KitInputError(f"estimates: a list of at most {MAX_MODELS} names")
        for n in est:
            if n != ".":
                check_name(n, "estimates")
        out["estimates"] = est
        out["level"] = float(out["level"] or 95)
        if out["labels"] is not None and (not isinstance(out["labels"], list) or
                                          any(not isinstance(x, str) or len(x) > 60 for x in out["labels"])):
            raise KitInputError("model_labels: a list of short strings")
    if recipe in ("summary", "correlation"):
        out["if_"] = check_if(out["if_"])[0]
    return out

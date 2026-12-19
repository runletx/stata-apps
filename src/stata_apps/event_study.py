"""TWFE event-study estimation with reghdfe (runs inside the worker).

Design: temporary Frame (not tempvars)
--------------------------------------
We copy only the needed variables into a uniquely named temporary frame with
``frame put``, build the event-time dummies there, estimate there, and drop
the frame afterwards:

* the user's data is never sorted, never gets variables added or
  observations dropped;
* if anything fails half-way, everything is dropped together with the frame;
* we never assume the user's frame is called ``default``: ``c(frame)`` is
  recorded and restored.

Cost: one copy of the selected columns (all observations) in memory.

What is protected and how
-------------------------
* current frame: recorded via ``c(frame)``, restored in ``finally``;
* e(): ``_estimates hold <unique>, nullok`` before, ``_estimates unhold``
  after (success or failure);
* r(): ``_return hold`` / ``_return restore``;
* the temporary frame and temporary scalar are dropped in ``finally``.
Not protected: s() (Stata has no hold for it; reghdfe overwrites it).

Event time and endpoint definitions
-----------------------------------
Inputs: unit id ``i``, time ``t``, first treatment time ``g`` (missing for
never-treated units), window ``lead_min <= base <= -1 < 0 <= lag_max``.

* ``rel = t - g`` (missing for never-treated units; must be an integer).
* Never-treated units get 0 on every event-time dummy and **stay in the
  sample**; they are part of the reference group.
* There is no dummy for the base period; treated observations with
  ``rel == base`` form the rest of the reference group.
* ``endpoints="bin"`` (default): the endpoint dummies are *closed bins*:
  ``D_lead_min = 1{rel <= lead_min}`` and ``D_lag_max = 1{rel >= lag_max}``;
  interior dummies are ``1{rel == k}``. Every treated observation therefore
  has exactly one dummy equal to 1 unless ``rel == base``; out-of-window
  treated observations are never pooled with the reference group. The
  endpoint coefficients are averages over all binned relative periods
  (implicitly assuming a constant effect beyond the window).
* ``endpoints="trim"``: treated observations with ``rel < lead_min`` or
  ``rel > lag_max`` are excluded from the estimation sample (via an ``if``
  condition on the copy; nothing is dropped from the user's data).
  Never-treated observations are never trimmed. All dummies are
  ``1{rel == k}``.
* Showing fewer periods in a plot is a display matter and never changes the
  estimation (that is the front end's job, not a mode here).

The construction is self-checked: ``sample_composition.reference_other_treated``
counts treated observations in e(sample) with all dummies 0 and ``rel != base``;
it must be 0 in both modes.

Identification without never-treated units
------------------------------------------
Without never-treated units, ``rel = t - g`` is spanned by the unit and time
fixed effects, so if every relative period in the data has its own dummy
(i.e. the window covers all of them) one more dummy than the base is collinear
and reghdfe omits one. We do *not* silently accept that: the result carries
``identification.status = "underidentified"``, the extra normalised period(s)
and a warning (code ``UNDERIDENTIFIED``). With binned endpoints that still
contain several relative periods, the model is identified only through the
bin restriction (``identification.status = "identified_by_endpoint_restriction"``).
Either way a ``NO_NEVER_TREATED`` warning is attached. Conservative choice:
estimates are still returned, clearly labelled; a later version may refuse
instead.

Absorbing treatment
-------------------
``g`` must be constant within a unit. If a treatment indicator ``treat`` is
given, it must be 0/1 (missing allowed) and equal ``1{t >= g}`` (0 for
never-treated units) on every non-missing observation; on/off switching is an
error. Without ``treat`` only the constancy of ``g`` can be checked.

Fixed sample
------------
See :func:`fixed_sample`.
"""

from __future__ import annotations

import hashlib
import math
import re
import uuid
from collections import OrderedDict
from typing import Any

from .inspect_ops import _mx, _num

# --------------------------------------------------------------------------
# Provisional defaults (keep them here, in one place)
# --------------------------------------------------------------------------
DEFAULT_LEAD_MIN = -5
DEFAULT_LAG_MAX = 5
DEFAULT_BASE = -1
DEFAULT_ENDPOINTS = "bin"          # "bin" | "trim"
DEFAULT_LEVEL = 95.0
DEFAULT_ABSORB = "unit+time"       # absorb(id time) when absorb is not given
DEFAULT_CLUSTER = "unit"           # vce(cluster id) when cluster is not given
FEW_CLUSTERS_THRESHOLD = 40
FIXED_SAMPLE_MAX_ITER = 20
MAX_SPECS = 8
# Under-identified fits: coefficients are withheld unless the caller sets allow_underidentified=True
# (advanced switch, releases raw numbers labelled exploratory; never a plot). The panel shows the reasons
# and remedies instead of a plot.
DEFAULT_ALLOW_UNDERIDENTIFIED = False
SAMPLE_CACHE_SIZE = 40              # e(sample) key sets kept in the worker for sample-change messages

NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,31}$")
RESERVED_PREFIXES = ("__es_", "__sa_")
COMMON_KEYS = ("id", "time", "first_treat", "treat")


class ESInputError(ValueError):
    pass


# --------------------------------------------------------------------------
# Structured warnings
# --------------------------------------------------------------------------
_WARNINGS: dict[str, tuple[str, str, str]] = {
    # code: (severity, en, zh)
    "STAGGERED_ADOPTION": (
        "caution",
        "Staggered adoption: with heterogeneous effects across cohorts, TWFE event-study coefficients can be "
        "contaminated by other periods and cohorts (negative weights). Heterogeneity-robust estimators "
        "(did_imputation, csdid, eventstudyinteract) are planned for v0.2.",
        "处理时间是交错的：如果不同批次的处理效应不一样，TWFE 事件研究的系数可能混进其他期和其他批次的效应"
        "（甚至出现负权重）。稳健的估计方法（did_imputation、csdid、eventstudyinteract）计划在 v0.2 提供。"),
    "NO_NEVER_TREATED": (
        "caution",
        "No never-treated units in the estimation sample: the comparison group consists only of not-yet-treated "
        "(and out-of-window) observations, and the fully dynamic TWFE specification is not identified beyond "
        "the base period without an additional restriction (see identification).",
        "估计样本里没有从未处理的个体：对照组只有尚未处理（和窗口外）的观测；除了基期以外，"
        "完全动态的 TWFE 设定还需要额外的约束才能识别（见 identification 字段）。"),
    "UNDERIDENTIFIED": (
        "error",
        "Under-identified: reghdfe dropped event-time dummies that are collinear with the fixed effects "
        "(typically: no never-treated units, periods observed only after every cohort is treated, or an empty "
        "base period). The remaining coefficients are relative to the base period AND these extra normalised "
        "periods; which period gets dropped depends on variable order, so do not interpret them as usual.",
        "识别不足：reghdfe 因为和固定效应共线删掉了额外的事件期虚拟变量（常见原因：没有从未处理组、"
        "某些期只在所有批次都已处理之后才出现、基期没有观测）。剩下的系数是相对于基期和这些被额外归一化的期数的，"
        "删掉哪一期取决于变量顺序，不能按通常的含义解读。"),
    "IDENTIFIED_BY_BINNING": (
        "caution",
        "Without never-treated units the model is identified only through the endpoint bins (the assumption "
        "that effects are constant within each binned endpoint). Results can be sensitive to the window.",
        "没有从未处理组时，模型只是靠端点合并（假设合并进端点的各期效应相同）才得以识别，结果可能对窗口的选择很敏感。"),
    "OMITTED_PERIODS": (
        "caution",
        "Some event-time coefficients were omitted (no observations in the estimation sample, or collinear).",
        "有事件期系数被省略了（估计样本里没有观测，或者共线）。"),
    "BASE_PERIOD_EMPTY": (
        "caution",
        "The base period has no observations in the estimation sample; the reference group is then only "
        "never-treated observations. Coefficients do not have the usual 'relative to period base' meaning.",
        "基期在估计样本里没有观测，参照组只剩下从未处理的观测，系数不再是通常意义上「相对于基期」的结果。"),
    "FEW_CLUSTERS": (
        "caution",
        f"Fewer than {FEW_CLUSTERS_THRESHOLD} clusters: cluster-robust standard errors may be unreliable; "
        "consider wild cluster bootstrap.",
        f"聚类数少于 {FEW_CLUSTERS_THRESHOLD}：聚类稳健标准误可能不可靠，可以考虑 wild cluster bootstrap。"),
    "PRETREND_NOT_PROOF": (
        "info",
        "The null that the pre-period coefficients are jointly zero is not rejected, but this does not mean "
        "parallel trends hold.",
        "未拒绝前期系数联合为零的原假设，但这不等于平行趋势成立。"),
    "PRETREND_SIGNIFICANT": (
        "caution",
        "There are significant pre-period differences; interpret causal effects with caution.",
        "存在显著的前期差异，解释因果效应时需谨慎。"),
    "PRETREND_UNAVAILABLE": (
        "info",
        "Pre-trend test: N/A (see detail for the reason).",
        "前期趋势检验：N/A（原因见 detail）。"),
    "ABSORBING_ASSUMED": (
        "caution",
        "No treatment indicator was given: absorbing treatment is assumed by default, and treatment reversal "
        "cannot be checked.",
        "默认采用吸收型处理假设，无法检验处理撤销（没有提供处理指示变量）。"),
    "PRETREND_TEST_FAILED": (
        "caution", "The joint pre-trend test could not be computed.", "前期联合检验没有算出来。"),
    "PANEL_NOT_UNIQUE": (
        "caution", "The unit and time variables do not uniquely identify observations.",
        "个体和时间变量不能唯一标识观测，请检查面板结构。"),
    "MISSING_ID_TIME": (
        "info", "Observations with missing unit or time were excluded.",
        "个体或时间缺失的观测被排除了。"),
    "SINGLETONS_DROPPED": (
        "info", "reghdfe dropped singleton observations (fixed-effect groups with one observation).",
        "reghdfe 剔除了 singleton 观测（固定效应组里只有一个观测）。"),
    "TRIMMED": (
        "info", "Treated observations outside the window were excluded from the estimation sample (trim).",
        "窗口外的处理组观测被排除出估计样本（trim）。"),
    "FIXED_SAMPLE_NOT_ACHIEVED": (
        "error",
        "Fixed sample NOT achieved: after the maximum number of iterations the estimation samples of the "
        "specifications still differ from the common sample.",
        "固定样本未实现：迭代到上限后，各规格的估计样本仍然和共同样本不一致。"),
    "FIXED_SAMPLE_ITERATED": (
        "info",
        "Re-estimating on the common sample created new singletons; the common sample was shrunk iteratively "
        "until every specification used exactly the same observations.",
        "在共同样本上重跑时出现了新的 singleton，共同样本经过迭代缩小，直到每个规格用的观测完全相同。"),
}


def _warn(warnings: list[dict], code: str, detail: Any = None) -> None:
    sev, en, zh = _WARNINGS[code]
    w = {"code": code, "severity": sev, "en": en, "zh": zh}
    if detail is not None:
        w["detail"] = detail
    if not any(x["code"] == code and x.get("detail") == detail for x in warnings):
        warnings.append(w)


# --------------------------------------------------------------------------
# Validation (pure Python)
# --------------------------------------------------------------------------
def _check_name(role: str, name: Any) -> str:
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise ESInputError(f"{role}: {name!r} is not a valid Stata variable name")
    if name.startswith(RESERVED_PREFIXES):
        raise ESInputError(f"{role}: names starting with {RESERVED_PREFIXES} are reserved by stata-apps")
    return name


def _check_exists(role: str, name: str, *, numeric: bool = True) -> None:
    from sfi import Data  # type: ignore[import-not-found]

    try:
        idx = Data.getVarIndex(name)
    except Exception:  # noqa: BLE001
        raise ESInputError(f"{role}: variable {name!r} not found in frame {_mx('`c(frame)' + chr(39))!r}") from None
    real = Data.getVarName(idx)
    if real != name:  # Stata would accept an abbreviation; we do not
        raise ESInputError(f"{role}: {name!r} is an abbreviation of {real!r}; use the full name")
    if numeric and Data.isVarTypeStr(idx):
        raise ESInputError(f"{role}: {name!r} is a string variable; a numeric variable is required")


def _dummy_name(k: int) -> str:
    return f"__es_m{-k}" if k < 0 else f"__es_p{k}"


def validate(args: dict) -> dict:
    """Pure-Python validation of the structured parameters (no Stata needed)."""
    p: dict[str, Any] = {}
    for role in ("outcome", "id", "time", "first_treat"):
        p[role] = _check_name(role, args.get(role))
    p["treat"] = _check_name("treat", args["treat"]) if args.get("treat") is not None else None
    p["controls"] = [_check_name("controls", c) for c in (args.get("controls") or [])]
    absorb = args.get("absorb")
    p["absorb"] = [_check_name("absorb", c) for c in (absorb if absorb is not None else [p["id"], p["time"]])]
    cluster = args.get("cluster")
    p["cluster"] = [_check_name("cluster", c) for c in (cluster if cluster is not None else [p["id"]])]
    if not p["cluster"]:
        raise ESInputError("cluster: at least one clustering variable is required")
    if len(p["cluster"]) > 2:
        raise ESInputError("cluster: at most two clustering variables are supported")
    endpoints = args.get("endpoints") or DEFAULT_ENDPOINTS
    try:
        lo = int(args["lead_min"] if args.get("lead_min") is not None else DEFAULT_LEAD_MIN)
        hi = int(args["lag_max"] if args.get("lag_max") is not None else DEFAULT_LAG_MAX)
        base = int(args["base"] if args.get("base") is not None else DEFAULT_BASE)
        level = float(args["level"] if args.get("level") is not None else DEFAULT_LEVEL)
    except (TypeError, ValueError):
        raise ESInputError("lead_min, lag_max, base must be integers and level a number") from None
    if not (-50 <= lo <= -1 and 0 <= hi <= 50):
        raise ESInputError("window must satisfy -50 <= lead_min <= -1 and 0 <= lag_max <= 50")
    if not (lo <= base <= -1):
        raise ESInputError("base must be a pre-period inside the window (lead_min <= base <= -1)")
    if endpoints not in ("bin", "trim"):
        raise ESInputError("endpoints must be 'bin' or 'trim'")
    if base == lo and endpoints == "bin":
        # the bin would pool every earlier period into the reference group (caught by the self-check before)
        raise ESInputError("base cannot be the binned endpoint lead_min (with endpoints='bin' the window must "
                           "start at -2 or earlier); widen the window or use endpoints='trim'")
    if not (50 <= level < 100):
        raise ESInputError("level must be in [50, 100)")
    if p["outcome"] in p["controls"]:
        raise ESInputError("the outcome cannot also be a control")
    label = args.get("label")
    if label is not None and (not isinstance(label, str) or len(label) > 80):
        raise ESInputError("label must be a string of at most 80 characters")
    p.update(lead_min=lo, lag_max=hi, base=base, level=level, endpoints=endpoints, label=label)
    return p


def validate_fixed(args: dict) -> tuple[dict, list[dict]]:
    """Validate a fixed-sample request: shared panel definition + list of specifications."""
    specs = args.get("specs")
    if not isinstance(specs, list) or not (2 <= len(specs) <= MAX_SPECS):
        raise ESInputError(f"specs must be a list of 2 to {MAX_SPECS} specifications")
    common = {k: args.get(k) for k in COMMON_KEYS}
    out = []
    for j, s in enumerate(specs):
        if not isinstance(s, dict):
            raise ESInputError(f"specs[{j}] must be an object")
        clash = [k for k in COMMON_KEYS if k in s and s[k] is not None and s[k] != common[k]]
        if clash:
            raise ESInputError(f"specs[{j}]: {clash} must be set once for all specifications, not per spec")
        p = validate({**s, **common, "outcome": s.get("outcome", args.get("outcome"))})
        if p["label"] is None:
            p["label"] = f"spec{j + 1}"
        out.append(p)
    return validate({**common, "outcome": out[0]["outcome"]}), out


# --------------------------------------------------------------------------
# Small Stata helpers
# --------------------------------------------------------------------------
def _count(worker, cond: str) -> int:
    from sfi import Scalar  # type: ignore[import-not-found]

    worker.q(f"quietly count if {cond}")
    return int(Scalar.getValue("r(N)"))


def _int_mx(expr: str) -> int:
    return int(float(_mx(expr)))


def _find_col(colnames: list[str], name: str) -> int | None:
    for j, c in enumerate(colnames):
        if c == name or c.endswith("." + name):
            return j
    return None


def _scal(name: str):
    from sfi import Scalar  # type: ignore[import-not-found]

    return _num(Scalar.getValue(name))


# --------------------------------------------------------------------------
# Protected copy
# --------------------------------------------------------------------------
class _Protected:
    """Context manager: hold r()/e(), copy ``needed`` into a temp frame, restore everything after."""

    def __init__(self, worker, needed: list[str]):
        self.w = worker
        self.needed = needed
        tag = uuid.uuid4().hex[:10]
        self.frame, self.ehold, self.rhold, self.tsc = (f"__sa_es_{tag}", f"__sa_eh_{tag}",
                                                        f"__sa_rh_{tag}", f"__sa_t_{tag}")
        self.state = {"r_held": False, "e_held": False, "frame_created": False}
        self.orig_frame = None

    def __enter__(self):
        self.orig_frame = _mx("`c(frame)'")
        self.w.q(f"_return hold {self.rhold}")
        self.state["r_held"] = True
        self.w.q(f"_estimates hold {self.ehold}, nullok")
        self.state["e_held"] = True
        self.w.q(f"frame put {' '.join(self.needed)}, into({self.frame})")
        self.state["frame_created"] = True
        self.w.q(f"frame change {self.frame}")
        return self

    def __exit__(self, *exc):
        steps = [f"capture scalar drop {self.tsc}", f"frame change {self.orig_frame}"]
        if self.state["frame_created"]:
            steps.append(f"capture frame drop {self.frame}")
        if self.state["e_held"]:
            steps.append(f"_estimates unhold {self.ehold}")
        if self.state["r_held"]:
            steps.append(f"_return restore {self.rhold}")
        errs = []
        for s in steps:
            r = self.w.run_capture(s, echo=False, limit=2000)
            if r["rc"]:
                errs.append(f"{s}: r({r['rc']}) {r['error']}")
        if errs:
            import logging

            logging.getLogger("stata_apps.es").error("cleanup problems: %s", errs)
        return False


def _needed(*specs: dict) -> list[str]:
    names: list[str] = []
    for p in specs:
        names += [p["outcome"], p["id"], p["time"], p["first_treat"], *([p["treat"]] if p["treat"] else []),
                  *p["controls"], *p["absorb"], *p["cluster"]]
    return list(dict.fromkeys(names))


def _check_all_exist(*specs: dict) -> None:
    for p in specs:
        for role in ("outcome", "id", "time", "first_treat"):
            _check_exists(role, p[role])
        if p["treat"]:
            _check_exists("treat", p["treat"])
        for role in ("controls", "absorb", "cluster"):
            for v in p[role]:
                _check_exists(role, v)


# --------------------------------------------------------------------------
# Panel preparation (once per temp frame)
# --------------------------------------------------------------------------
def _prepare_panel(worker, p: dict, warnings: list[dict]) -> dict:
    """Stable obs id, absorbing-treatment checks, relative time. Runs in the temp frame."""
    i, t, g, d = p["id"], p["time"], p["first_treat"], p["treat"]
    # Stable observation id: position in the user's frame at the time of the call (the copy keeps order).
    worker.q("quietly gen long __es_obs = _n")
    n_input = _int_mx("`c(N)'")
    worker.q(f"quietly drop if missing({i}) | missing({t})")
    n_dropped = n_input - _int_mx("`c(N)'")
    if n_dropped:
        _warn(warnings, "MISSING_ID_TIME", {"n_obs": n_dropped})

    r = worker.run_capture(f"by {i} ({g}), sort: assert {g}[1] == {g}[_N]", echo=False, limit=2000)
    if r["rc"] == 9:
        worker.q(f"quietly by {i} ({g}): gen byte __es_bad = {g}[1] != {g}[_N]")
        bad = _bad_ids(worker, i, "__es_bad")
        raise ESInputError(f"first_treat {g!r} varies within {i!r} (e.g. {i} = {bad}): only absorbing treatment "
                           "with one first-treatment time per unit is supported")
    if r["rc"]:
        raise ESInputError(f"checking {g!r} within {i!r} failed: {r['error']}")
    if d:
        n_badval = _count(worker, f"!missing({d}) & !inlist({d}, 0, 1)")
        if n_badval:
            raise ESInputError(f"treat {d!r} must be 0/1 (or missing); {n_badval} observations have other values")
        worker.q(f"quietly gen byte __es_bad = !missing({d}) & ({d} != (!missing({g}) & {t} >= {g}))")
        if _count(worker, "__es_bad"):
            worker.q(f"quietly bysort {i}: egen byte __es_badu = max(__es_bad)")
            bad = _bad_ids(worker, i, "__es_badu")
            raise ESInputError(
                f"treatment {d!r} is not absorbing or does not match first_treat {g!r} (requires {d} = 1 exactly "
                f"when {t} >= {g}, and 0 for never-treated units); offending units: {i} = {bad}")
        worker.q("drop __es_bad")
    else:
        _warn(warnings, "ABSORBING_ASSUMED")
    if _count_dup(worker, i, t):
        _warn(warnings, "PANEL_NOT_UNIQUE")

    worker.q(f"quietly gen double __es_rel = {t} - {g}")
    if _count(worker, "!missing(__es_rel) & __es_rel != round(__es_rel)"):
        raise ESInputError(f"{t} - {g} is not an integer for some observations; event time must be integer")
    worker.q(f"quietly egen byte __es_tag = tag({i})")
    n_never = _count(worker, f"__es_tag & missing({g})")
    n_treated = _count(worker, f"__es_tag & !missing({g})")
    cohorts = sorted({v for v in _values(g, "__es_tag") if v is not None})
    rel_vals = _values("__es_rel", None)
    rel_range = [min(rel_vals), max(rel_vals)] if rel_vals else None
    return {"n_units_never_treated": n_never, "n_units_treated": n_treated, "cohorts": cohorts,
            "rel_range": rel_range, "dropped_missing_id_or_time": n_dropped}


def _count_dup(worker, i: str, t: str) -> int:
    r = worker.run_capture(f"isid {i} {t}", echo=False, limit=2000)
    return 1 if r["rc"] else 0


def _bad_ids(worker, i: str, flag: str, limit: int = 10) -> list:
    from sfi import Data  # type: ignore[import-not-found]

    # flag is constant within unit: take the first observation of each flagged unit
    worker.q(f"quietly bysort {i}: gen byte __es_bt = (_n == 1) & {flag}")
    vals = Data.get(i, selectvar="__es_bt")
    worker.q("drop __es_bt")
    out = [v[0] if isinstance(v, list) else v for v in vals]
    return [int(v) if isinstance(v, float) and v.is_integer() else v for v in out[:limit]]


def _values(var: str, selectvar: str | None) -> list:
    from sfi import Data, Missing  # type: ignore[import-not-found]

    vals = Data.get(var, selectvar=selectvar) if selectvar else Data.get(var)
    out = []
    for v in vals:
        v = v[0] if isinstance(v, list) else v
        if v is None or Missing.isMissing(v):
            continue
        out.append(int(v) if float(v).is_integer() else v)
    return out


# --------------------------------------------------------------------------
# Dummies and one reghdfe fit (in the temp frame)
# --------------------------------------------------------------------------
def _build(worker, p: dict) -> dict:
    """(Re)build ``__es_keep`` and the event-time dummies for spec ``p``."""
    lo, hi, base = p["lead_min"], p["lag_max"], p["base"]
    worker.q("capture drop __es_m* __es_p* __es_keep")
    if p["endpoints"] == "trim":
        worker.q(f"quietly gen byte __es_keep = missing(__es_rel) | inrange(__es_rel, {lo}, {hi})")
    else:
        worker.q("quietly gen byte __es_keep = 1")
    n_trimmed = _count(worker, "!__es_keep")
    periods = [k for k in range(lo, hi + 1) if k != base]
    defs = {}
    for k in periods:
        if p["endpoints"] == "bin" and k == lo:
            cond, label = f"__es_rel <= {k}", f"rel <= {k}"
        elif p["endpoints"] == "bin" and k == hi:
            cond, label = f"__es_rel >= {k}", f"rel >= {k}"
        else:
            cond, label = f"__es_rel == {k}", f"rel == {k}"
        name = _dummy_name(k)
        # never-treated: __es_rel missing -> dummy = 0 (kept in the sample)
        worker.q(f"quietly gen byte {name} = !missing(__es_rel) & {cond}")
        worker.q(f'label variable {name} "{label}"')
        defs[k] = label
    return {"periods": periods, "dummies": [_dummy_name(k) for k in periods], "defs": defs, "n_trimmed": n_trimmed}


def _command(p: dict, dummies: list[str], if_cond: str | None) -> str:
    absorb = f"absorb({' '.join(p['absorb'])})" if p["absorb"] else "noabsorb"
    ctrl = (" " + " ".join(p["controls"])) if p["controls"] else ""
    ifc = f" if {if_cond}" if if_cond else ""
    return (f"reghdfe {p['outcome']} {' '.join(dummies)}{ctrl}{ifc}, "
            f"{absorb} vce(cluster {' '.join(p['cluster'])})")


def _fit(worker, tsc: str, p: dict, panel: dict, bld: dict, *, extra_if: str | None = None,
         mark: str | None = None, with_output: bool = True) -> dict:
    from sfi import Matrix  # type: ignore[import-not-found]

    warnings: list[dict] = []
    lo, hi, base = p["lead_min"], p["lag_max"], p["base"]
    # bin mode keeps every observation: no if condition, so the command can be rerun verbatim on a copy
    conds = (["__es_keep"] if p["endpoints"] == "trim" else []) + ([extra_if] if extra_if else [])
    if_cond = " & ".join(conds) or None
    cmd = _command(p, bld["dummies"], if_cond)
    reg = worker.run_capture(cmd, echo=False, limit=20000)
    if reg["rc"]:
        hint = ("; reghdfe (and ftools) are community commands: install them with `ssc install ftools` and "
                "`ssc install reghdfe`" if reg["rc"] == 199 and "reghdfe" in (reg["error"] or "") else "")
        raise RuntimeError(f"reghdfe failed with r({reg['rc']}): {reg['error']}{hint}")

    colnames = Matrix.getColNames("e(b)")
    b = Matrix.get("e(b)")[0]
    V = Matrix.get("e(V)")
    df_r = _scal("e(df_r)")
    if df_r is None or df_r <= 0:
        raise RuntimeError("e(df_r) is missing or non-positive; cannot form t-based confidence intervals")
    alpha = (1 - p["level"] / 100) / 2
    worker.q(f"scalar {tsc} = invttail(e(df_r), {alpha!r})")
    tcrit = float(_scal(tsc))
    inference = {
        "dist": "t", "df_r": df_r, "level": p["level"], "t_crit": tcrit,
        "vce": _mx("`e(vce)'"), "vcetype": _mx("`e(vcetype)'"), "clustvar": _mx("`e(clustvar)'"),
        "N_clust": _scal("e(N_clust)"),
        "N_clust_by_var": {v: _scal(f"e(N_clust{j + 1})") for j, v in enumerate(p["cluster"])}
        if len(p["cluster"]) > 1 else None,
        "note": "CI = b +/- invttail(df_r, (1-level/100)/2) * se; recompute t_crit from df_r for other levels.",
    }
    N = int(_scal("e(N)"))
    if mark:
        worker.q(f"capture drop {mark}")
        worker.q(f"quietly gen byte {mark} = e(sample)")

    coefs, omitted, omitted_reason = [], [], {}
    for k in bld["periods"]:
        name = _dummy_name(k)
        n_in = _count(worker, f"e(sample) & {name}")
        row: dict[str, Any] = {"rel_time": k, "var": name, "definition": bld["defs"][k],
                               "n_obs_with_dummy": _count(worker, f"__es_keep & {name}"),
                               "n_obs_in_sample": n_in,
                               "binned": p["endpoints"] == "bin" and k in (lo, hi) and k != base}
        idx = _find_col(colnames, name)
        if idx is None or colnames[idx] != name or V[idx][idx] == 0:
            reason = "no_obs" if n_in == 0 else "collinear"
            row.update(coef=None, se=None, ci_low=None, ci_high=None, omitted=True, omitted_reason=reason)
            omitted.append(k)
            omitted_reason[k] = reason
        else:
            se = math.sqrt(V[idx][idx])
            row.update(coef=b[idx], se=se, ci_low=b[idx] - tcrit * se, ci_high=b[idx] + tcrit * se, omitted=False)
        coefs.append(row)
    control_coefs = {}
    for c in p["controls"]:
        idx = _find_col(colnames, c)
        if idx is not None and colnames[idx] == c and V[idx][idx] > 0:
            control_coefs[c] = {"coef": b[idx], "se": math.sqrt(V[idx][idx]), "omitted": False}
        else:
            control_coefs[c] = {"coef": None, "se": None, "omitted": True}

    g = p["first_treat"]
    comp = {
        "never_treated_obs": _count(worker, f"e(sample) & missing({g})"),
        "treated_obs": _count(worker, f"e(sample) & !missing({g})"),
        "base_period_obs": _count(worker, f"e(sample) & __es_rel == {base}"),
        # self-check: treated, not base, but every dummy 0 -> would be (wrongly) in the reference group
        "reference_other_treated": _count(
            worker, f"e(sample) & !missing(__es_rel) & __es_rel != {base} & "
                    + "(" + " + ".join(bld["dummies"]) + ") == 0"),
        "never_treated_obs_available": _count(worker, f"__es_keep & missing({g})"),
    }
    if comp["reference_other_treated"]:
        raise RuntimeError(f"internal check failed: {comp['reference_other_treated']} treated observations "
                           "outside the base period have no event-time dummy")
    n_never_units = _count(worker, f"e(sample) & missing({g}) & __es_tag") if comp["never_treated_obs"] else 0

    # Identification
    collinear = [k for k in omitted if omitted_reason[k] == "collinear"]
    ident: dict[str, Any] = {"never_treated_in_sample": comp["never_treated_obs"] > 0,
                             "extra_normalized_periods": [], "status": "identified"}
    # Any event-time dummy dropped as collinear is an extra (arbitrary) normalisation, whatever the cause:
    # no never-treated units, an empty base period (dummies then sum to 1 within treated units), ...
    if collinear:
        ident.update(status="underidentified", extra_normalized_periods=collinear)
        _warn(warnings, "UNDERIDENTIFIED", {"extra_normalized_periods": collinear})
    if comp["never_treated_obs"] == 0:
        _warn(warnings, "NO_NEVER_TREATED")
        if not collinear and p["endpoints"] == "bin":
            ident["status"] = "identified_by_endpoint_restriction"
            _warn(warnings, "IDENTIFIED_BY_BINNING")
    if omitted:
        _warn(warnings, "OMITTED_PERIODS", {"periods": omitted, "reasons": {str(k): v for k, v in omitted_reason.items()}})
    if comp["base_period_obs"] == 0:
        _warn(warnings, "BASE_PERIOD_EMPTY", {"base": base})
    nclust = inference["N_clust"]
    if nclust is not None and nclust < FEW_CLUSTERS_THRESHOLD:
        _warn(warnings, "FEW_CLUSTERS", {"N_clust": nclust, "threshold": FEW_CLUSTERS_THRESHOLD})
    nsing = _scal("e(num_singletons)")
    if nsing:
        _warn(warnings, "SINGLETONS_DROPPED", {"n_obs": nsing})
    if bld["n_trimmed"]:
        _warn(warnings, "TRIMMED", {"n_obs": bld["n_trimmed"]})
    if len(panel["cohorts"]) > 1:
        _warn(warnings, "STAGGERED_ADOPTION", {"cohorts": panel["cohorts"]})

    lead_ks = [k for k in bld["periods"] if k < 0 and k not in omitted]
    pretrend = None
    pt_status, pt_reason = "unavailable", None
    if not [k for k in bld["periods"] if k < 0]:
        pt_reason = {"code": "NO_LEADS", "en": "the window has no pre-period other than the base period",
                     "zh": "窗口里除了基期以外没有前期"}
    elif not lead_ks:
        pt_reason = {"code": "LEADS_OMITTED", "en": "every pre-period coefficient was omitted",
                     "zh": "所有前期系数都被省略了"}
    else:
        leads = [_dummy_name(k) for k in lead_ks]
        tr = worker.run_capture(f"test {' '.join(leads)}", echo=False, limit=4000)
        pval = _scal("r(p)") if tr["rc"] == 0 else None
        if tr["rc"] == 0 and pval is not None:
            alpha_pt = 1 - p["level"] / 100
            significant = pval < alpha_pt
            pretrend = {"vars": leads, "rel_times": lead_ks, "F": _scal("r(F)"), "df": _scal("r(df)"),
                        "df_r": _scal("r(df_r)"), "p": pval, "alpha": alpha_pt, "significant": significant,
                        "note": "Failing to reject is not evidence that parallel trends hold."}
            # Rule: three states, never "passed".
            pt_status = "significant" if significant else "not_significant"
            _warn(warnings, "PRETREND_SIGNIFICANT" if significant else "PRETREND_NOT_PROOF",
                  {"p": pval, "alpha": alpha_pt})
        else:
            pt_reason = {"code": "TEST_FAILED", "en": f"test failed: {tr['error'] or 'p is missing'}",
                         "zh": f"检验没有算出来：{tr['error'] or 'p 值缺失'}"}
            _warn(warnings, "PRETREND_TEST_FAILED", {"error": tr["error"]})
    if pt_status == "unavailable" and pt_reason and pt_reason["code"] != "TEST_FAILED":
        _warn(warnings, "PRETREND_UNAVAILABLE", pt_reason)

    res = {
        "label": p["label"],
        "command": cmd.replace(f" if {if_cond}", " if <fixed sample>") if extra_if else cmd,
        "stata_command": cmd,
        "spec": {k: v for k, v in p.items()},
        "coefficients": coefs,
        "controls": control_coefs,
        "N": N,
        "N_clust": nclust,
        "num_singletons": nsing,
        "df_r": df_r,
        "level": p["level"],
        "t_crit": tcrit,
        "inference": inference,
        "r2": _scal("e(r2)"),
        "omitted_periods": omitted,
        "omitted_reasons": {str(k): v for k, v in omitted_reason.items()},
        "n_base_period_obs": comp["base_period_obs"],
        "n_units_never_treated_in_sample": n_never_units,
        "sample_composition": comp,
        "identification": ident,
        "pretrend_test": pretrend,
        "pretrend_status": pt_status,
        "pretrend_unavailable_reason": pt_reason,
        "n_trimmed": bld["n_trimmed"],
        "warnings": warnings,
    }
    if with_output:
        res["reghdfe_output"] = reg["output"]
    return res


def _construction(p: dict, panel: dict, bld: dict) -> dict:
    return {
        "rel_time": f"{p['time']} - {p['first_treat']}",
        "never_treated_rule": f"{p['first_treat']} missing -> all event-time dummies = 0 (kept)",
        "endpoints": p["endpoints"],
        "endpoint_rule": ("bin: D_lead_min = 1{rel <= lead_min}, D_lag_max = 1{rel >= lag_max}"
                          if p["endpoints"] == "bin" else
                          "trim: treated obs with rel outside [lead_min, lag_max] excluded; never-treated kept"),
        "base": p["base"],
        "dummies": bld["defs"],
        "dropped_missing_id_or_time": panel["dropped_missing_id_or_time"],
        "n_trimmed": bld["n_trimmed"],
        "rel_range_in_data": panel["rel_range"],
        "cohorts": panel["cohorts"],
    }


# --------------------------------------------------------------------------
# Under-identification gate and remedies
# --------------------------------------------------------------------------
_REMEDIES: dict[str, tuple[str, str]] = {
    "ADD_NEVER_TREATED": (
        "Include never-treated units (first_treat missing) in the data, so the time effects are identified "
        "from units that are never treated.",
        "在数据里加入从未处理的个体（首次处理时间为缺失），让时间效应可以用从未处理组识别。"),
    "NARROW_WINDOW_BIN": (
        "Narrow the event window and keep endpoints = bin, so the endpoint bins absorb the periods that are "
        "only observed after every cohort is treated.",
        "缩窄事件窗口并保持端点合并（bin），让只在所有批次都处理之后才出现的期数并进端点。"),
    "USE_BIN": (
        "Switch endpoints from trim to bin: trimming removes the out-of-window treated observations that "
        "otherwise pin down the extra periods.",
        "把端点处理从 trim 改成 bin：trim 去掉了窗口外的处理组观测，而它们原本可以帮助识别这些期。"),
    "CHANGE_BASE": (
        "Choose a base period that has observations in the estimation sample (the current base period is empty).",
        "换一个在估计样本里有观测的基期（当前基期没有观测）。"),
    "CHECK_DATA": (
        "Check which relative periods are observed for which cohorts (tabulate time - first_treat by cohort).",
        "检查每个批次分别观测到哪些相对期（按批次列出 时间 − 首次处理时间 的分布）。"),
}


def _remedies(res: dict) -> list[dict]:
    codes = []
    comp = res["sample_composition"]
    if comp["never_treated_obs"] == 0:
        codes.append("ADD_NEVER_TREATED")
    if comp["base_period_obs"] == 0:
        codes.append("CHANGE_BASE")
    if res["spec"]["endpoints"] == "trim":
        codes.append("USE_BIN")
    codes += ["NARROW_WINDOW_BIN", "CHECK_DATA"]
    return [{"code": c, "en": _REMEDIES[c][0], "zh": _REMEDIES[c][1]} for c in dict.fromkeys(codes)]


def _gate(res: dict, allow: bool) -> None:
    """Withhold the estimates of an under-identified fit unless ``allow`` (advanced switch)."""
    ident = res["identification"]
    res["withheld"] = False
    if ident["status"] != "underidentified":
        res["plot_allowed"] = True
        return
    ident["remedies"] = _remedies(res)
    # Rule: an under-identified fit never yields a normal-looking event-study plot. The
    # advanced switch only releases the raw numbers and diagnostics, explicitly labelled as exploratory.
    res["plot_allowed"] = False
    # the joint pre-trend test of an under-identified fit is an artefact of the extra normalisation
    if res.get("pretrend_test") is not None:
        if allow:
            res["exploratory_pretrend_test"] = res["pretrend_test"]
        res["pretrend_test"] = None
        res["pretrend_withheld"] = True
    res["pretrend_status"] = "unavailable"
    res["pretrend_unavailable_reason"] = {"code": "UNDERIDENTIFIED", "en": "the model is under-identified",
                                          "zh": "模型识别不足"}
    res["warnings"] = [w for w in res["warnings"] if w["code"] not in ("PRETREND_NOT_PROOF", "PRETREND_SIGNIFICANT")]
    if allow:
        res["exploratory"] = True
        return
    res["withheld"] = True
    for c in res["coefficients"]:
        if not c["omitted"]:
            c.update(coef=None, se=None, ci_low=None, ci_high=None)
        c["withheld"] = True
    for c in res["controls"].values():
        c.update(coef=None, se=None)


def _cache(worker) -> OrderedDict:
    c = getattr(worker, "_es_sample_cache", None)
    if c is None:
        c = OrderedDict()
        worker._es_sample_cache = c
    return c


def _sample_keys(worker, i: str, t: str, mark: str) -> frozenset:
    from sfi import Data  # type: ignore[import-not-found]

    rows = Data.get([i, t], selectvar=mark) if _count(worker, mark) else []
    return frozenset((r[0], r[1]) for r in rows)


def _sample_info(worker, keys: frozenset, token: str | None, compare_to: list | None) -> dict:
    """Remember e(sample) by (unit, time) and describe how it differs from earlier samples."""
    h = hashlib.sha1(repr(sorted(keys)).encode()).hexdigest()[:16]
    cache = _cache(worker)
    out: dict[str, Any] = {"key": "unit+time", "n": len(keys), "hash": h, "token": token, "compare": {}}
    for ref in compare_to or []:
        if not isinstance(ref, str):
            continue
        other = cache.get(ref)
        if other is None:
            out["compare"][ref] = {"available": False}
        else:
            out["compare"][ref] = {"available": True, "same": other == keys, "n_ref": len(other),
                                   "only_here": len(keys - other), "only_ref": len(other - keys)}
    if token:
        cache[token] = keys
        cache.move_to_end(token)
        while len(cache) > SAMPLE_CACHE_SIZE:
            cache.popitem(last=False)
    return out


def _check_unique_unit_time(worker, p: dict) -> None:
    r = worker.run_capture(f"isid {p['id']} {p['time']}", echo=False, limit=2000)
    if r["rc"]:
        raise ESInputError(
            f"fixed sample compares observations by unit + time, but {p['id']} {p['time']} do not uniquely "
            f"identify observations (duplicates found); fix the panel first "
            f"(固定样本按 个体+时间 识别观测，但 {p['id']} {p['time']} 有重复，请先处理重复观测)")


# --------------------------------------------------------------------------
# Public entry points
# --------------------------------------------------------------------------
def estimate(worker, args: dict) -> dict:
    """One specification on its own (dynamic) estimation sample.

    Extra (optional) args: ``allow_underidentified`` (advanced switch, default False: estimates of an
    under-identified fit are withheld), ``sample_token`` (remember this e(sample) by unit+time under this
    token) and ``compare_to`` (tokens of earlier samples to compare with).
    """
    p = validate(args)
    _check_all_exist(p)
    allow = bool(args.get("allow_underidentified", DEFAULT_ALLOW_UNDERIDENTIFIED))
    warnings: list[dict] = []
    with _Protected(worker, _needed(p)) as pr:
        panel = _prepare_panel(worker, p, warnings)
        bld = _build(worker, p)
        res = _fit(worker, pr.tsc, p, panel, bld, mark="__es_s")
        keys = _sample_keys(worker, p["id"], p["time"], "__es_s")
    res["warnings"] = warnings + res["warnings"]
    res.update(sample_mode="dynamic", construction=_construction(p, panel, bld),
               n_units_never_treated=panel["n_units_never_treated"], n_units_treated=panel["n_units_treated"])
    res["sample"] = _sample_info(worker, keys, args.get("sample_token"), args.get("compare_to"))
    if args.get("_export_sample_keys"):  # internal: only the Mock snapshot recorder passes this
        res["sample"]["keys"] = [list(k) for k in sorted(keys)]
    _gate(res, allow)
    return res


def fixed_sample(worker, args: dict) -> dict:
    """Estimate several specifications on one common (fixed) sample.

    Algorithm (all in the temporary copy; the user's data is untouched):

    1. Observations are identified by unit + time (checked unique with ``isid``; error otherwise). Inside
       the copy they are tracked row by row, which is the same thing once unit + time is unique.
       Samples are compared by this id, never only by N.
    2. Each spec is estimated on its own (dynamic) sample; ``e(sample)`` is
       stored as ``__es_d<j>``.
    3. Candidate common sample = intersection of all dynamic e(sample)s.
    4. Every spec is re-estimated ``if`` the common sample. reghdfe still drops
       singletons (we never pass ``keepsingletons``), so a re-estimation can
       use a strict subset. If any spec's e(sample) differs from the common
       sample, the common sample becomes the intersection of the new
       e(sample)s and step 4 repeats (at most FIXED_SAMPLE_MAX_ITER times).
       The set shrinks monotonically, so this terminates.
    5. If the samples still differ after the last iteration, ``achieved`` is
       False and a FIXED_SAMPLE_NOT_ACHIEVED warning is attached; the
       estimates of the last iteration are returned but must not be presented
       as a fixed-sample comparison.
    """
    common, specs = validate_fixed(args)
    _check_all_exist(*specs)
    allow = bool(args.get("allow_underidentified", DEFAULT_ALLOW_UNDERIDENTIFIED))
    warnings: list[dict] = []
    i, t = common["id"], common["time"]
    with _Protected(worker, _needed(*specs)) as pr:
        panel = _prepare_panel(worker, common, warnings)
        _check_unique_unit_time(worker, common)
        dyn = []
        for j, p in enumerate(specs):
            bld = _build(worker, p)
            r = _fit(worker, pr.tsc, p, panel, bld, mark=f"__es_d{j}", with_output=False)
            dyn.append({"label": p["label"], "N": r["N"], "num_singletons": r["num_singletons"],
                        "command": r["command"], "coefficients": r["coefficients"]})
        all_d = " & ".join(f"__es_d{j}" for j in range(len(specs)))
        worker.q(f"quietly gen byte __es_c = {all_d}")
        candidate_n = _count(worker, "__es_c")
        if candidate_n == 0:
            raise ESInputError("the specifications have no observation in common")
        diffs = {
            "dynamic_N": {s["label"]: s["N"] for s in dyn},
            "not_in_candidate": {p["label"]: _count(worker, f"__es_d{j} & !__es_c") for j, p in enumerate(specs)},
            "pairwise_only_in_first": [
                {"first": specs[a]["label"], "second": specs[b]["label"],
                 "n": _count(worker, f"__es_d{a} & !__es_d{b}"),
                 "example_obs_ids": _example_ids(worker, i, t, f"__es_d{a} & !__es_d{b}")}
                for a in range(len(specs)) for b in range(len(specs)) if a != b],
        }

        history = []
        achieved = False
        final: list[dict] = []
        for it in range(1, FIXED_SAMPLE_MAX_ITER + 1):
            cur_n = _count(worker, "__es_c")
            final = []
            for j, p in enumerate(specs):
                bld = _build(worker, p)
                r = _fit(worker, pr.tsc, p, panel, bld, extra_if="__es_c", mark=f"__es_f{j}", with_output=False)
                r["construction"] = _construction(p, panel, bld)
                final.append(r)
            mismatch = {p["label"]: _count(worker, f"__es_f{j} != __es_c") for j, p in enumerate(specs)}
            history.append({"iteration": it, "common_N": cur_n,
                            "e_N": {r["label"]: r["N"] for r in final},
                            "num_singletons": {r["label"]: r["num_singletons"] for r in final},
                            "mismatch_obs": mismatch})
            if not any(mismatch.values()):
                achieved = True
                break
            worker.q(f"quietly replace __es_c = " + " & ".join(f"__es_f{j}" for j in range(len(specs))))
            if _count(worker, "__es_c") == 0:
                break
        final_n = _count(worker, "__es_c")
        if len(history) > 1:
            _warn(warnings, "FIXED_SAMPLE_ITERATED", {"iterations": len(history)})
        if not achieved:
            _warn(warnings, "FIXED_SAMPLE_NOT_ACHIEVED", {"iterations": len(history)})
        diffs["dropped_from_candidate_by_iteration"] = candidate_n - final_n
        for j, p in enumerate(specs):
            diffs.setdefault("dynamic_not_in_final", {})[p["label"]] = _count(worker, f"__es_d{j} & !__es_c")
        # Every spec uses the same obs ids? (checked by id, not by N)
        same_ids = achieved and all(_count(worker, f"__es_f{j} != __es_c") == 0 for j in range(len(specs)))
        common_keys = _sample_keys(worker, i, t, "__es_c")

    for r in final:
        if not achieved:
            r["fixed_sample"] = False
        _gate(r, allow)
    sample = _sample_info(worker, common_keys, args.get("sample_token"), args.get("compare_to"))
    if args.get("_export_sample_keys"):  # internal: only the Mock snapshot recorder passes this
        sample["keys"] = [list(k) for k in sorted(common_keys)]
    return {
        "sample_mode": "fixed",
        "achieved": achieved,
        "status_text": "fixed sample achieved" if achieved else "固定样本未实现 / fixed sample NOT achieved",
        "obs_id_rule": f"unit + time ({i} {t}); checked to be unique before estimation",
        "sample": sample,
        "candidate_N": candidate_n,
        "final_common_N": final_n,
        "e_N": {r["label"]: r["N"] for r in final},
        "same_obs_ids_in_all_specs": same_ids,
        "singletons_removed_by_iteration": candidate_n - final_n,
        "iterations": history,
        "dynamic": dyn,
        "sample_differences": diffs,
        "specs": final,
        "n_units_never_treated": panel["n_units_never_treated"],
        "n_units_treated": panel["n_units_treated"],
        "warnings": warnings,
    }


def _example_ids(worker, i: str, t: str, cond: str, limit: int = 20) -> list:
    """Up to ``limit`` observations satisfying ``cond``, identified by [unit, time]."""
    from sfi import Data  # type: ignore[import-not-found]

    worker.q(f"quietly gen byte __es_sel = {cond}")
    rows = Data.get([i, t], selectvar="__es_sel") if _count(worker, "__es_sel") else []
    worker.q("drop __es_sel")
    return [[_intish(v) for v in r] for r in rows[:limit]]


def _intish(v):
    return int(v) if isinstance(v, float) and v.is_integer() else v


# --------------------------------------------------------------------------
# Panel opening check and critical values (used by stata_event_study / the panel)
# --------------------------------------------------------------------------
MAX_AUTO_CONTROL_CANDIDATES = 30


def open_check(worker, args: dict) -> dict:
    """Validate the panel definition before the Event Study Lab opens; nothing is estimated.

    Checks names (format, existence, numeric, no abbreviations), the absorbing-treatment rule, and returns
    what the panel needs: control / fixed-effect / cluster candidates and a short description of the panel.
    """
    from sfi import Data  # type: ignore[import-not-found]

    base = {k: args.get(k) for k in ("outcome", "id", "time", "first_treat", "treat")}
    p = validate(base)
    roles = {p["outcome"], p["id"], p["time"], p["first_treat"], *([p["treat"]] if p["treat"] else [])}

    def names(key: str) -> list[str] | None:
        v = args.get(key)
        if v is None:
            return None
        if not isinstance(v, list):
            raise ESInputError(f"{key} must be a list of variable names")
        return [_check_name(key, x) for x in v]

    controls = names("controls")
    fe_extra = names("fe_candidates") or []
    cl_extra = names("cluster_candidates") or []
    _check_all_exist(p)
    for role, vs in (("controls", controls or []), ("fe_candidates", fe_extra), ("cluster_candidates", cl_extra)):
        for v in vs:
            _check_exists(role, v)
    auto = controls is None
    if auto:
        controls = []
        for j in range(Data.getVarCount()):
            n = Data.getVarName(j)
            if n in roles or n.startswith(RESERVED_PREFIXES) or Data.isVarTypeStr(j):
                continue
            controls.append(n)
            if len(controls) >= MAX_AUTO_CONTROL_CANDIDATES:
                break
    controls = [c for c in dict.fromkeys(controls) if c not in roles]
    warnings: list[dict] = []
    with _Protected(worker, _needed(p)):
        panel = _prepare_panel(worker, p, warnings)
        n_obs = _int_mx("`c(N)'")
        unique = _count_dup(worker, p["id"], p["time"]) == 0
    return {
        "roles": {k: p[k] for k in ("outcome", "id", "time", "first_treat", "treat")},
        "frame": _mx("`c(frame)'"),
        "N": n_obs,
        "unit_time_unique": unique,
        "control_candidates": controls,
        "control_candidates_auto": auto,
        "fe_candidates": [p["id"], p["time"], *[v for v in dict.fromkeys(fe_extra) if v not in (p["id"], p["time"])]],
        "cluster_candidates": [p["id"], *[v for v in dict.fromkeys(cl_extra) if v != p["id"]]],
        "panel": panel,
        "warnings": warnings,
        "defaults": {"lead_min": DEFAULT_LEAD_MIN, "lag_max": DEFAULT_LAG_MAX, "base": DEFAULT_BASE,
                     "endpoints": DEFAULT_ENDPOINTS, "level": DEFAULT_LEVEL, "absorb": [p["id"], p["time"]],
                     "cluster": [p["id"]], "allow_underidentified": DEFAULT_ALLOW_UNDERIDENTIFIED},
    }


def critical_value(worker, args: dict) -> dict:
    """t critical value invttail(df, (1-level/100)/2) computed by Stata (fallback for the panel)."""
    try:
        df = float(args["df"])
        level = float(args["level"])
    except (KeyError, TypeError, ValueError):
        raise ESInputError("df and level must be numbers") from None
    if not (df > 0 and 50 <= level < 100):
        raise ESInputError("need df > 0 and 50 <= level < 100")
    sc = "__sa_cv_" + uuid.uuid4().hex[:8]
    worker.q(f"scalar {sc} = invttail({df!r}, {(1 - level / 100) / 2!r})")
    try:
        v = _scal(sc)
    finally:
        worker.q(f"capture scalar drop {sc}")
    return {"dist": "t", "df": df, "level": level, "t_crit": v}

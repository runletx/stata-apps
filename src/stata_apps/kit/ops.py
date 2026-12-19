"""Kit recipes inside the Stata worker (``op_kit``): read-only data and stored-results access.

Read-only guarantee (tests/test_tablekit.py asserts it for every recipe): the user's r() is held
(``_return hold``) and e() is held as a copy (``_estimates hold, copy``) and restored afterwards; no variable,
frame, matrix, scalar, Mata object or estimates entry is left behind; sort order, ``c(rngstate)`` and the
datasignature do not change. The one place where something is added to the data -- a byte marker per model
holding ``e(sample)``, to compare estimation samples row by row -- drops it again and restores the
"data changed" flag (``st_updata``).

Recipes return raw numbers (plain floats, ``None`` for Stata missing) and the exact Stata commands; the main
process (:mod:`.specs`) turns them into specs.
"""

from __future__ import annotations

import math
import uuid
from typing import Any

from ..inspect_ops import _mx, data_filename, datasignature
from . import guard

# commands whose extraction is covered by tests/test_tablekit.py (real Stata); others get a visible warning
TESTED_COMMANDS = ("regress", "areg", "xtreg", "reghdfe", "ivregress", "ivreg2", "logit", "logistic", "probit",
                   "poisson", "mlogit", "ologit", "heckman", "sureg", "qreg")
# commands whose default display is exponentiated: replay on the coefficient scale to cross-check e(b)
RAW_REPLAY = {"logistic": " coef", "stcox": " nohr", "streg": " nohr"}
EXTRA_SCALARS = ("N", "r2", "r2_a", "r2_within", "r2_w", "r2_b", "r2_o", "r2_p", "ll", "ll_0", "F", "chi2", "N_clust",
                 "N_g", "rmse", "df_r", "df_m", "widstat", "cdf", "idstat", "rank", "k_eq")
MACROS = ("cmd", "cmdline", "depvar", "title", "vce", "vcetype", "clustvar", "absvars", "extended_absvars", "absvar",
          "ivar", "tvar", "model", "wtype", "wexp", "predict", "instd", "insts", "properties", "estimates_title")


def _num(v: Any) -> float | None:
    from sfi import Missing  # type: ignore[import-not-found]

    if v is None:
        return None
    try:
        if Missing.isMissing(v):
            return None
    except Exception:  # noqa: BLE001
        pass
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if (math.isnan(f) or math.isinf(f)) else f


def _matrix(name: str) -> dict | None:
    from sfi import Matrix  # type: ignore[import-not-found]

    try:
        vals = Matrix.get(name)
        rows = list(Matrix.getRowNames(name))
        cols = list(Matrix.getColNames(name))
    except Exception:  # noqa: BLE001
        return None
    if vals is None:
        return None
    return {"rows": rows, "cols": cols, "values": [[_num(v) for v in r] for r in vals]}


def _scalar(name: str) -> float | None:
    from sfi import Scalar  # type: ignore[import-not-found]

    try:
        return _num(Scalar.getValue(name))
    except Exception:  # noqa: BLE001
        return None


def _macro(name: str) -> str:
    from sfi import Macro  # type: ignore[import-not-found]

    try:
        return Macro.getGlobal(name) or ""
    except Exception:  # noqa: BLE001
        return ""


class Guarded:
    """``_return hold`` (+ ``_estimates hold, copy``) around a recipe; always restored."""

    def __init__(self, worker, *, estimates: bool = False) -> None:
        self.w = worker
        self.tag = uuid.uuid4().hex[:8]
        self.rh = f"__tk_r{self.tag}"
        self.eh = f"__tk_e{self.tag}" if estimates else None

    def __enter__(self):
        self.w.q(f"_return hold {self.rh}")
        self.order = self.updata = None
        if self.eh:
            # `estimates restore` moves the stored model's hidden _est_<name> variable (its e(sample)) to the end
            # and may set the data-changed flag: remember both, put them back on exit
            try:
                from sfi import Data, Scalar  # type: ignore[import-not-found]

                self.order = [Data.getVarName(i) for i in range(Data.getVarCount())]
                sc = f"__tk_u{self.tag}"
                if not self.w.run_capture(f'mata: st_numscalar("{sc}", st_updata())', echo=False, limit=1000)["rc"]:
                    self.updata = Scalar.getValue(sc)
                    self.w.run_capture(f"capture scalar drop {sc}", echo=False, limit=1000)
            except Exception:  # noqa: BLE001
                self.order = None
            try:
                self.w.q(f"_estimates hold {self.eh}, copy nullok")
            except Exception:
                self.w.run_capture(f"_return restore {self.rh}", echo=False, limit=2000)
                raise
        return self

    def __exit__(self, *exc):
        if self.eh:
            self.w.run_capture(f"capture _estimates unhold {self.eh}", echo=False, limit=2000)
            if self.order:
                from sfi import Data  # type: ignore[import-not-found]

                now = [Data.getVarName(i) for i in range(Data.getVarCount())]
                if now != self.order and sorted(now) == sorted(self.order):
                    self.w.run_capture("order " + " ".join(self.order), echo=False, limit=2000)
            if self.updata is not None:
                self.w.run_capture(f"mata: st_updata({int(self.updata)})", echo=False, limit=1000)
        self.w.run_capture(f"capture _return restore {self.rh}", echo=False, limit=2000)
        return False


def _var_info(names: list[str], *, numeric: bool = True) -> dict[str, dict]:
    from sfi import Data  # type: ignore[import-not-found]

    out = {}
    for n in names:
        try:
            i = Data.getVarIndex(n)
        except Exception:  # noqa: BLE001
            raise guard.KitInputError(f"variable {n} not found in the data in memory") from None
        real = Data.getVarName(i)
        if real != n:
            # sfi's name -> index map can be stale right after `estimates restore` reorders the hidden _est_*
            # variables (getVarName is current): look the exact name up before calling it an abbreviation
            exact = next((j for j in range(Data.getVarCount()) if Data.getVarName(j) == n), None)
            if exact is not None:
                i, real = exact, n
        if real != n:  # abbreviations are not accepted: the spec must name the variable exactly
            raise guard.KitInputError(f"variable {n} not found (did you mean {real}? abbreviations are not accepted)")
        is_str = bool(Data.isVarTypeStr(i))
        if numeric and is_str:
            raise guard.KitInputError(f"variable {n} is a string variable; a numeric variable is needed")
        out[n] = {"name": n, "label": Data.getVarLabel(i) or "", "is_string": is_str, "format": Data.getVarFormat(i),
                  "value_label": _mx(f"`:value label {n}'") or None}
    return out


def data_meta(worker, *, with_signature: bool = True) -> dict:
    from sfi import Data  # type: ignore[import-not-found]

    return {"stata_version": _mx("`c(stata_version)'"), "frame": _mx("`c(frame)'"),
            "filename": data_filename(), "changed": _mx("`c(changed)'") == "1",
            "N": int(Data.getObsTotal()), "datasignature": datasignature(worker) if with_signature else None}


# ------------------------------------------------------------------ vars / estimates ----
VAR_ROLE_PROBE_N = 5000   # observations read to tell group codes from measured variables
VAR_ROLE_MAX_VARS = 300   # beyond this many variables, roles come from labels / xtset only
VAR_ROLE_MAX_CODES = 20   # a group variable has at most this many distinct values (pickers cap it per chart kind)
VAR_ROLE_MIN_COVERAGE = 0.5   # ... and is non-missing in at least half of the observations


def _var_role(Data, i: int, name: str, is_str: bool, vl, ids: set, times: set, probe) -> tuple[str | None, int | None]:
    """Role for the panel's pickers and, for codes, the number of distinct values (in the first 5,000 observations).
    Roles: id (xtset panel variable), time (xtset / tsset time variable), category (a group variable: value label, or
    whole numbers with at most 20 distinct values; non-missing in at least half of the observations; the pickers
    also cap the number of groups per chart kind),
    other (integer codes that are mostly missing or have many values -- e.g. a demo axis filled in 16 of 1,920 rows,
    a tie weight on an edge list, an event indicator on one row per firm: no picker offers them),
    continuous otherwise. Strings: None (the picker treats them as strings)."""
    if is_str:
        return None, None
    if name in ids:
        return "id", None
    if name in times:
        return "time", None
    if not probe:
        return ("category" if vl else "continuous"), None
    try:
        vals = [v[0] if isinstance(v, list) else v for v in Data.get(name, probe, missingval=None)]
    except Exception:  # noqa: BLE001
        return ("category" if vl else "continuous"), None
    present = [v for v in vals if v is not None]
    distinct = set(present)
    integer = bool(present) and all(float(v).is_integer() for v in distinct)
    coverage = len(present) / max(len(vals), 1)
    if not (vl or integer):
        return "continuous", None
    few = len(distinct) <= VAR_ROLE_MAX_CODES
    if distinct and (vl or few) and coverage >= VAR_ROLE_MIN_COVERAGE:
        return "category", len(distinct)       # labelled codes, or a few whole-number codes, on most rows
    if vl or few:
        return "other", len(distinct)          # codes on few rows: not offered as a group / panel / slice variable
    return "continuous", None                  # whole numbers with many values: a count or a measure


def op_vars(worker, args: dict) -> dict:
    from sfi import Data  # type: ignore[import-not-found]

    k = Data.getVarCount()
    N = int(Data.getObsTotal())
    ids = {_mx("`:char _dta[_TSpanel]'"), _mx("`:char _dta[iis]'")} - {""}
    times = {_mx("`:char _dta[_TStvar]'"), _mx("`:char _dta[tis]'")} - {""}
    probe = list(range(min(N, VAR_ROLE_PROBE_N)))
    vars_ = []
    for i in range(min(k, 2000)):
        n = Data.getVarName(i)
        is_str = bool(Data.isVarTypeStr(i))
        vl = _mx(f"`:value label {n}'") or None
        role, levels = _var_role(Data, i, n, is_str, vl, ids, times, probe if i < VAR_ROLE_MAX_VARS else None)
        vars_.append({"name": n, "label": Data.getVarLabel(i) or "", "is_string": is_str, "value_label": vl,
                      "role": role, "levels": levels})
    return {"vars": vars_, "truncated": k > 2000, "N": int(Data.getObsTotal()), "frame": _mx("`c(frame)'")}


def op_estimates(worker, args: dict) -> dict:
    with Guarded(worker):
        r = worker.run_capture("quietly estimates dir", echo=False, limit=4000)
        names = _macro("r(names)").split() if not r["rc"] else []
    return {"names": names, "current_cmd": _macro("e(cmd)") or None}


# ------------------------------------------------------------------------- summary ----
def op_summary(worker, args: dict) -> dict:
    vars_ = guard.check_names(args.get("vars"), hi=guard.MAX_SUMMARY_VARS)
    stats = guard.check_stats(args.get("stats"))
    cond, cvars = guard.check_if(args.get("if_"))
    by = args.get("by")
    sample = args.get("sample") or "per-variable"
    if sample not in ("per-variable", "listwise"):
        raise guard.KitInputError("summary sample must be per-variable or listwise")
    info = _var_info(vars_)
    _var_info(cvars, numeric=False)
    if by is not None:
        guard.check_name(by)
        info_by = _var_info([by], numeric=False)[by]
    cmd = (f"tabstat {' '.join(vars_)}{' if ' + cond if cond else ''}, statistics({' '.join(stats)}) "
           f"columns(statistics){' by(' + by + ')' if by else ''}{' casewise' if sample == 'listwise' else ''} save")
    meta = data_meta(worker)
    with Guarded(worker):
        r = worker.run_capture(f"quietly {cmd}", echo=False, limit=6000)
        if r["rc"]:
            raise guard.KitInputError(f"Stata could not compute the statistics r({r['rc']}): {r['error']}")
        total = _matrix("r(StatTotal)")
        groups = []
        if by:
            j = 1
            while True:
                m = _matrix(f"r(Stat{j})")
                if m is None:
                    break
                groups.append({"name": _macro(f"r(name{j})"), "values": m["values"]})
                j += 1
                if j > guard.MAX_GROUPS + 1:
                    raise guard.KitInputError(f"{by} has more than {guard.MAX_GROUPS} groups (limit)")
        # observations used (listwise: the common sample)
        n_used = None
        if sample == "listwise":
            miss = ", ".join(vars_)
            rr = worker.run_capture(f"quietly count if !missing({miss}){' & (' + cond + ')' if cond else ''}",
                                    echo=False, limit=2000)
            if not rr["rc"]:
                n_used = _scalar("r(N)")
    if total is None:
        raise guard.KitInputError("tabstat returned no results (no observations?)")
    # tabstat: rows = statistics (in the order asked), columns = variables
    return {"recipe": "summary", "vars": vars_, "stats": stats, "by": by, "if_": cond, "sample": sample,
            "var_info": info, "by_info": info_by if by else None, "total": total["values"], "groups": groups,
            "commands": [cmd], "n_used": n_used, "meta": meta}


# --------------------------------------------------------------------- correlation ----
def op_correlation(worker, args: dict) -> dict:
    vars_ = guard.check_names(args.get("vars"), lo=2, hi=guard.MAX_CORR_VARS)
    method = args.get("method") or "pearson"
    sample = args.get("sample") or "pairwise"
    corr = args.get("correction") or "none"
    if method not in ("pearson", "spearman") or sample not in ("pairwise", "listwise") or \
            corr not in ("none", "bonferroni", "sidak"):
        raise guard.KitInputError("method: pearson|spearman; sample: pairwise|listwise; correction: none|bonferroni|sidak")
    cond, cvars = guard.check_if(args.get("if_"))
    info = _var_info(vars_)
    _var_info(cvars, numeric=False)
    k = len(vars_)
    vl = " ".join(vars_)
    adj = "" if corr == "none" else f" {corr}"
    if method == "pearson":
        if sample == "pairwise":
            ifc = f" if {cond}" if cond else ""
        else:
            ifc = f" if !missing({', '.join(vars_)})" + (f" & ({cond})" if cond else "")
        cmd = f"pwcorr {vl}{ifc}, sig obs{adj}"
    else:
        ifc = f" if {cond}" if cond else ""
        cmd = f"spearman {vl}{ifc}, stats(rho p obs){' pw' if sample == 'pairwise' else ''}{adj}"
    meta = data_meta(worker)
    with Guarded(worker):
        r = worker.run_capture(f"quietly {cmd}", echo=False, limit=6000)
        if r["rc"]:
            raise guard.KitInputError(f"Stata could not compute the correlations r({r['rc']}): {r['error']}")
        if method == "pearson":
            rho, p, n = _matrix("r(C)"), _matrix("r(sig)"), _matrix("r(Nobs)")
            R, P, NN = rho["values"], p["values"], n["values"]
        elif k > 2:
            R, P, NN = (_matrix("r(Rho)")["values"], _matrix("r(P)")["values"], _matrix("r(Nobs)")["values"])
        else:  # spearman with two variables stores scalars only
            rr, pp, nn = _scalar("r(rho)"), _scalar("r(p)"), _scalar("r(N)")
            diag_n = [nn, nn]
            if sample == "pairwise":
                diag_n = []
                for v in vars_:
                    c = worker.run_capture(f"quietly count if !missing({v}){' & (' + cond + ')' if cond else ''}",
                                           echo=False, limit=2000)
                    diag_n.append(_scalar("r(N)") if not c["rc"] else None)
            R = [[1.0, rr], [rr, 1.0]]
            P = [[None, pp], [pp, None]]
            NN = [[diag_n[0], nn], [nn, diag_n[1]]]
    return {"recipe": "correlation", "vars": vars_, "method": method, "sample": sample, "correction": corr,
            "if_": cond, "var_info": info, "r": R, "p": P, "n": NN, "commands": [cmd], "meta": meta}


# ---------------------------------------------------------------------- regression ----
def _split_term(full: str) -> tuple[str, str]:
    """``eq:term`` -> (eq, term); free parameters ``/name`` -> ("/", name); single-equation -> ("", term)."""
    if full.startswith("/") and ":" not in full:
        return "/", full[1:]
    if ":" in full:
        eq, term = full.split(":", 1)
        return eq, term
    return "", full


def _term_parts(term: str) -> list[dict]:
    """``1.treat#c.size`` -> [{op: "1", var: "treat"}, {op: "c", var: "size"}]."""
    out = []
    for part in term.split("#"):
        if "." in part:
            op, var = part.rsplit(".", 1)
        else:
            op, var = "", part
        out.append({"op": op, "var": var})
    return out


def _omitted(term: str, se: float | None, b: float | None) -> str | None:
    # factor-variable operator flags: digits = level, b = base, o = omitted, n = no base, c = continuous
    flags = ["".join(ch for ch in p["op"] if not ch.isdigit()) for p in _term_parts(term)]
    if any("o" in f for f in flags):
        return "collinear"
    if any("b" in f for f in flags):
        return "base"
    if (se is None or se == 0) and (b is None or b == 0):
        return "empty"
    return None


def _levels_labels(terms: list[str]) -> tuple[dict, dict]:
    """Variable labels and value-label text for every variable / factor level used in ``terms``."""
    from sfi import Data  # type: ignore[import-not-found]

    var_labels: dict[str, str] = {}
    level_labels: dict[str, str] = {}
    for t in terms:
        for p in _term_parts(t):
            v = p["var"]
            if v == "_cons" or v in var_labels:
                pass
            else:
                try:
                    var_labels[v] = Data.getVarLabel(Data.getVarIndex(v)) or ""
                except Exception:  # noqa: BLE001
                    var_labels[v] = ""
            lvl = "".join(ch for ch in p["op"] if ch.isdigit())
            if lvl and f"{v}={lvl}" not in level_labels and v in var_labels:
                txt = _mx(f"`:label ({v}) {lvl}'") if _mx(f"`:value label {v}'") else ""
                if txt and txt != lvl:
                    level_labels[f"{v}={lvl}"] = txt
    return var_labels, level_labels


def _inference(worker, tag: str, k: int, df: float | None, level: float) -> tuple[list, float | None]:
    """p-values and the critical value from e(b), e(V), e(df_r) -- computed by Stata (ttail / normal)."""
    a = (100.0 - level) / 200.0
    pm, cs = f"__tk_p{tag}", f"__tk_c{tag}"
    tstat = 'abs(st_matrix("e(b)") :/ sqrt(diagonal(st_matrix("e(V)")))\')'
    expr = f"2*ttail({df!r}, {tstat})" if df is not None else f"2*normal(-{tstat})"
    crit = f"invttail({df!r}, {a!r})" if df is not None else f"invnormal(1 - {a!r})"
    try:
        worker.q(f'mata: st_matrix("{pm}", {expr})')
        worker.q(f"scalar {cs} = {crit}")
        p = _matrix(pm)
        c = _scalar(cs)
    finally:
        worker.run_capture(f"capture matrix drop {pm}", echo=False, limit=1000)
        worker.run_capture(f"capture scalar drop {cs}", echo=False, limit=1000)
    pv = p["values"][0] if p and p["values"] else [None] * k
    return pv, c


def _read_model(worker, name: str, tag: str, level: float, svar: str) -> dict:
    from sfi import Matrix  # type: ignore[import-not-found]

    cmd = _macro("e(cmd)")
    if not cmd:
        raise guard.KitInputError(f"estimates {name!r} has no e(cmd): not an estimation result")
    macros = {m: _macro(f"e({m})") for m in MACROS}
    scalars = {s: _scalar(f"e({s})") for s in EXTRA_SCALARS}
    full = _mx("`:colfullnames e(b)'").split()
    k = len(full)
    if k == 0:
        raise guard.KitInputError(f"estimates {name!r} has an empty e(b)")
    if k > guard.MAX_TERMS:
        raise guard.KitInputError(f"estimates {name!r} has {k} coefficients (limit {guard.MAX_TERMS}); absorb large "
                                  "sets of dummies (reghdfe / areg) or drop them from the model")
    b = [_num(v) for v in Matrix.get("e(b)")[0]]
    V = Matrix.get("e(V)")
    se = []
    for i in range(k):
        v = _num(V[i][i]) if V is not None else None
        se.append(math.sqrt(v) if v is not None and v > 0 else (0.0 if v == 0 else None))
    df = scalars.get("df_r")
    pv, crit = _inference(worker, tag, k, df, level)
    coefs = []
    for i, fn in enumerate(full):
        eq, term = _split_term(fn)
        bi, si = b[i], se[i]
        om = _omitted(term, si, bi)
        stat = (bi / si) if (bi is not None and si) else None
        ll = (bi - crit * si) if (bi is not None and si and crit is not None) else None
        ul = (bi + crit * si) if (bi is not None and si and crit is not None) else None
        coefs.append({"eq": eq, "term": term, "b": bi, "se": si, "stat": stat, "p": pv[i] if si else None,
                      "ll": ll, "ul": ul, "df": df, "crit": crit, "dist": "t" if df is not None else "z",
                      "omitted": om})
    # r(table): Stata's own displayed inference, as a cross-check / supplement
    rt = None
    raw_opt = RAW_REPLAY.get(cmd, "")
    rc = worker.run_capture(f"quietly estimates replay{' ' + name if name != '.' else ''}, level({level!r}){raw_opt}",
                            echo=False, limit=4000)
    if not rc["rc"]:
        m = _matrix("r(table)")
        if m is not None:
            cols = _mx("`:colfullnames r(table)'").split()
            rt = {"rows": m["rows"], "cols": cols, "values": m["values"]}
    # e(sample) marker (byte, dropped by the caller)
    s = worker.run_capture(f"quietly generate byte {svar} = e(sample)", echo=False, limit=2000)
    first = None
    if cmd == "ivregress":
        fs = worker.run_capture("quietly estat firststage", echo=False, limit=4000)
        if not fs["rc"]:
            m = _matrix("r(singleresults)")
            if m and "F" in m["cols"]:
                j = m["cols"].index("F")
                first = [{"var": rn, "F": row[j]} for rn, row in zip(m["rows"], m["values"])]
    var_labels, level_labels = _levels_labels([c["term"] for c in coefs])
    fe_tokens = " ".join(macros.get(k) or "" for k in ("absvars", "extended_absvars", "absvar", "ivar"))
    for tok in fe_tokens.replace("#", " ").split():
        v = tok.split(".")[-1]
        if v not in var_labels and guard.NAME_RE.fullmatch(v):
            try:
                from sfi import Data  # type: ignore[import-not-found]

                var_labels[v] = Data.getVarLabel(Data.getVarIndex(v)) or ""
            except Exception:  # noqa: BLE001
                pass
    dv = macros["depvar"].split()
    dv_label = ""
    if dv:
        try:
            from sfi import Data  # type: ignore[import-not-found]

            dv_label = Data.getVarLabel(Data.getVarIndex(dv[0])) or ""
        except Exception:  # noqa: BLE001
            dv_label = ""
    return {"name": name, "cmd": cmd, "macros": macros, "scalars": scalars, "coefs": coefs, "rtable": rt,
            "replay_rc": rc["rc"], "level": level, "sample_var": svar if not s["rc"] else None,
            "first_stage": first, "var_labels": var_labels, "level_labels": level_labels, "depvar_label": dv_label,
            "tested": cmd in TESTED_COMMANDS}


def op_regression(worker, args: dict) -> dict:
    names = args.get("estimates") or ["."]
    if not isinstance(names, list) or not names or len(names) > guard.MAX_MODELS:
        raise guard.KitInputError(f"give 1 to {guard.MAX_MODELS} estimates names")
    for n in names:
        if n != ".":
            guard.check_name(n, "estimates")
    if len(set(names)) != len(names):
        raise guard.KitInputError("duplicate estimates names")
    level = float(args.get("level") or 95)
    if not 10 <= level <= 99.99:
        raise guard.KitInputError("level must be between 10 and 99.99")
    meta = data_meta(worker)
    tag = uuid.uuid4().hex[:8]
    models: list[dict] = []
    svars: list[str] = []
    old_up = None
    with Guarded(worker, estimates=True):
        r = worker.run_capture("quietly estimates dir", echo=False, limit=4000)
        stored = _macro("r(names)").split() if not r["rc"] else []
        missing = [n for n in names if n != "." and n not in stored]
        if missing:
            raise guard.KitInputError(f"no stored estimates named {', '.join(missing)} (estimates dir lists: "
                                      f"{', '.join(stored) or 'none'})")
        if "." in names and not _macro("e(cmd)"):
            raise guard.KitInputError("there is no active estimation result (e(cmd) is empty); run a model with "
                                      "stata_run first or name stored estimates")
        from sfi import SFIToolkit  # noqa: F401  (ensures SFI is up)

        up = worker.run_capture("mata: st_numscalar(\"__tk_up" + tag + "\", st_updata())", echo=False, limit=1000)
        if not up["rc"]:
            old_up = _scalar(f"__tk_up{tag}")
            worker.run_capture(f"capture scalar drop __tk_up{tag}", echo=False, limit=1000)
        try:
            order = sorted(range(len(names)), key=lambda i: names[i] != ".")  # the active e() first
            out: dict[int, dict] = {}
            for i in order:
                n = names[i]
                if n != ".":
                    worker.q(f"quietly estimates restore {n}")
                sv = f"__tk_s{tag}_{i}"
                out[i] = _read_model(worker, n, f"{tag}{i}", level, sv)
                if out[i]["sample_var"]:
                    svars.append(sv)
            models = [out[i] for i in range(len(names))]
            sample = _compare_samples(worker, models)
        finally:
            for sv in svars:
                worker.run_capture(f"capture drop {sv}", echo=False, limit=1000)
            if old_up is not None:
                worker.run_capture(f"mata: st_updata({int(old_up)})", echo=False, limit=1000)
    from .versions import signature

    records = worker.versions
    sig = signature(worker, stored) if records.keys() & set(names) else None
    sample["versions"] = {}
    for m, name in zip(models, names):
        record = records.get(name)
        sample["versions"][name] = ("unknown" if not record or not sig else
                                    "verified" if sig == record["signature"] else "changed")
        m.pop("sample_var", None)
    return {"recipe": "regression", "estimates": names, "level": level, "models": models, "sample": sample,
            "meta": meta, "stored": stored}


def _count(worker, cond: str) -> int | None:
    r = worker.run_capture(f"quietly count if {cond}", echo=False, limit=1000)
    return None if r["rc"] else int(_scalar("r(N)") or 0)


def _compare_samples(worker, models: list[dict]) -> dict:
    """Row-by-row comparison of the estimation samples (e(sample)), not only of N."""
    k = len(models)
    n_es = []
    for m in models:
        sv = m.get("sample_var")
        n_es.append(_count(worker, f"{sv} == 1") if sv else None)
    known = [i for i in range(k) if n_es[i]]
    same = [[None] * k for _ in range(k)]
    inter = [[None] * k for _ in range(k)]
    for i in known:
        for j in known:
            if j < i:
                continue
            si, sj = models[i]["sample_var"], models[j]["sample_var"]
            d = _count(worker, f"{si} != {sj}")
            c = _count(worker, f"{si} == 1 & {sj} == 1")
            same[i][j] = same[j][i] = (d == 0) if d is not None else None
            inter[i][j] = inter[j][i] = c
    common = _count(worker, " & ".join(f"{models[i]['sample_var']} == 1" for i in known)) if known else None
    return {"n_esample": n_es, "same": same, "intersection": inter, "common": common, "known": known}


OPS = {"vars": op_vars, "estimates": op_estimates, "summary": op_summary, "correlation": op_correlation,
       "regression": op_regression}


def _chart(worker, args: dict) -> dict:
    from . import chart_ops

    return chart_ops.run(worker, args)


OPS["chart"] = _chart


def run(worker, args: dict) -> dict:
    recipe = args.get("recipe")
    fn = OPS.get(recipe)
    if fn is None:
        raise guard.KitInputError(f"unknown recipe {recipe!r}")
    return fn(worker, args)

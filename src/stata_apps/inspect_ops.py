"""Read-only structured inspection (runs inside the worker).

Everything here is read through SFI or macro expansion, which do not touch
r()/e(). The one command we must run (``datasignature``) is wrapped in
``_return hold`` / ``_return restore`` so r() survives.
"""

from __future__ import annotations

import math
from typing import Any

MAX_MATRIX_CELLS = 2500


def _mx(expr: str) -> str:
    from sfi import SFIToolkit  # type: ignore[import-not-found]

    return SFIToolkit.macroExpand(expr)


def _num(v: Any) -> Any:
    from sfi import Missing  # type: ignore[import-not-found]

    if v is None:
        return None
    try:
        if Missing.isMissing(v):
            return None
    except Exception:  # noqa: BLE001
        pass
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


def data_summary(worker, *, max_vars: int = 300, with_signature: bool = True) -> dict:
    from sfi import Data  # type: ignore[import-not-found]

    k = Data.getVarCount()
    out: dict[str, Any] = {
        "frame": _mx("`c(frame)'"),
        "frames": list_frames(),
        "N": int(Data.getObsTotal()),
        "k": int(k),
        "changed": _mx("`c(changed)'") == "1",
        "filename": _mx("`c(filename)'") or None,
        "sortedby": _mx("`:sortedby'").split(),
        "data_label": _mx("`:data label'") or None,
    }
    if with_signature:
        out["datasignature"] = datasignature(worker)
    vars_ = []
    for i in range(min(k, max_vars)):
        name = Data.getVarName(i)
        vars_.append({
            "name": name,
            "type": Data.getVarType(i),
            "format": Data.getVarFormat(i),
            "label": Data.getVarLabel(i) or "",
            "value_label": _mx(f"`:value label {name}'") or None,
        })
    out["variables"] = vars_
    out["variables_truncated"] = k > max_vars
    return out


def list_frames() -> list[str]:
    from sfi import Frame  # type: ignore[import-not-found]

    return sorted(Frame.getFrameAt(i) for i in range(Frame.getFrameCount()))


def datasignature(worker, varlist: str = "") -> str | None:
    hold = "__sa_rhold_ds"
    try:
        worker.q(f"_return hold {hold}")
    except Exception:  # noqa: BLE001
        return None
    try:
        worker.q(f"quietly _datasignature {varlist}" if varlist else "quietly datasignature")
        from sfi import Macro  # type: ignore[import-not-found]

        return Macro.getGlobal("r(datasignature)") or None
    except Exception:  # noqa: BLE001
        return None
    finally:
        worker.q(f"_return restore {hold}")


def stored_results(cls: str) -> dict:
    """Structured e() or r() (cls in {'e','r'})."""
    from sfi import Macro, Matrix, Scalar  # type: ignore[import-not-found]

    scalars = _mx(f"`:{cls}(scalars)'").split()
    macros = _mx(f"`:{cls}(macros)'").split()
    matrices = _mx(f"`:{cls}(matrices)'").split()
    out: dict[str, Any] = {"class": cls, "scalars": {}, "macros": {}, "matrices": {}}
    for s in scalars:
        out["scalars"][s] = _num(Scalar.getValue(f"{cls}({s})"))
    for m in macros:
        out["macros"][m] = Macro.getGlobal(f"{cls}({m})")
    for m in matrices:
        name = f"{cls}({m})"
        try:
            rows = Matrix.getRowTotal(name)
            cols = Matrix.getColTotal(name)
            entry: dict[str, Any] = {"rows": rows, "cols": cols,
                                     "rownames": Matrix.getRowNames(name), "colnames": Matrix.getColNames(name)}
            if rows * cols <= MAX_MATRIX_CELLS:
                entry["values"] = [[_num(v) for v in row] for row in Matrix.get(name)]
            else:
                entry["values"] = None
                entry["note"] = f"matrix has {rows * cols} cells (> {MAX_MATRIX_CELLS}); values omitted"
            out["matrices"][m] = entry
        except Exception as exc:  # noqa: BLE001  (e.g. e(sample) is a function, not a matrix)
            out["matrices"][m] = {"error": str(exc)}
    return out


def variables(names: list[str]) -> list[dict]:
    from sfi import Data  # type: ignore[import-not-found]

    out = []
    for n in names:
        idx = Data.getVarIndex(n)  # raises ValueError if missing
        out.append({
            "name": Data.getVarName(idx),
            "type": Data.getVarType(idx),
            "format": Data.getVarFormat(idx),
            "label": Data.getVarLabel(idx) or "",
            "value_label": _mx(f"`:value label {n}'") or None,
            "is_string": Data.isVarTypeStr(idx),
        })
    return out


def inspect(worker, args: dict) -> dict:
    what = args.get("what", "data")
    if what == "data":
        return {"what": "data", **data_summary(worker, max_vars=int(args.get("max_vars", 300)))}
    if what in ("e", "r"):
        return {"what": what, **stored_results(what)}
    if what == "variables":
        return {"what": "variables", "variables": variables(list(args.get("names") or []))}
    raise ValueError(f"unknown inspect target {what!r}; use data, variables, e or r")

def data_filename() -> str | None:
    """``c(filename)`` as an absolute path: a file loaded by a relative name after ``cd`` is resolved
    against ``c(pwd)``, so an exported do-file run from another folder still finds it."""
    import os

    fn = _mx("`c(filename)'") or None
    if fn and not os.path.isabs(fn):
        pwd = _mx("`c(pwd)'")
        if pwd:
            fn = os.path.join(pwd, fn).replace("\\", "/")
    return fn

"""Conservative provenance for literal estimation/store sequences, scoped to one worker."""
import re
import time

from ..inspect_ops import datasignature

_STORE = re.compile(r"est(?:imates)? sto(?:re)? ([A-Za-z_]\w*)(?:,.*)?")
_FIT = re.compile(r"(?:reg(?:ress)?|logit|probit|poisson|reghdfe|xtreg|areg|ivregress) [^, ]+.*")
_READ = re.compile(r"(?:di|display|summarize|sum|count|describe|list|est(?:imates)? (?:dir|save))(?:[ ,].*)?")
_EDIT = re.compile(r"(?:replace|gen|generate|drop|keep|sort|rename|recode|order|expand|append|use|sysuse) .*")


def signature(worker, names):
    # estimates store creates a hidden sample marker. Adding another model must
    # not count as changing the user's data. Exclude only live estimates' markers.
    from sfi import Data

    markers = {"_est_" + n for n in names}
    variables = [Data.getVarName(i) for i in range(Data.getVarCount())]
    keep = [v for v in variables if v not in markers]
    return datasignature(worker, " ".join(keep)) if keep else None


def update(worker, code, result, epoch):
    from .ops import op_estimates

    # Do not rewrite code or execute it line by line (locals, r(), control flow).
    # A signature at return is evidence only for an uninterrupted read-only tail.
    old = worker.versions
    worker.versions = {}
    names = set(op_estimates(worker, {})["names"])
    if result.get("rc") or not code:
        return
    if any(token in code for token in ("/*", "///", "#delimit", "{", "}", ";", "mata:", "python:")):
        return
    # Exit may leave a subsequent literal store unexecuted, even with rc=0.
    if re.search(r"(?im)^\s*(?:.*?\s)?(?:exit|exi|ex|end|input|program|mata|python)\b", code):
        return
    pending = set()
    active = old.pop(".", None)
    fitted = False
    for line in code.splitlines():
        cmd = " ".join(line.split())
        if not cmd or cmd.startswith(("*", "//")):
            continue
        cmd = re.sub(r"^(?:qui|quietly) ", "", cmd)
        store = _STORE.fullmatch(cmd)
        if store:
            name = store[1]
            old.pop(name, None)
            pending.discard(name)
            if fitted:
                pending.add(name)
            elif active:
                old[name] = dict(active, epoch=epoch, time=time.time())
        elif _FIT.fullmatch(cmd) and not any(c in cmd for c in ("`", "$", ":")):
            active = None
            fitted = True
            # Some estimators can save generated variables as a side effect.
            if re.search(r"\b(?:savefe|residuals?|generate|predict)\b|=", cmd.partition(",")[2]):
                pending.clear()
                fitted = False
        elif re.fullmatch(r"est(?:imates)? use .+", cmd):
            active = None
            fitted = False
        elif _READ.fullmatch(cmd):
            continue
        else:
            pending.clear()
            fitted = False
            if not _EDIT.fullmatch(cmd):
                # Opaque programs, do-files, estimates use etc. can replace a name.
                active = None
                old.clear()
    worker.versions = {n: old[n] for n in names & old.keys()}
    if active:
        worker.versions["."] = active
    targets = names & pending
    if fitted:
        targets.add(".")
    if targets:
        sig = signature(worker, names)
        if sig:
            for name in targets:
                worker.versions[name] = dict(signature=sig, epoch=epoch, time=time.time())

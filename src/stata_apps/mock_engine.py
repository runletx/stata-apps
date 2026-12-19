"""Mock engine: same interface as ``StataSession``, no Stata.

Choice: **snapshots recorded with real Stata**, not a simulated estimator.

* Every number the Mock returns was produced by the real backend (``event_study.py`` + reghdfe in
  Stata 18) on the datasets in ``tests/data``, recorded by ``scripts/record_mock.py``. Nothing is
  made up, and nothing re-implements the estimator (a second, approximate TWFE in Python would differ
  from reghdfe in singleton handling, df corrections, collinearity drops ... and would be another thing
  to keep correct).
* Cost: only the recorded grid of specifications is available (see ``mock_data/README.md``). Any
  other specification is answered with a clear "not recorded" error, never with a guess.
* What the Mock computes itself is bookkeeping only: session id / epoch, the sample-change comparison
  (set difference of the recorded e(sample) unit+time keys, exactly what the worker does), the
  under-identification gate (``event_study._gate``, the same function as the real backend), and t
  critical values (same algorithm as the panel's ``stats.ts``).

``MockSession.call`` raises the same exceptions as ``StataSession.call`` (``StaleRequest``,
``WorkerError``), so ``JobManager``, the MCP tools, the companion HTTP server and the panel run unchanged.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import gzip
import hashlib
import json
import logging
import math
import os
import shutil
import uuid
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import event_study as es
from .session import StaleRequest, WorkerError

log = logging.getLogger("stata_apps.mock")

DATA_DIR = Path(__file__).with_name("mock_data")
DATASETS = ("main", "dgp", "no_never")
DEFAULT_DATASET = "main"
NOTICE_ZH = "模拟数据 / Mock，不是真实 Stata 结果"
NOTICE_EN = "Mock data: not a live Stata result"
SAMPLE_CACHE_SIZE = es.SAMPLE_CACHE_SIZE


# ------------------------------------------------------------- snapshots ----
@lru_cache(maxsize=None)
def load_snapshot(name: str) -> dict:
    p = DATA_DIR / f"{name}.json.gz"
    with gzip.open(p, "rt", encoding="utf-8") as f:
        snap = json.load(f)
    snap["_est_index"] = {e["key"]: e for e in snap["estimates"]}
    snap["_fixed_index"] = {e["key"]: e for e in snap["fixed"]}
    return snap


@lru_cache(maxsize=None)
def load_kit() -> dict:
    with gzip.open(DATA_DIR / "kit.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=None)
def load_chart() -> dict:
    """Chart Kit recordings (scripts/record_chart.py): tk_firms.csv + ck_setup.do."""
    with gzip.open(DATA_DIR / "chart.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


def available_datasets() -> list[dict]:
    out = []
    for name in DATASETS:
        try:
            s = load_snapshot(name)
        except OSError:
            continue
        out.append({"name": name, "title_zh": s["title_zh"], "title_en": s["title_en"], "csv": s["csv"],
                    "description_zh": s["description_zh"], "n_estimates": len(s["estimates"]),
                    "n_fixed": len(s["fixed"])})
    return out


def spec_key(p: dict) -> str:
    """Lookup key of one specification (order of controls / FE / clusters does not matter)."""
    return json.dumps([sorted(p["controls"]), sorted(p["absorb"]), sorted(p["cluster"]), int(p["lead_min"]),
                       int(p["lag_max"]), int(p["base"]), p["endpoints"]], separators=(",", ":"))


def _key_spec(key: str) -> dict:
    c, a, k, lo, hi, b, ep = json.loads(key)
    return {"controls": c, "absorb": a, "cluster": k, "lead_min": lo, "lag_max": hi, "base": b, "endpoints": ep}


def recorded_grid(name: str) -> dict:
    """The recorded specifications in a form the panel can use to offer only those (no numbers in it).

    ``specs``: every single specification with a recorded result; ``fixed``: recorded (baseline, current)
    pairs for the fixed sample. Specifications the real backend refused are left out (nothing to show).
    """
    s = load_snapshot(name)
    specs = [_key_spec(e["key"]) for e in s["estimates"] if not e.get("error")]
    fixed = [[_key_spec(k) for k in e["key"].split("|")] for e in s["fixed"]]
    return {"specs": specs, "fixed": fixed}


def fixed_key(base: dict, cur: dict) -> str:
    return spec_key(base) + "|" + spec_key(cur)


def bits_to_set(bits: str) -> frozenset[int]:
    raw = base64.b64decode(bits)
    return frozenset(i * 8 + j for i, byte in enumerate(raw) for j in range(8) if byte >> j & 1)


def set_to_bits(idx: set[int] | frozenset[int], size: int) -> str:
    raw = bytearray((size + 7) // 8)
    for i in idx:
        raw[i // 8] |= 1 << (i % 8)
    return base64.b64encode(bytes(raw)).decode()


# ------------------------------------------------------- t quantile ----
# Same algorithm as frontend/src/stats.ts (our own code): Lanczos log-gamma, Lentz continued fraction
# for the regularised incomplete beta, bisection for the inverse.
def _beta_cf(a: float, b: float, x: float) -> float:
    tiny = 1e-300
    c, d = 1.0, 1 - (a + b) * x / (a + 1)
    d = 1 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 1001):
        m2 = 2 * m
        aa = m * (b - m) * x / ((a + m2 - 1) * (a + m2))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (a + b + m) * x / ((a + m2) * (a + m2 + 1))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-16:
            break
    return h


def _inc_beta(x: float, a: float, b: float) -> float:
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x))
    if x < (a + 1) / (a + b + 2):
        return bt * _beta_cf(a, b, x) / a
    return 1 - bt * _beta_cf(b, a, 1 - x) / b


def ttail(df: float, t: float) -> float:
    half = 0.5 * _inc_beta(df / (df + t * t), df / 2, 0.5)
    return half if t >= 0 else 1 - half


def invttail(df: float, p: float) -> float:
    if p > 0.5:
        return -invttail(df, 1 - p)
    lo, hi = 0.0, 1.0
    while ttail(df, hi) > p:
        hi *= 2
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if mid in (lo, hi):
            break
        if ttail(df, mid) > p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


# --------------------------------------------------------------- session ----
class MockError(WorkerError):
    pass


def _not_recorded(what: str, snap: dict) -> MockError:
    g = snap["grid"]
    return MockError(
        f"Mock 引擎没有录制这个{what}（这不是 Stata 的报错）。数据集 {snap['name']} 录制的范围：控制变量 "
        f"{g['controls_zh']}；窗口最早 {g['lead_min']}、最晚 {g['lag_max']}；基期 −1；{g['other_zh']}。"
        f" / The Mock engine has no recorded result for this {what} (not a Stata error); see mock_data/README.md.",
        "MockNotRecorded")


class MockSession:
    """Drop-in replacement for ``StataSession`` backed by recorded snapshots."""

    engine = "mock"

    def __init__(self, dataset: str | None = None, delay_ms: int | None = None) -> None:
        self.dataset = dataset or os.environ.get("STATA_APPS_MOCK_DATASET") or DEFAULT_DATASET
        load_snapshot(self.dataset)
        self.delay_s = (delay_ms if delay_ms is not None else int(os.environ.get("STATA_APPS_MOCK_DELAY_MS", "150"))) / 1000
        self._sid = "mock-" + uuid.uuid4().hex[:7]
        self.epoch = 0
        self.resets = 0
        self.last_reset_reason: str | None = None
        self.requests = 0
        self._cache: OrderedDict[str, frozenset[int]] = OrderedDict()
        self._lock: asyncio.Lock | None = None

    # ------------------------------------------------- StataSession API ----
    @property
    def session_id(self) -> str:
        return self._sid

    @property
    def worker_pid(self) -> None:
        return None

    def alive(self) -> bool:
        return True

    def shutdown(self) -> None:
        pass

    def mock_info(self) -> dict:
        s = load_snapshot(self.dataset)
        return {"notice_zh": NOTICE_ZH, "notice_en": NOTICE_EN, "dataset": self.dataset, "title_zh": s["title_zh"],
                "csv": s["csv"], "recorded_with": s["recorded_with"], "recorded_at": s["recorded_at"],
                "datasets": available_datasets(), "recorded": recorded_grid(self.dataset)}

    async def status(self) -> dict:
        s = load_snapshot(self.dataset)
        return {
            "session_id": self._sid, "epoch": self.epoch, "worker_started": True, "worker_alive": True,
            "worker_dead_pending_reset": False, "worker_pid": None, "worker_exit_code": None,
            "resets": self.resets, "last_reset_reason": self.last_reset_reason, "requests": self.requests,
            "stata": {"stata_version": "mock (" + s["recorded_with"]["stata_version"] + " recordings)",
                      "edition": "mock", "engine": "mock"},
            "main_pid": os.getpid(), "job_object": False, "engine": "mock",
        }

    async def restart(self, reason: str) -> dict:
        old = self._sid
        self._sid = "mock-" + uuid.uuid4().hex[:7]
        self.epoch = 0
        self.resets += 1
        self.last_reset_reason = reason
        self._cache.clear()
        return {"old_session_id": old, "session_id": self._sid, "epoch": self.epoch}

    async def call(self, op: str, args: dict | None = None, *, timeout: float | None = None,
                   bump_epoch: bool = False, expect: tuple[str | None, int | None] | None = None,
                   ) -> tuple[dict, str, int]:
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:  # serial, like the single Stata worker
            self.requests += 1
            if expect is not None:
                req_sid, req_epoch = expect
                if (req_sid is not None and req_sid != self._sid) or (req_epoch is not None and req_epoch != self.epoch):
                    raise StaleRequest(req_sid, req_epoch, self._sid, self.epoch)
            if bump_epoch:
                self.epoch += 1
            epoch = self.epoch
            fn = getattr(self, f"_op_{op}", None)
            if fn is None:
                raise WorkerError(f"Mock engine: operation {op!r} is not available without Stata", "MockUnsupported")
            if op.startswith("es_") and op != "es_critical_value" and self.delay_s > 0:
                await asyncio.sleep(self.delay_s)  # feel of a real estimate; exercises Latest-Wins
            return fn(dict(args or {})), self._sid, epoch

    # ------------------------------------------------------------- ops ----
    def _snap(self) -> dict:
        return load_snapshot(self.dataset)

    def _op_run(self, args: dict) -> dict:
        code = (args.get("code") or "").strip()
        words = code.split()
        if len(words) == 3 and words[:2] == ["mock", "use"] and words[2] in DATASETS:
            self.dataset = words[2]
            self._cache.clear()
            s = self._snap()
            out = f". {code}\n(Mock engine) dataset {s['name']}: {s['csv']} ({s['open']['N']} observations)"
            return {"rc": 0, "error": None, "output": out, "truncated": False, "output_chars_total": len(out),
                    "frame": "default", "mock": True}
        msg = (f"Mock engine: no Stata here. Only `mock use <{'|'.join(DATASETS)}>` is understood "
               "(模拟引擎：没有 Stata，只能用 mock use 切换预置数据)")
        return {"rc": 199, "error": msg, "output": f". {code}\n{msg}\nr(199);", "truncated": False,
                "output_chars_total": 0, "frame": "default", "mock": True}

    def _op_inspect(self, args: dict) -> dict:
        if args.get("what", "data") != "data":
            raise WorkerError("Mock engine: only what='data' is recorded", "MockUnsupported")
        return copy.deepcopy(self._snap()["inspect_data"])

    def _check_roles(self, args: dict) -> dict:
        s = self._snap()
        roles = s["open"]["roles"]
        for k in ("outcome", "id", "time", "first_treat"):
            if args.get(k) != roles[k]:
                raise MockError(
                    f"Mock dataset {s['name']} uses {k}={roles[k]!r}, got {args.get(k)!r}. Mock 数据集 {s['name']} 的变量是 "
                    f"结果 {roles['outcome']}、个体 {roles['id']}、时间 {roles['time']}、首次处理 {roles['first_treat']}"
                    f"{'、处理 ' + roles['treat'] if roles.get('treat') else ''}。", "ESInputError")
        if (args.get("treat") or None) != roles.get("treat"):
            raise _not_recorded("处理指示变量 treat 设置", s)
        return roles

    def _op_es_open(self, args: dict) -> dict:
        s = self._snap()
        self._check_roles(args)
        cfg = copy.deepcopy(s["open"])
        varnames = {v["name"] for v in s["inspect_data"]["variables"]}
        for key, field in (("controls", "control_candidates"), ("fe_candidates", None), ("cluster_candidates", None)):
            want = args.get(key)
            if want is None:
                continue
            for v in want:
                if v not in varnames:
                    raise MockError(f"{key}: variable {v} not found (变量 {v} 不存在)", "ESInputError")
            if field:
                cfg[field] = [v for v in want if v in s["open"][field]]
                cfg["control_candidates_auto"] = False
        return cfg

    def _lookup(self, p: dict, allow: bool) -> dict:
        s = self._snap()
        e = s["_est_index"].get(spec_key(p))
        if e is None:
            raise _not_recorded("规格", s)
        if e.get("error"):  # the real backend refused this spec: same message, same kind
            raise WorkerError(e["error"]["message"], e["error"]["kind"])
        res = copy.deepcopy(e["result_allow"] if allow and e.get("result_allow") else e["result"])
        return {"res": res, "bits": e["sample_bits"]}

    def _sample(self, rec_sample: dict, bits: str, token: str | None, compare_to: list | None) -> dict:
        keys = bits_to_set(bits)
        out = {"key": rec_sample["key"], "n": len(keys), "hash": rec_sample["hash"], "token": token, "compare": {}}
        for ref in compare_to or []:
            if not isinstance(ref, str):
                continue
            other = self._cache.get(ref)
            out["compare"][ref] = ({"available": False} if other is None else
                                   {"available": True, "same": other == keys, "n_ref": len(other),
                                    "only_here": len(keys - other), "only_ref": len(other - keys)})
        if token:
            self._cache[token] = keys
            self._cache.move_to_end(token)
            while len(self._cache) > SAMPLE_CACHE_SIZE:
                self._cache.popitem(last=False)
        return out

    def _check_vars(self, p: dict) -> None:
        """Same checks and messages as event_study._check_all_exist, against the recorded variable list."""
        variables = {v["name"]: v for v in self._snap()["inspect_data"]["variables"]}
        frame = self._snap()["inspect_data"].get("frame", "default")
        roles = [(r, p[r]) for r in ("outcome", "id", "time", "first_treat")]
        roles += [("treat", p["treat"])] if p.get("treat") else []
        roles += [(r, v) for r in ("controls", "absorb", "cluster") for v in p.get(r) or []]
        for role, name in roles:
            v = variables.get(name)
            if v is None:
                raise MockError(f"{role}: variable {name!r} not found in frame {frame!r}", "ESInputError")
            if str(v.get("type", "")).startswith("str"):
                raise MockError(f"{role}: {name!r} is a string variable; a numeric variable is required",
                                "ESInputError")

    def _validated(self, args: dict) -> dict:
        try:
            p = es.validate(args)
        except es.ESInputError as exc:
            raise MockError(str(exc), "ESInputError") from None
        self._check_vars(p)
        if abs(p["level"] - es.DEFAULT_LEVEL) > 1e-9:
            raise _not_recorded("置信水平（只录制了 95%，面板里换置信水平不需要后端）", self._snap())
        return p

    def _op_es_estimate(self, args: dict) -> dict:
        p = self._validated(args)
        self._check_roles(args)
        hit = self._lookup(p, bool(args.get("allow_underidentified")))
        res = hit["res"]
        res["sample"] = self._sample(res["sample"], hit["bits"], args.get("sample_token"), args.get("compare_to"))
        return res

    def _op_es_fixed_sample(self, args: dict) -> dict:
        try:
            common, specs = es.validate_fixed(args)
        except es.ESInputError as exc:
            raise MockError(str(exc), "ESInputError") from None
        for sp in specs:
            self._check_vars(sp)
        self._check_roles(args)
        s = self._snap()
        if len(specs) != 2 or [sp.get("label") for sp in specs] != ["baseline", "current"]:
            raise _not_recorded("固定样本组合（只录制了 基准 + 当前 两个规格）", s)
        e = s["_fixed_index"].get(fixed_key(specs[0], specs[1]))
        if e is None:
            raise _not_recorded("固定样本组合（只录制了只改控制变量的组合）", s)
        allow = bool(args.get("allow_underidentified"))
        res = copy.deepcopy(e["result_allow"] if allow and e.get("result_allow") else e["result"])
        res["sample"] = self._sample(res["sample"], e["sample_bits"], args.get("sample_token"), args.get("compare_to"))
        return res

    # the roles and group counts real Stata reports for tk_firms + the demo setup (kit/ops.py _var_role):
    # bt / bg (band demo, 16 rows), tie (edge list, 150 rows) and event (one row per firm) are codes on few rows
    MOCK_ROLES = {"firm": "id", "year": "time", "industry": "category", "soe": "category", "treat": "category",
                  "post": "category", "region": "category", "bg": "other", "event": "other", "bt": "other",
                  "tie": "other"}
    MOCK_LEVELS = {"industry": 8, "soe": 2, "treat": 2, "post": 2, "region": 3, "bg": 2, "event": 2, "bt": 8, "tie": 4}

    def _op_kit(self, args: dict) -> dict:
        """Table Kit: raw recipe results recorded with real Stata on tests/data/tk_firms.csv (scripts/record_kit.py).
        The Mock's own preset dataset does not matter here: only the recorded requests are available."""
        rec = load_kit()
        r = args.get("recipe")
        if r == "vars":  # the Table Kit list + what the Chart Kit recordings add (margin)
            out = copy.deepcopy(rec["vars"])
            have = {v["name"] for v in out["vars"]}
            out["vars"] += [v for v in load_chart()["vars"]["vars"] if v["name"] not in have]
            for v in out["vars"]:  # the roles real Stata reports for tk_firms (kit/ops.py _var_role; recorded before roles)
                v["role"] = None if v.get("is_string") else self.MOCK_ROLES.get(v["name"]) or                     ("category" if v.get("value_label") else "continuous")
                v["levels"] = self.MOCK_LEVELS.get(v["name"])
            return out
        if r == "estimates":
            out = copy.deepcopy(rec["estimates"])
            out["names"] += [n for n in load_chart()["estimates"]["names"] if n not in out["names"]]
            return out
        if r == "chart":
            ch = load_chart()["recipes"]
            k = json.dumps(args, sort_keys=True, separators=(",", ":"))
            if k not in ch:
                raise WorkerError("Mock engine: this chart was not recorded (模拟引擎没有录制这张图). Recorded: "
                                  + "; ".join(sorted({json.loads(x)["kind"] + " " + " ".join(
                                      json.loads(x).get("y") or json.loads(x).get("estimates") or [])
                                      for x in ch})), "MockError")
            return copy.deepcopy(ch[k])
        k = json.dumps(args, sort_keys=True, separators=(",", ":"))
        if k not in rec["recipes"]:
            raise WorkerError("Mock engine: this table was not recorded (模拟引擎没有录制这张表). Recorded: "
                              + "; ".join(sorted({json.loads(x)["recipe"] + " " + " ".join(json.loads(x).get("vars") or
                                          json.loads(x).get("estimates") or []) for x in rec["recipes"]})),
                              "MockError")
        return copy.deepcopy(rec["recipes"][k])

    def _op_graph(self, args: dict) -> dict:
        """Graph Viewer: one graph recorded with real Stata (scripts/record_chart.py: graph_demo.svg / .png). No PDF
        (that needs Stata's graph export)."""
        names = ["ck_demo"]
        if args.get("action", "list") == "list":
            return {"graphs": names, "current": "ck_demo"}
        name = args.get("name") or "ck_demo"
        if name not in names:
            raise WorkerError(f"graph {name!r} is not in memory; graphs: ck_demo", "ValueError")
        fmt = args.get("format")
        if fmt not in ("svg", "png"):
            raise WorkerError("Mock engine: only SVG and PNG of the recorded graph are available (no Stata to export "
                              "PDF)", "MockUnsupported")
        path = Path(args["path"])
        shutil.copyfile(DATA_DIR / f"graph_demo.{fmt}", path)
        return {"name": name, "path": str(path), "format": fmt, "bytes": path.stat().st_size, "graphs": names}

    def _op_es_critical_value(self, args: dict) -> dict:
        try:
            df, level = float(args["df"]), float(args["level"])
        except (KeyError, TypeError, ValueError):
            raise MockError("df and level must be numbers", "ESInputError") from None
        if not (df > 0 and 50 <= level < 100):
            raise MockError("need df > 0 and 50 <= level < 100", "ESInputError")
        return {"dist": "t", "df": df, "level": level, "t_crit": invttail(df, (1 - level / 100) / 2)}


def snapshot_digest(name: str) -> str:
    return hashlib.sha256((DATA_DIR / f"{name}.json.gz").read_bytes()).hexdigest()[:16]

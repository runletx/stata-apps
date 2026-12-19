"""Record the Mock engine's snapshots with REAL Stata (needs a licensed Stata).

    uv run python scripts/record_mock.py            # all datasets
    uv run python scripts/record_mock.py main       # one dataset

For each dataset in tests/data it loads the CSV into a fresh Stata session (the same worker the MCP server
uses), runs the Event Study Lab's open check and every specification of a fixed grid through the real
backend (event_study.py + reghdfe), and writes src/stata_apps/mock_data/<name>.json.gz. The e(sample) of
each fit is stored as a bitmap over the unit+time keys so the Mock can reproduce the panel's
sample-change messages exactly. Nothing in the snapshot is computed outside Stata.
"""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import itertools
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from stata_apps import __version__  # noqa: E402
from stata_apps import event_study as es  # noqa: E402
from stata_apps.mock_engine import DATA_DIR, fixed_key, set_to_bits, spec_key  # noqa: E402
from stata_apps.session import StataSession, WorkerError  # noqa: E402

DATA = ROOT / "tests" / "data"

WINDOWS_LEAD = (-3, -5, -8)
WINDOWS_LAG = (3, 5, 8)

DATASETS = {
    "main": {
        "csv": "es_main.csv",
        "title_zh": "交错处理 + 从未处理组（es_main）",
        "title_en": "Staggered adoption with never-treated units (es_main)",
        "description_zh": "244 个个体 × 2001–2014 年；60 个从未处理个体，三个处理批次（2004/2008/2011）；控制变量 x、z 有缺失；"
                          "有 singleton；state 只有 12 个（聚类数少的提醒）。",
        "open_args": {"outcome": "y", "id": "id", "time": "year", "first_treat": "g", "treat": None,
                      "controls": ["x", "z"], "fe_candidates": None, "cluster_candidates": ["state"]},
        "controls": [[], ["x"], ["z"], ["x", "z"]],
        "leads": WINDOWS_LEAD, "lags": WINDOWS_LAG,
        "clusters": [["id"], ["state"]],
        "absorbs": [["id", "year"]],
        "extra_absorbs": [["id"], ["year"]],  # with the default window/endpoints/cluster, every control set
        "controls_zh": "无 / x / z / x+z 任意组合",
        "other_zh": "端点 bin 或 trim；聚类 id 或 state；固定效应 个体+时间（另录制了只有个体或只有时间、默认窗口和聚类的组合）；"
                    "固定样本：默认窗口下任意两组控制变量",
    },
    "dgp": {
        "csv": "es_dgp.csv",
        "title_zh": "已知真实效应（es_dgp）",
        "title_en": "Known true effects (es_dgp)",
        "description_zh": "1,500 个个体 × 12 期；真实效应：处理前为 0，rel=0..4 依次为 1.0、1.2、1.4、1.6、1.8，rel≥5 为 2.0；"
                          "控制变量 x 的真实系数 0.5。可以对照图上的系数看估计是否接近真实值。",
        "open_args": {"outcome": "y", "id": "id", "time": "time", "first_treat": "g", "treat": None,
                      "controls": ["x"], "fe_candidates": None, "cluster_candidates": None},
        "controls": [[], ["x"]],
        "leads": WINDOWS_LEAD, "lags": WINDOWS_LAG,
        "clusters": [["id"]],
        "absorbs": [["id", "time"]],
        "extra_absorbs": [],
        "controls_zh": "无 / x",
        "other_zh": "端点 bin 或 trim；聚类 id；固定效应 个体+时间；固定样本：默认窗口下任意两组控制变量",
    },
    "no_never": {
        "csv": "es_no_never.csv",
        "title_zh": "没有从未处理组（es_no_never）",
        "title_en": "No never-treated units (es_no_never)",
        "description_zh": "150 个个体 × 12 期，批次 4/7/10，全部最终被处理。默认窗口靠端点合并才识别（醒目提示）；"
                          "把窗口放宽到 −9..8 会识别不足（不出图）。",
        "open_args": {"outcome": "y", "id": "id", "time": "time", "first_treat": "g", "treat": None,
                      "controls": ["x"], "fe_candidates": None, "cluster_candidates": None},
        "controls": [[], ["x"]],
        "leads": WINDOWS_LEAD + (-9,), "lags": WINDOWS_LAG,
        "clusters": [["id"]],
        "absorbs": [["id", "time"]],
        "extra_absorbs": [],
        "controls_zh": "无 / x",
        "other_zh": "端点 bin 或 trim；聚类 id；固定效应 个体+时间；窗口最早还可选 −9（识别不足的例子）；固定样本：默认窗口下任意两组控制变量",
    },
}


def _spec(controls, absorb, cluster, lo, hi, endpoints) -> dict:
    return {"controls": list(controls), "absorb": list(absorb), "cluster": list(cluster), "lead_min": lo,
            "lag_max": hi, "base": es.DEFAULT_BASE, "endpoints": endpoints}


def grid(d: dict) -> list[dict]:
    out = []
    for c, a, cl, lo, hi, ep in itertools.product(d["controls"], d["absorbs"], d["clusters"], d["leads"], d["lags"],
                                                  ("bin", "trim")):
        out.append(_spec(c, a, cl, lo, hi, ep))
    for c, a in itertools.product(d["controls"], d["extra_absorbs"]):
        out.append(_spec(c, a, d["clusters"][0], es.DEFAULT_LEAD_MIN, es.DEFAULT_LAG_MAX, es.DEFAULT_ENDPOINTS))
    return out


class Universe:
    """Index of unit+time keys (in first-seen order) for the sample bitmaps."""

    def __init__(self) -> None:
        self.idx: dict[tuple, int] = {}

    def bits(self, keys: list) -> list[int]:
        return [self.idx.setdefault(tuple(k), len(self.idx)) for k in keys]


async def record(name: str) -> dict:
    d = DATASETS[name]
    s = StataSession()
    t0 = time.time()
    try:
        csv = (DATA / d["csv"]).as_posix()
        res, _, _ = await s.call("run", {"code": f'clear all\nimport delimited using "{csv}", clear asdouble',
                                         "max_output_chars": 4000}, timeout=300, bump_epoch=True)
        assert res["rc"] == 0, res
        ver, _, _ = await s.call("run", {"code": "which reghdfe", "echo": False, "max_output_chars": 2000}, timeout=60)
        info = (await s.status())["stata"]
        inspect_data, _, _ = await s.call("inspect", {"what": "data", "names": []}, timeout=120)
        oa = d["open_args"]
        opened, _, _ = await s.call("es_open", oa, timeout=300)
        roles = {k: oa[k] for k in ("outcome", "id", "time", "first_treat", "treat")}
        uni = Universe()
        estimates, pending_bits = [], []
        for sp in grid(d):
            args = {**roles, **sp, "level": es.DEFAULT_LEVEL, "allow_underidentified": False,
                    "_export_sample_keys": True}
            try:
                r, _, _ = await s.call("es_estimate", args, timeout=600)
            except WorkerError as exc:
                print(f"  [{name}] {spec_key(sp)}: Stata/backend error recorded: {exc}")
                estimates.append({"key": spec_key(es.validate({**roles, **sp})), "spec": sp,
                                  "error": {"message": str(exc), "kind": exc.kind}})
                continue
            entry = {"key": spec_key(es.validate({**roles, **sp})), "spec": sp, "result": r}
            if r["identification"]["status"] == "underidentified":
                ra, _, _ = await s.call("es_estimate", {**args, "allow_underidentified": True}, timeout=600)
                ra["sample"].pop("keys", None)
                entry["result_allow"] = ra
            pending_bits.append((entry, uni.bits(r["sample"].pop("keys"))))
            estimates.append(entry)
        fixed = []
        for cb, cc in itertools.product(d["controls"], d["controls"]):
            base = _spec(cb, d["absorbs"][0], d["clusters"][0], es.DEFAULT_LEAD_MIN, es.DEFAULT_LAG_MAX, es.DEFAULT_ENDPOINTS)
            cur = _spec(cc, d["absorbs"][0], d["clusters"][0], es.DEFAULT_LEAD_MIN, es.DEFAULT_LAG_MAX, es.DEFAULT_ENDPOINTS)
            fargs = {**roles, "allow_underidentified": False, "_export_sample_keys": True,
                     "specs": [{**base, "level": es.DEFAULT_LEVEL, "label": "baseline"},
                               {**cur, "level": es.DEFAULT_LEVEL, "label": "current"}]}
            try:
                r, _, _ = await s.call("es_fixed_sample", fargs, timeout=600)
            except WorkerError as exc:
                print(f"  [{name}] fixed {cb} vs {cc}: error: {exc}")
                continue
            entry = {"key": fixed_key(base, cur), "baseline": base, "current": cur, "result": r}
            pending_bits.append((entry, uni.bits(r["sample"].pop("keys"))))
            fixed.append(entry)
        size = len(uni.idx)
        for entry, idx in pending_bits:
            entry["sample_bits"] = set_to_bits(set(idx), size)
        csv_bytes = (DATA / d["csv"]).read_bytes()
        snap = {
            "format": 1, "name": name, "csv": f"tests/data/{d['csv']}",
            "csv_sha256": hashlib.sha256(csv_bytes).hexdigest(),
            "title_zh": d["title_zh"], "title_en": d["title_en"], "description_zh": d["description_zh"],
            "recorded_at": time.strftime("%Y-%m-%d"),
            "recorded_with": {"stata_version": f"Stata {info.get('stata_version')} {info.get('edition', '')}".strip(),
                              "stata_apps": __version__,
                              "reghdfe": next((ln.strip().lstrip("*!").strip() for ln in ver["output"].splitlines()
                                               if ln.strip().startswith("*!") and "version" in ln.lower()), None)},
            "grid": {"controls_zh": d["controls_zh"], "lead_min": "、".join(str(x) for x in sorted(d["leads"], reverse=True)),
                     "lag_max": "、".join(str(x) for x in d["lags"]), "other_zh": d["other_zh"]},
            "open_args": oa, "open": opened, "inspect_data": inspect_data,
            "universe_size": size, "estimates": estimates, "fixed": fixed,
        }
        print(f"[{name}] {len(estimates)} estimates, {len(fixed)} fixed-sample pairs, {size} unit+time keys, "
              f"{time.time() - t0:.1f}s")
        return snap
    finally:
        s.shutdown()


def main(names: list[str]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    for name in names or list(DATASETS):
        snap = asyncio.run(record(name))
        raw = json.dumps(snap, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        out = DATA_DIR / f"{name}.json.gz"
        # mtime=0: the file only changes when the content changes
        with open(out, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0, filename="") as gz:
            gz.write(raw)
        print(f"  -> {out.relative_to(ROOT)} ({out.stat().st_size / 1024:.0f} KB, raw {len(raw) / 1024:.0f} KB)")


if __name__ == "__main__":
    main(sys.argv[1:])

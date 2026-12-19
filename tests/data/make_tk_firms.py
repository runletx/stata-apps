"""Generate the Table Kit demo / test dataset ``tk_firms.csv`` (synthetic firm panel; numbers are made up).

Run:  uv run python tests/data/make_tk_firms.py
Pure standard library with a fixed seed: byte-for-byte reproducible. 240 firms x 8 years (2015-2022).
Some missing values (lev about 3 %, kz about 6 %, roa about 1 %) so that pairwise and listwise samples differ.
Stata labels: ``tk_firms_setup.do`` (variable and value labels, then xtset firm year).
"""

from __future__ import annotations

import csv
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> Path:
    rng = random.Random(20261212)
    rows = []
    for f in range(1, 241):
        soe = 1 if rng.random() < 0.35 else 0
        treat = 1 if rng.random() < 0.45 else 0
        industry = rng.randint(1, 8)
        alpha = rng.gauss(0, 0.05)
        size0 = rng.gauss(22.4, 1.2)
        for year in range(2015, 2023):
            post = 1 if year >= 2019 else 0
            size = size0 + 0.08 * (year - 2015) + rng.gauss(0, 0.25)
            lev = min(0.98, max(0.02, 0.45 + 0.03 * (size - 22.4) + rng.gauss(0, 0.2)))
            roa = rng.gauss(0.05 - 0.04 * (lev - 0.45), 0.035)
            slack = max(-0.2, rng.gauss(0.35 - 0.3 * (lev - 0.45), 0.18))
            kz = rng.gauss(1.3 + 2.0 * (lev - 0.45) - 4.0 * (roa - 0.05), 0.8)
            res = (0.12 + alpha + 0.03 * treat * post + 0.012 * (size - 22.4) - 0.04 * (lev - 0.45)
                   + 0.18 * (roa - 0.05) + 0.01 * soe + 0.004 * (year - 2015) + rng.gauss(0, 0.07))
            row = {"firm": f, "year": year, "industry": industry, "soe": soe, "treat": treat, "post": post,
                   "resilience": round(res, 6), "slack": round(slack, 6), "size": round(size, 6),
                   "lev": round(lev, 6), "roa": round(roa, 6), "kz": round(kz, 6)}
            if rng.random() < 0.03:
                row["lev"] = ""
            if rng.random() < 0.06:
                row["kz"] = ""
            if rng.random() < 0.01:
                row["roa"] = ""
            rows.append(row)
    path = HERE / "tk_firms.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return path


if __name__ == "__main__":
    print(main())

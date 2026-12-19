"""Generate the standard event-study test datasets.

Run:  uv run python tests/data/make_datasets.py
Output: CSV files next to this script. Pure standard library (``random``) with
fixed seeds, so the files are byte-for-byte reproducible; ``test_datasets_reproducible``
checks that.

Floats are written with ``repr`` (exact round trip) except the large DGP file,
where values are rounded to 6 decimals to keep the file small. Rounding does
not matter for the tests: es_estimate and the hand-written Stata reference both
read the same file.

Missing values are written as empty fields (Stata ``import delimited`` reads
them as ``.``). See README.md in this folder for what each file covers.
"""

from __future__ import annotations

import csv
import math
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _write(name: str, header: list[str], rows: list[list], *, digits: int | None = None) -> Path:
    path = HERE / name

    def fmt(v):
        if v is None:
            return ""
        if isinstance(v, float):
            return repr(round(v, digits)) if digits is not None else repr(v)
        return str(v)

    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(header)
        for r in rows:
            w.writerow([fmt(v) for v in r])
    return path


def make_main() -> Path:
    """Staggered adoption + never-treated + missing controls + singletons + out-of-window periods.

    Units 1..240, years 2001..2014.  id % 4: 0 -> never treated, 1 -> g=2004,
    2 -> g=2008, 3 -> g=2011.  Cohort 2004 reaches rel=+10 and cohort 2011 starts
    at rel=-10, so both endpoints of the default window (-5..5) have
    out-of-window treated observations.

    Special units:
      241  never treated, one observation only            -> singleton (id FE)
      242  g=2008, one observation only (year 2009)        -> singleton (id FE)
      243  never treated, x non-missing only in 2005       -> singleton in the spec with x
      244  g=2008, x non-missing only in 2005 and 2006, z missing in 2006
           -> in the fixed-sample intersection of a spec with x and a spec
              with z only 2005 survives, which then becomes a singleton:
              forces a second fixed-sample iteration.
    x is missing for ~6% of the regular observations; z for ~4%.
    state = 1 + id % 12 (12 clusters, for the few-clusters warning).
    """
    rng = random.Random(20261211)
    rows = []
    years = list(range(2001, 2015))
    cohort = {0: None, 1: 2004, 2: 2008, 3: 2011}
    for i in range(1, 241):
        g = cohort[i % 4]
        a = rng.gauss(0, 1)
        for t in years:
            x = rng.gauss(0, 1)
            z = rng.gauss(0, 1)
            rel = None if g is None else t - g
            te = 0.0 if rel is None or rel < 0 else 0.5 + 0.1 * min(rel, 8)
            y = a + 0.15 * (t - 2000) + 0.3 * x - 0.2 * z + te + rng.gauss(0, 1)
            xm = None if rng.random() < 0.06 else x
            zm = None if rng.random() < 0.04 else z
            d = 0 if g is None else int(t >= g)
            rows.append([i, t, g, d, 1 + i % 12, y, xm, zm])
    # 241, 242: single-observation units
    rows.append([241, 2007, None, 0, 2, rng.gauss(0, 1), rng.gauss(0, 1), rng.gauss(0, 1)])
    rows.append([242, 2009, 2008, 1, 3, rng.gauss(0, 1) + 1, rng.gauss(0, 1), rng.gauss(0, 1)])
    # 243: x observed once
    for t in years:
        rows.append([243, t, None, 0, 4, rng.gauss(0, 1) + 0.15 * (t - 2000),
                     rng.gauss(0, 1) if t == 2005 else None, rng.gauss(0, 1)])
    # 244: x observed in 2005, 2006; z missing in 2006
    for t in years:
        rows.append([244, t, 2008, int(t >= 2008), 5, rng.gauss(0, 1) + 0.15 * (t - 2000),
                     rng.gauss(0, 1) if t in (2005, 2006) else None,
                     None if t == 2006 else rng.gauss(0, 1)])
    return _write("es_main.csv", ["id", "year", "g", "d", "state", "y", "x", "z"], rows)


def make_no_never() -> Path:
    """Everyone is eventually treated (no never-treated units).

    150 units, years 1..12, cohorts 4, 7, 10 (50 each).  Relative time runs
    from -9 (cohort 10, year 1) to +8 (cohort 4, year 12).  With the full
    window -9..8 every relative period has its own dummy and the fully dynamic
    TWFE model is not identified (rel = year - g is spanned by unit and year
    FE): one more period than the base is collinear.
    """
    rng = random.Random(20261212)
    rows = []
    for i in range(1, 151):
        g = (4, 7, 10)[(i - 1) % 3]
        a = rng.gauss(0, 1)
        for t in range(1, 13):
            rel = t - g
            te = 0.0 if rel < 0 else 0.4 + 0.1 * rel
            x = rng.gauss(0, 1)
            y = a + 0.2 * t + 0.3 * x + te + rng.gauss(0, 1)
            rows.append([i, t, g, y, x])
    return _write("es_no_never.csv", ["id", "time", "g", "y", "x"], rows)


def make_gaps() -> Path:
    """An event period with no observations at all.

    120 units, years 1..12; id % 3: 0 never, 1 -> g=5, 2 -> g=8.  Every
    treated observation with rel == +2 is removed (unbalanced panel), so the
    rel=+2 dummy is all zero and must be reported as omitted (no observations).
    The tests additionally drop rel == -1 in Stata to get an empty base period.
    """
    rng = random.Random(20261213)
    rows = []
    for i in range(1, 121):
        g = (None, 5, 8)[i % 3]
        a = rng.gauss(0, 1)
        for t in range(1, 13):
            rel = None if g is None else t - g
            if rel == 2:
                continue
            te = 0.0 if rel is None or rel < 0 else 1.0
            x = rng.gauss(0, 1)
            rows.append([i, t, g, a + 0.1 * t + 0.3 * x + te + rng.gauss(0, 1), x])
    return _write("es_gaps.csv", ["id", "time", "g", "y", "x"], rows)


def make_nonabsorbing() -> Path:
    """Treatment that is not absorbing.

    60 units, years 2001..2010; id % 3: 0 never, 1 -> g=2004, 2 -> g=2007.
    ``d`` is the treatment indicator, ``g`` the first treatment year, and
    ``g_bad`` a first-treatment variable that varies within a unit.
      unit 7: d switches on in 2004 (g=2004) and OFF again from 2007 on
              (g stays 2004, so only a check against d can detect it);
      unit 9: g_bad = 2007 for 2001..2005 and 2008 afterwards.
    """
    rng = random.Random(20261214)
    rows = []
    for i in range(1, 61):
        g = (None, 2004, 2007)[i % 3]
        for t in range(2001, 2011):
            d = 0 if g is None else int(t >= g)
            if i == 7 and t >= 2007:
                d = 0
            g_bad = g
            if i == 9:
                g_bad = 2007 if t <= 2005 else 2008
            y = rng.gauss(0, 1) + 0.5 * d
            rows.append([i, t, g, g_bad, d, y, rng.gauss(0, 1)])
    return _write("es_nonabsorbing.csv", ["id", "year", "g", "g_bad", "d", "y", "x"], rows)


TRUE_EFFECTS = {-5: 0.0, -4: 0.0, -3: 0.0, -2: 0.0, 0: 1.0, 1: 1.2, 2: 1.4, 3: 1.6, 4: 1.8, 5: 2.0}


def true_effect(rel: int | None) -> float:
    """Known dynamic effect of the DGP file: 0 before treatment, 1.0 + 0.2*min(rel, 5) after."""
    if rel is None or rel < 0:
        return 0.0
    return 1.0 + 0.2 * min(rel, 5)


def make_dgp() -> Path:
    """Large simulated panel with a known, cohort-homogeneous dynamic effect.

    1500 units x 12 years; cohorts 4, 6, 8 and never treated (375 each).
    Unit effects correlate with the cohort, the year effect is non-linear,
    and a control x (coefficient 0.5) trends with time.  The true effect is
    0 for rel < 0 and 1.0, 1.2, 1.4, 1.6, 1.8 for rel = 0..4, then 2.0 for
    rel >= 5 -- constant beyond the right endpoint and zero beyond the left
    one, so the binned -5..5 specification is correctly specified.
    """
    rng = random.Random(20261215)
    rows = []
    for i in range(1, 1501):
        k = i % 4
        g = (None, 4, 6, 8)[k]
        a = rng.gauss(0, 1) + 0.5 * k
        for t in range(1, 13):
            rel = None if g is None else t - g
            x = 0.1 * t + rng.gauss(0, 1)
            y = a + math.sin(t) + 0.05 * t * t + 0.5 * x + true_effect(rel) + rng.gauss(0, 1)
            rows.append([i, t, g, y, x])
    return _write("es_dgp.csv", ["id", "time", "g", "y", "x"], rows, digits=6)


def main() -> list[Path]:
    return [make_main(), make_no_never(), make_gaps(), make_nonabsorbing(), make_dgp()]


if __name__ == "__main__":
    for p in main():
        print(p.name, p.stat().st_size, "bytes")

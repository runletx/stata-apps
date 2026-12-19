"""Deterministic layouts of node-and-edge diagrams (Chart Kit 16th kind). Main process, no Stata.

A layout is not a statistic: it only places the nodes. It is computed here (not in the browser) so that the panel,
the paper SVG / PNG and the Stata PDF draw exactly the same picture, and it never uses random numbers: the same
data always give the same positions. Coordinates are normalised to [0, 1] x [0, 1] (x to the right, y downwards).

* :func:`mediation` -- x on the left, y on the right, mediators in a row above;
* :func:`layered` -- path diagrams (SEM): structural variables in columns by the longest path from the exogenous
  ones, measurement items stacked next to their latent variable (left of an exogenous latent, right of a final
  one, under the others);
* :func:`force` -- networks: Fruchterman-Reingold from a fixed circular start, a fixed number of iterations.
"""

from __future__ import annotations

import math


def _spread(n: int, lo: float, hi: float) -> list[float]:
    if n == 1:
        return [(lo + hi) / 2]
    return [lo + (hi - lo) * i / (n - 1) for i in range(n)]


def mediation(x: str, y: str, meds: list[str]) -> dict[str, tuple[float, float]]:
    """x left, y right; one mediator above, two above and below, three above / middle / below (no paths cross;
    with three the direct path bends around the middle one, see :func:`mediation_bend`)."""
    pos = {x: (0.1, 0.5), y: (0.9, 0.5)}
    ys = {1: [0.14], 2: [0.12, 0.88], 3: [0.1, 0.5, 0.9]}[len(meds)]
    for m, b in zip(meds, ys):
        pos[m] = (0.5, b)
    if len(meds) == 1:
        pos[x], pos[y] = (0.1, 0.8), (0.9, 0.8)
    return pos


def mediation_bend(meds: list[str]) -> bool:
    return len(meds) == 3


def layered(nodes: list[str], paths: list[tuple[str, str]], latent: set[str]) -> dict[str, tuple[float, float]]:
    """``paths``: (from, to). Measurement items = observed nodes whose parents are all latent and that have no
    children; the rest is laid out in columns by the longest path from the exogenous variables.

    a path that skips a column (gsem1: size -> perf next to size -> dig ->
    perf) gets a slot of its own in every column it crosses, so it never runs through a node there; columns are
    ordered by the mean slot of their parents (fewer crossings) and spread over the height; a column with one node
    sits level with the path that skips over the next column (the direct path runs straight along the bottom, the
    mediator above it: the mediation diagram's triangle) or between its neighbours."""
    parents: dict[str, list[str]] = {n: [] for n in nodes}
    children: dict[str, list[str]] = {n: [] for n in nodes}
    for a, b in paths:
        parents[b].append(a)
        children[a].append(b)
    items = {n for n in nodes if n not in latent and parents[n] and not children[n]
             and all(p in latent for p in parents[n])}
    core = [n for n in nodes if n not in items]
    depth: dict[str, int] = {}

    def d(n: str, seen: tuple = ()) -> int:
        if n in depth:
            return depth[n]
        ps = [p for p in parents[n] if p in core and p not in seen]
        depth[n] = 0 if not ps else 1 + max(d(p, seen + (n,)) for p in ps)
        return depth[n]

    for n in core:
        d(n)
    L = max(depth.values(), default=0)
    # columns of slots: real nodes, plus one slot per long path in every column it crosses
    cols: dict[int, list] = {k: [] for k in range(L + 1)}
    for n in core:
        cols[depth[n]].append(n)
    for k in cols:
        cols[k].sort(key=lambda n: (n not in latent, n))
    longs = sorted((a, b) for a, b in paths if a in depth and b in depth and depth[b] - depth[a] >= 2)
    nbr: dict = {}                               # slot -> slots in the previous column it is joined to

    def link(u, v) -> None:
        nbr.setdefault(v, []).append(u)

    for a, b in longs:
        prev = a
        for k in range(depth[a] + 1, depth[b]):
            dm = ("~", a, b, k)
            cols[k].append(dm)
            link(prev, dm)
            prev = dm
        link(prev, b)
    for a, b in paths:
        if a in depth and b in depth and depth[b] - depth[a] == 1:
            link(a, b)
    # order each column by the mean index of its neighbours in the previous column (stable: real nodes first)
    for k in range(1, L + 1):
        idx = {u: i for i, u in enumerate(cols[k - 1])}
        cur = cols[k]
        bary = {v: (sum(idx[u] for u in nbr.get(v, []) if u in idx) / max(1, sum(1 for u in nbr.get(v, []) if u in idx))
                    if any(u in idx for u in nbr.get(v, [])) else 1e9) for v in cur}
        cols[k] = sorted(cur, key=lambda v: (bary[v], isinstance(v, tuple), cur.index(v)))
    left_items = any(n in latent and depth[n] == 0 and any(c in items for c in children[n]) for n in core)
    right_items = any(n in latent and depth[n] == L and L > 0 and any(c in items for c in children[n]) for n in core)
    x0 = 0.32 if left_items else 0.1
    x1 = 0.68 if right_items else 0.9
    Y0, Y1 = 0.14, 0.8
    ypos: dict = {}
    for k in range(L + 1):
        if len(cols[k]) > 1:
            for v, y in zip(cols[k], _spread(len(cols[k]), Y0, Y1)):
                ypos[v] = y
    for k in range(L + 1):                       # one-slot columns: level with a long path, else between neighbours
        if len(cols[k]) != 1:
            continue
        v = cols[k][0]
        near = [u for u in nbr.get(v, []) if u in ypos] + [w for w, us in nbr.items() if v in us and w in ypos]
        dm = [u for u in near if isinstance(u, tuple)]
        ypos[v] = ypos[dm[0]] if dm else (sum(ypos[u] for u in near) / len(near) if near else (Y0 + Y1) / 2)
    pos: dict[str, tuple[float, float]] = {}
    for k in range(L + 1):
        x = (x0 + x1) / 2 if L == 0 else x0 + (x1 - x0) * k / L
        for v in cols[k]:
            if not isinstance(v, tuple):
                pos[v] = (x, ypos[v])
    for n in core:
        its = sorted(c for c in children[n] if c in items)
        if not its:
            continue
        cx, cy = pos[n]
        h = min(0.2, 0.86 / max(len(its), 1))
        ys = [cy + h * (i - (len(its) - 1) / 2) for i in range(len(its))]
        shift = max(0.06 - ys[0], 0.0) - max(ys[-1] - 0.94, 0.0)   # keep the stack together, inside the page
        ys = [yy + shift for yy in ys]
        if depth[n] == 0 and L > 0 or L == 0:
            for c, yy in zip(its, ys):
                pos[c] = (0.04, yy)
        elif depth[n] == L:
            for c, yy in zip(its, ys):
                pos[c] = (0.96, yy)
        else:
            xs = _spread(len(its), cx - 0.15, cx + 0.15)
            for c, xx in zip(its, xs):
                pos[c] = (xx, min(cy + 0.25, 0.95))
    for n in nodes:  # anything left (isolated)
        pos.setdefault(n, (0.5, 0.5))
    return {k: (round(v[0], 6), round(v[1], 6)) for k, v in pos.items()}


def force(nodes: list[str], edges: list[tuple[str, str, float]], iterations: int = 300) -> dict[str, tuple[float, float]]:
    """Fruchterman-Reingold on the unit square: deterministic (circular start in the given node order)."""
    n = len(nodes)
    if n == 0:
        return {}
    if n == 1:
        return {nodes[0]: (0.5, 0.5)}
    idx = {v: i for i, v in enumerate(nodes)}
    px = [0.5 + 0.4 * math.cos(2 * math.pi * i / n) for i in range(n)]
    py = [0.5 + 0.4 * math.sin(2 * math.pi * i / n) for i in range(n)]
    k = math.sqrt(1.0 / n)
    E = [(idx[a], idx[b]) for a, b, _ in edges if a in idx and b in idx and a != b]
    t = 0.1
    for _ in range(iterations):
        dx = [0.0] * n
        dy = [0.0] * n
        for i in range(n):
            for j in range(i + 1, n):
                ex, ey = px[i] - px[j], py[i] - py[j]
                dist = math.hypot(ex, ey) or 1e-9
                f = k * k / dist
                dx[i] += ex / dist * f
                dy[i] += ey / dist * f
                dx[j] -= ex / dist * f
                dy[j] -= ey / dist * f
        for i, j in E:
            ex, ey = px[i] - px[j], py[i] - py[j]
            dist = math.hypot(ex, ey) or 1e-9
            f = dist * dist / k
            dx[i] -= ex / dist * f
            dy[i] -= ey / dist * f
            dx[j] += ex / dist * f
            dy[j] += ey / dist * f
        for i in range(n):
            # gentle pull to the centre keeps disconnected parts on the page
            dx[i] += (0.5 - px[i]) * 0.05
            dy[i] += (0.5 - py[i]) * 0.05
            d = math.hypot(dx[i], dy[i]) or 1e-9
            px[i] += dx[i] / d * min(d, t)
            py[i] += dy[i] / d * min(d, t)
        t = max(t * 0.985, 0.002)
    mnx, mxx, mny, mxy = min(px), max(px), min(py), max(py)
    sx = (mxx - mnx) or 1.0
    sy = (mxy - mny) or 1.0
    return {v: (round(0.06 + 0.88 * (px[i] - mnx) / sx, 6), round(0.06 + 0.88 * (py[i] - mny) / sy, 6))
            for v, i in idx.items()}

"""Chart Kit B batch exports: chart-data CSV rows, the Stata paper figure (PDF / do-file section 3) and the
do-file ``assert`` lines of the new kinds. Twin of ``frontend/src/pubfig/chartB.ts`` (same look: grayscale fills,
translucent grey bands (outlines on request), heat cells in seven greys by |value| with the number printed, node boxes / ovals
with the estimate on each edge). Node-and-edge geometry (box sizes, where an edge meets a box) is defined here and in
the twin by the same formulas.
"""

from __future__ import annotations

import math

from .. import pubfig

FILLS = ["gs8", "black", "white", "gs13"]
PIE_FILLS = ["black", "gs8", "white", "gs13", "gs4", "gs11", "gs6", "gs14", "gs2", "gs10", "gs12", "gs5"]
HEAT_GS = [15, 13, 11, 9, 7, 5, 3]          # light -> dark, by |value| / max
BOX_H = 0.09                                # node box height (share of the figure height)


def _q(s) -> str:
    return str(s).replace('"', "'").replace("`", "'").replace("$", "S").replace("\n", " ")


def _t(x, lang: str) -> str:
    if x is None:
        return ""
    return (x.get(lang) or x.get("en") or "") if isinstance(x, dict) else str(x)


def _r(x) -> str:
    return "." if x is None else repr(float(x))


def efmt(v) -> str:
    """Estimate on an edge / in a cell: 0 decimals from 100, 2 from 1, else 3 (twin: pubfig/chartB.ts efmt)."""
    if v is None:
        return ""
    a = abs(v)
    d = 0 if a >= 100 else 2 if a >= 1 else 3
    s = f"{v:.{d}f}"
    return "0" if float(s) == 0 else s


def heat_level(v, m: float) -> int:
    if v is None or not m:
        return 0
    return min(6, int(abs(v) / m * 7))


def node_label(n: dict, lang: str) -> str:
    """Text in a node: the variable label, or the variable name when the label is long (twin: nodeLabel)."""
    t = _t(n["label"], lang)
    if n.get("role") == "item" and n.get("var"):   # measurement items: their names, as in Stata's sem diagrams
        return n["var"]
    return t if len(t) <= 16 or not n.get("var") else n["var"]


def node_geom_size(label: str, size: str) -> tuple[float, float]:
    """Width and height of a node box as shares of the figure, from the label and the paper font (twin: nodeWH)."""
    z = pubfig.SIZES[size]
    cw = 0.56 * z["tick"] / 72          # inches per character
    w = (len(label) * cw + 0.16) / z["w"]
    h = (z["tick"] * 2.3 / 72) / z["h"]
    return min(w, 0.3), h


def edge_ends(a: dict, b: dict, wa: float, wb: float, ha: float, hb: float, la: bool, lb: bool) -> tuple:
    """Segment from node a to node b, cut where it leaves box / oval a and enters box / oval b (normalised units)."""
    dx, dy = b["x"] - a["x"], b["y"] - a["y"]
    if dx == 0 and dy == 0:
        return a["x"], a["y"], b["x"], b["y"]

    def cut(w, h, oval):
        if oval:
            return 1.0 / math.sqrt((dx / (w / 2)) ** 2 + (dy / (h / 2)) ** 2)
        return min((w / 2) / abs(dx) if dx else math.inf, (h / 2) / abs(dy) if dy else math.inf)

    ta, tb = cut(wa, ha, la), cut(wb, hb, lb)
    return a["x"] + dx * ta, a["y"] + dy * ta, b["x"] - dx * tb, b["y"] - dy * tb


def node_geom(spec: dict, lang: str, size: str = "single") -> dict:
    """Per node: width, height (shares of the figure) and whether it is an oval."""
    net = spec.get("recipe") == "network"
    z = pubfig.SIZES[size]
    out = {}
    for n in spec["nodes"]:
        if net:
            r = 0.05                     # node circle radius, inches
            out[n["id"]] = (2 * r / z["w"], 2 * r / z["h"], True)
        else:
            w, h = node_geom_size(node_label(n, lang), size)
            out[n["id"]] = (w * (1.15 if n["shape"] == "latent" else 1), h * (1.2 if n["shape"] == "latent" else 1),
                            n["shape"] == "latent")
    return out


def node_pos(spec: dict, lang: str, size: str = "single") -> dict:
    """Node centres, moved inwards so that every box stays inside the figure (twin: nodePos)."""
    g = node_geom(spec, lang, size)
    out = {}
    for n in spec["nodes"]:
        w, h, _ = g[n["id"]]
        x = min(max(n["pos"]["x"], w / 2 + 0.005), 1 - w / 2 - 0.005)
        y = min(max(n["pos"]["y"], h / 2 + 0.005), 1 - h / 2 - 0.005)
        out[n["id"]] = {"x": x, "y": y}
    return out


def edge_label(e: dict, show_ci: bool) -> str:
    est = e.get("est") or {}
    if est.get("b") is None:
        return ""
    if est.get("se") is None:
        return f"{est['b']:g} (fixed)"
    s = efmt(est["b"])
    # measurement loadings (latent -> item): the estimate only, intervals in the table
    if show_ci and not e.get("measure") and est.get("ll") is not None:
        s += f" [{efmt(est['ll'])}, {efmt(est['ul'])}]"
    return s


def edge_layout(spec: dict, lang: str, size: str = "single", show_ci: bool = True) -> list[dict]:
    """Edges in drawing order with their cut endpoints, a control point (covariances and bent paths curve) and the
    label point, placed beside the edge clear of nodes, labels and other edges (:func:`_place_labels`; twin:
    edgeGeom + placeLabels in frontend/src/chartkit/chartB.ts, label sizes of paperLabelOpts)."""
    pos = node_pos(spec, lang, size)
    g = node_geom(spec, lang, size)
    out = []
    for e in spec["edges"]:
        a, b = pos[e["from"]], pos[e["to"]]
        wa, ha, la = g[e["from"]]
        wb, hb, lb = g[e["to"]]
        curve = e["kind"] == "covariance" or bool(e.get("bend"))
        if curve:   # cut the curve's ends towards the control point
            mx, my = (a["x"] + b["x"]) / 2, (a["y"] + b["y"]) / 2
            dx, dy = b["x"] - a["x"], b["y"] - a["y"]
            L = math.hypot(dx, dy) or 1.0
            nx, ny = -dy / L, dx / L
            if (e.get("bend") and ny < 0) or (not e.get("bend") and nx > 0):
                nx, ny = -nx, -ny
            k = 0.22 if e.get("bend") else 0.12
            cx, cy = mx + nx * k, my + ny * k
            x1, y1, _, _ = edge_ends(a, {"x": cx, "y": cy}, wa, 0, ha, 0, la, False)
            _, _, x2, y2 = edge_ends({"x": cx, "y": cy}, b, 0, wb, 0, hb, False, lb)
            lx, ly = (x1 + 2 * cx + x2) / 4, (y1 + 2 * cy + y2) / 4
        else:
            x1, y1, x2, y2 = edge_ends(a, b, wa, wb, ha, hb, la, lb)
            cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
            lx, ly = x1 + 0.45 * (x2 - x1), y1 + 0.45 * (y2 - y1)
        out.append({"e": e, "x1": x1, "y1": y1, "x2": x2, "y2": y2, "cx": cx, "cy": cy, "lx": lx, "ly": ly,
                    "curve": curve})
    if spec.get("recipe") != "network":
        z = pubfig.SIZES[size]
        W, H = z["w"] * 72, z["h"] * 72
        ph = H - (z["note"] * 2.2 if (spec.get("provenance") or {}).get("sample", {}).get("n") is not None else 4)

        def lsize(e):
            lab = edge_label(e, show_ci)
            return (len(lab) * z["note"] * 0.55 + 3, z["note"] * 1.4) if lab else None

        _place_labels(out, pos, g, lsize, W, ph, W, ph, 1.5)
    return out


def edge_points(el: dict) -> list[tuple[float, float]]:
    """The drawn line of an edge (a curve: 12 segments of its quadratic Bezier; twin: edgePoints)."""
    if not el["curve"]:
        return [(el["x1"], el["y1"]), (el["x2"], el["y2"])]
    pts = []
    for i in range(13):
        t = i / 12
        u = 1 - t
        pts.append((u * u * el["x1"] + 2 * u * t * el["cx"] + t * t * el["x2"],
                    u * u * el["y1"] + 2 * u * t * el["cy"] + t * t * el["y2"]))
    return pts


def box_overlap(a, b) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def seg_hits_box(ax, ay, bx, by, B) -> bool:
    """Does the segment cross box B (Liang-Barsky; twin: segHitsBox)?"""
    t0, t1 = 0.0, 1.0
    dx, dy = bx - ax, by - ay
    for p, q in ((-dx, ax - B[0]), (dx, B[2] - ax), (-dy, ay - B[1]), (dy, B[3] - ay)):
        if p == 0:
            if q < 0:
                return False
            continue
        r = q / p
        if p < 0:
            if r > t1:
                return False
            t0 = max(t0, r)
        else:
            if r < t0:
                return False
            t1 = min(t1, r)
    return t0 <= t1


LABEL_TS = (0.5, 0.38, 0.62, 0.28, 0.72, 0.2, 0.8)


def dist_to_poly(x: float, y: float, pts: list) -> float:
    """Distance from a point to a polyline (twin: distToPoly)."""
    if len(pts) == 1:
        return math.hypot(x - pts[0][0], y - pts[0][1])
    d = math.inf
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / L2)) if L2 else 0.0
        d = min(d, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return d


def _sign(v: float) -> float:
    return 1.0 if v > 0 else -1.0 if v < 0 else 0.0


def _place_labels(geoms: list[dict], P: dict, G: dict, size, sx: float, sy: float, W: float, H: float, gap: float) -> None:
    """Twin of placeLabels: points along the edge (middle first), outer side then inner side, offset clear of the
    line; the first spot touching no node, placed label or edge and inside the page wins, else the least bad."""
    ids = list(P)
    nodes = []
    for i in ids:
        w, h, _ = G[i]
        p = P[i]
        nodes.append(((p["x"] - w / 2) * sx - gap / 2, (p["y"] - h / 2) * sy - gap / 2,
                      (p["x"] + w / 2) * sx + gap / 2, (p["y"] + h / 2) * sy + gap / 2))
    mx = my = 0.0
    for i in ids:
        mx += P[i]["x"] * sx
        my += P[i]["y"] * sy
    mx /= len(ids) or 1
    my /= len(ids) or 1
    segs = [[(x * sx, y * sy) for x, y in edge_points(el)] for el in geoms]
    placed: list = []

    def cost(B, tw, th):
        c = 0.0
        for n in nodes:
            c += box_overlap(B, n)
        for q in placed:
            c += box_overlap(B, q)
        for sg in segs:
            for i in range(len(sg) - 1):
                if seg_hits_box(sg[i][0], sg[i][1], sg[i + 1][0], sg[i + 1][1], B):
                    c += 0.25 * tw * th
        c += tw * th - box_overlap(B, (0, 0, W, H))
        return c

    def ambiguity(B, th, gi):
        """edges (almost) as near as the label's own one; breaks ties between equally clear spots."""
        cx, cy = (B[0] + B[2]) / 2, (B[1] + B[3]) / 2
        own = dist_to_poly(cx, cy, segs[gi])
        return sum(1 for j, sg in enumerate(segs) if j != gi and dist_to_poly(cx, cy, sg) < own + th)

    for gi, el in enumerate(geoms):
        sz = size(el["e"])
        if not sz:
            continue
        tw, th = sz
        pts = segs[gi]
        lens = []
        total = 0.0
        for i in range(len(pts) - 1):
            dd = math.sqrt((pts[i + 1][0] - pts[i][0]) ** 2 + (pts[i + 1][1] - pts[i][1]) ** 2)
            total += dd
            lens.append(dd)
        best, best_cost, best_amb = None, math.inf, math.inf
        done = False
        for extra, t in ((x, t) for x in (0, 1, 2) for t in LABEL_TS):
            want, i = t * total, 0
            while i < len(lens) - 1 and want > lens[i]:
                want -= lens[i]
                i += 1
            f = want / lens[i] if lens[i] else 0.0
            tx, ty = pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]
            px, py = pts[i][0] + f * tx, pts[i][1] + f * ty
            tl = math.sqrt(tx * tx + ty * ty) or 1.0
            nx, ny = -ty / tl, tx / tl
            if el["curve"]:
                last = pts[-1]
                side = nx * (el["cx"] * sx - (pts[0][0] + last[0]) / 2) + ny * (el["cy"] * sy - (pts[0][1] + last[1]) / 2)
            else:
                side = nx * (px - mx) + ny * (py - my)
            s0 = (1.0 if ny <= 0 else -1.0) if abs(side) < 1e-9 else _sign(side)
            for sg in (s0, -s0):
                off = abs(nx) * tw / 2 + abs(ny) * th / 2 + gap + extra * th
                cx, cy = px + sg * nx * off, py + sg * ny * off
                B = (cx - tw / 2, cy - th / 2, cx + tw / 2, cy + th / 2)
                c, amb = cost(B, tw, th), ambiguity(B, th, gi)
                la = (1 if sg * nx > 0 else -1) if abs(nx) >= 0.7 else 0   # beside a steep line: align towards it
                if c < best_cost - 1e-9 or (c <= best_cost + 1e-9 and amb < best_amb):
                    best_cost, best_amb, best = c, amb, (cx, cy, la)
                if c <= 1e-9 and amb == 0:
                    done = True
                    break
            if done:
                break
        cx, cy, la = best
        placed.append((cx - tw / 2, cy - th / 2, cx + tw / 2, cy + th / 2))
        el["lx"], el["ly"] = cx / sx, cy / sy
        el["la"], el["lhw"] = la, tw / 2 / sx


def oval_pts(cx: float, cy: float, w: float, h: float, k: int = 24) -> list[tuple[float, float]]:
    return [(cx + w / 2 * math.cos(2 * math.pi * i / k), cy + h / 2 * math.sin(2 * math.pi * i / k)) for i in range(k + 1)]


def bezier(x1, y1, cx, cy, x2, y2, k: int = 16) -> list[tuple[float, float]]:
    return [((1 - t) ** 2 * x1 + 2 * (1 - t) * t * cx + t * t * x2, (1 - t) ** 2 * y1 + 2 * (1 - t) * t * cy + t * t * y2)
            for t in (i / k for i in range(k + 1))]


def step_pts(pts: list) -> list:
    """Stairstep points (x_i, v_i), (x_{i+1}, v_i), ... for a band [x, lo, hi]; a missing value breaks it."""
    out = []
    for i, p in enumerate(pts):
        out.append(p)
        if i + 1 < len(pts):
            out.append([pts[i + 1][0], p[1], p[2]])
    return out


# ---------------------------------------------------------------------------------- CSV ----
def chart_rows_b(spec: dict, panel: str | None = None) -> list[dict] | None:
    k = spec["kind"]
    base0 = {"panel": panel} if panel else {}
    rows: list[dict] = []
    if k == "chart.box":
        for g in spec["groups"]:
            b = {**base0, "layer": "box", "type": "box", "label": g["label"]["en"], "category": g["key"]}
            rows.append({**b, "n": g["n"], "y": g["median"], "q1": g["q1"], "median": g["median"], "q3": g["q3"],
                         "lo": g["lav"], "hi": g["uav"], "mean": g["mean"]})
            rows += [{**b, "type": "outside", "y": v} for v in g["outside"]]
        return rows
    if k == "chart.heatmap":
        for i, r in enumerate(spec["rows"]):
            for j, c in enumerate(spec["cols"]):
                rows.append({**base0, "layer": "cell", "type": "cell", "label": spec["value_title"]["en"],
                             "category": r["key"], "category_label": r["label"]["en"], "x": c["key"],
                             "x_label": c["label"]["en"], "y": spec["cells"][i][j],
                             "n": spec["ns"][i][j] if spec.get("ns") else None})
        return rows
    if k == "chart.pie":
        for s in spec["slices"]:
            rows.append({**base0, "layer": "slice", "type": "slice", "label": s["label"]["en"], "category": s["key"],
                         "y": s["v"], "n": s["n"], "pct": s["pct"]})
        return rows
    if k == "chart.node_edge":
        for n in spec["nodes"]:
            st = n.get("stats") or {}
            rows.append({**base0, "layer": "node", "type": n["shape"], "label": n["label"]["en"], "category": n["id"],
                         "x": n["pos"]["x"], "y": n["pos"]["y"], "n": st.get("degree"), "in": st.get("in"),
                         "out": st.get("out"), "weight": st.get("strength")})
        for e in spec["edges"]:
            est = e.get("est") or {}
            rows.append({**base0, "layer": "edge", "type": e["kind"], "label": e["id"], "from": e["from"], "to": e["to"],
                         "y": est.get("b"), "se": est.get("se"), "p": est.get("p"), "lo": est.get("ll"),
                         "hi": est.get("ul"), "weight": e.get("weight"), "n": e.get("k")})
        for f in spec.get("effects") or []:
            est = f["est"] or {}
            rows.append({**base0, "layer": "effect", "type": f["source"], "label": f["label"]["en"], "category": f["key"],
                         "y": est.get("b"), "se": est.get("se"), "p": est.get("p"), "lo": est.get("ll"),
                         "hi": est.get("ul")})
        return rows
    if k == "chart.facet":
        from .chart_export import chart_rows

        for p in spec["panels"]:
            rows += [{**r, "panel": p["key"]} for r in chart_rows(p["spec"])]
        return rows
    return None


# ------------------------------------------------------------------------- figure code ----
def _input(frame: str, rows: list[tuple], labels: bool = False) -> list[str]:
    head = "        input int layer double(x y lo hi)" + (" str80 lab" if labels else "")
    L = [f"frame create {frame}", f"frame {frame} {{", "    quietly {", head]
    for r in rows:
        nums = " ".join(_r(v) for v in r[1:5])
        L.append(f"        {r[0]} {nums}" + (f' "{_q(r[5])}"' if labels else ""))
    L += ["        end", "    }"]
    return L


def _finish(L: list[str], plots: list[str], opts: list[str], *, gname: str, z: dict, note: str, legend: list | None,
            export: str | None, frame: str, cmd: str = "twoway", extra: list[str] | None = None) -> str:
    if legend and len(legend) > 1:
        order = " ".join(f'{i} "{_q(lab)}"' for i, lab in legend)
        opts.append(f"legend(order({order}) ring(0) position(11) cols(1) size({z['tick']}pt) region(lstyle(none) "
                    "fcolor(none)) symxsize(12pt))")
    elif cmd == "twoway":
        opts.append("legend(off)")
    opts += [f'note("{_q(note)}", size({z["note"]}pt) span)' if note else 'note("")',
             "graphregion(color(white) margin(small)) plotregion(color(white) lstyle(none))",
             f"xsize({z['w']}) ysize({z['h']}) scheme(s1mono) name({gname}, replace)"]
    L += [f"    {cmd} ///"] + [f"        {p} ///" for p in plots] + ["        , ///"] + [f"        {o} ///" for o in opts]
    L[-1] = L[-1].removesuffix(" ///")
    if export:
        L.append(f'    graph export "{export}", as(pdf) name({gname}) replace')
    L += ["}"] + (extra or []) + [f"frame drop {frame}"]
    return "\n".join(L) + "\n"


def figure_code_b(spec: dict, *, size: str, lang: str, frame: str, gname: str, export: str | None,
                  view: dict | None) -> str | None:
    from .chart_export import _figure_note

    v = view or {}
    show_ci = v.get("show_ci", True)
    z = pubfig.SIZES[size]
    lw, ms = f"{z['lw']}pt", f"{z['msize'] * 0.8:.2f}pt"
    k = spec["kind"]
    head = ["* ---- 论文图（黑白；数字就是面板上的数）/ paper figure from the chart's numbers ----",
            f"capture frame drop {frame}"]
    note = _figure_note(spec, lang)
    if k == "chart.box":
        gs = spec["groups"]
        horiz = v.get("orientation") == "h"
        rows = []
        for i, g in enumerate(gs, 1):
            rows += [(0, i, g["median"], g["q1"], g["q3"]), (1, i, None, g["lav"], g["q1"]), (2, i, None, g["q3"], g["uav"])]
            rows += [(3, i, o, None, None) for o in g["outside"]]
        hz = " horizontal" if horiz else ""
        plots = [f"(rbar lo y x if layer == 0, barwidth(0.5) fcolor(white) lcolor(black) lwidth({lw}){hz})",
                 f"(rbar y hi x if layer == 0, barwidth(0.5) fcolor(white) lcolor(black) lwidth({lw}){hz})",
                 f"(rspike lo hi x if inlist(layer, 1, 2), lcolor(black) lwidth({lw}){hz})",
                 f"(rcap lo lo x if layer == 1, lcolor(black) lwidth({lw}) msize({ms}){hz})",
                 f"(rcap hi hi x if layer == 2, lcolor(black) lwidth({lw}) msize({ms}){hz})",
                 f"(scatter {'x y' if horiz else 'y x'} if layer == 3, msymbol(Oh) mcolor(black) msize({z['msize'] * 0.5:.2f}pt))"]
        labs = " ".join(f'{i} "{_q(_t(g["label"], lang))}"' for i, g in enumerate(gs, 1))
        vt = _q(_t(spec["value_title"], lang))
        n = len(gs)
        if horiz:
            opts = [f"ylabel({labs}, angle(horizontal) labsize({z['tick']}pt) noticks nogrid) yscale(reverse range(0.5 {n + 0.5}))",
                    f"xlabel(#5, labsize({z['tick']}pt) nogrid)", f'xtitle("{vt}", size({z["title"]}pt))', 'ytitle("")']
        else:
            opts = [f"xlabel({labs}, labsize({z['tick']}pt) noticks nogrid) xscale(range(0.5 {n + 0.5}))",
                    f"ylabel(#5, labsize({z['tick']}pt) angle(horizontal) nogrid)", f'ytitle("{vt}", size({z["title"]}pt))',
                    f'xtitle("{_q(_t(spec.get("group_title"), lang))}", size({z["title"]}pt))']
        return _finish(head + _input(frame, rows), plots, opts, gname=gname, z=z, note=note, legend=None, export=export,
                       frame=frame)
    if k == "chart.heatmap":
        R, C = spec["rows"], spec["cols"]
        cells = spec["cells"]
        m = max((abs(x) for r in cells for x in r if x is not None), default=1.0) if spec["scale"]["type"] == "sequential" \
            else max(abs(spec["scale"]["domain"][0]), abs(spec["scale"]["domain"][1]))
        rows = []
        for i in range(len(R)):
            for j in range(len(C)):
                val = cells[i][j]
                if val is None:
                    continue
                rows.append((heat_level(val, m), j + 1, val, i + 0.5, i + 1.5, heat_text(val, spec["fmt"])))
        plots = [f"(rbar lo hi x if layer == {lv}, barwidth(1) fcolor(gs{HEAT_GS[lv]}) lcolor(white) lwidth(thin))"
                 for lv in range(7)]
        plots += [f"(scatter ym x if layer < 4, msymbol(none) mlabel(lab) mlabpos(0) mlabcolor(black) mlabsize({z['tick'] * 0.85:.1f}pt))",
                  f"(scatter ym x if layer >= 4, msymbol(none) mlabel(lab) mlabpos(0) mlabcolor(white) mlabsize({z['tick'] * 0.85:.1f}pt))"]
        xl = " ".join(f'{j + 1} "{_q(_t(c["label"], lang))}"' for j, c in enumerate(C))
        yl = " ".join(f'{i + 1} "{_q(_t(r["label"], lang))}"' for i, r in enumerate(R))
        opts = [f"xlabel({xl}, labsize({z['tick']}pt) noticks nogrid angle({45 if len(C) > 6 else 0})) "
                f"xscale(range(0.5 {len(C) + 0.5}) lstyle(none))",
                f"ylabel({yl}, angle(horizontal) labsize({z['tick']}pt) noticks nogrid) yscale(reverse range(0.5 {len(R) + 0.5}) lstyle(none))",
                f'xtitle("{_q(_t(spec.get("col_title"), lang))}", size({z["title"]}pt))',
                f'ytitle("{_q(_t(spec.get("row_title"), lang))}", size({z["title"]}pt))']
        L = head + _input(frame, rows, labels=True)
        L.insert(len(L) - 1, "        generate double ym = (lo + hi)/2")
        return _finish(L, plots, opts, gname=gname, z=z, note=note, legend=None, export=export, frame=frame)
    if k == "chart.pie":
        sl = spec["slices"]
        rows = [(i + 1, None, s["v"], None, None, _t(s["label"], lang)) for i, s in enumerate(sl)]
        L = head + _input(frame, rows, labels=True)
        lab = " ".join(f'{i + 1} "{_q(_t(s["label"], lang))}"' for i, s in enumerate(sl))
        L.insert(len(L) - 1, f"        label define __ckpie {lab}, replace")
        L.insert(len(L) - 1, "        label values layer __ckpie")
        plots = ["y"]
        opts = ["over(layer) sort(layer)", f"plabel(_all percent, format(%4.1f) size({z['tick']}pt) gap(22))",
                "line(lcolor(black) lwidth(thin))"]
        opts += [f"pie({i + 1}, color({PIE_FILLS[i % len(PIE_FILLS)]}))" for i in range(len(sl))]
        opts.append(f"legend(cols({min(3, len(sl))}) size({z['tick']}pt) region(lstyle(none)) position(6))")
        code = _finish(L, [" ".join(plots)], opts, gname=gname, z=z, note=note, legend=None, export=export, frame=frame,
                       cmd="graph pie")
        return code.replace("    graph pie ///\n        y ///\n        , ///", "    graph pie y, ///")
    if k == "chart.node_edge":
        return _node_edge_code(spec, z=z, lw=lw, lang=lang, frame=frame, gname=gname, export=export, show_ci=show_ci,
                               head=head, note=note, size=size)
    if k == "chart.facet":
        from .chart_export import figure_code

        names, parts = [], []
        for i, p in enumerate(spec["panels"], 1):
            nm = f"{gname}_{i}"[:32]
            names.append(nm)
            sub = dict(p["spec"])
            sub = {**sub, "title": None}
            code = figure_code(sub, size="single", lang=lang, frame=f"{frame}_{i}"[:32], gname=nm, export=None,
                               view=view)
            sub_t = (f' subtitle("{_q(_t(p["note"], lang))}", size({z["note"]}pt) color(gs6))' if p.get("note") else "")
            code = code.replace(f"name({nm}, replace)", f'name({nm}, replace) nodraw title("{_q(_t(p["label"], lang))}", '
                                f'size({z["title"]}pt)){sub_t}')
            parts.append(code)
        cols = spec.get("cols") or 3
        comb = [f"graph combine {' '.join(names)}, cols({cols}) {'ycommon xcommon ' if spec['layout'] != 'matrix' else ''}"
                f"graphregion(color(white)) xsize({7 if size == 'double' or len(names) > 2 else z['w']}) "
                f"ysize({max(z['h'], 2.2 * math.ceil(len(names) / cols))}) name({gname}, replace)"]
        if export:
            comb.append(f'graph export "{export}", as(pdf) name({gname}) replace')
        comb.append(f"graph drop {' '.join(names)}")
        return "".join(parts) + "\n".join(comb) + "\n"
    return None


def heat_text(v, fmt: str) -> str:
    if v is None:
        return ""
    if fmt == "int":
        return f"{v:,.0f}"
    if fmt == "pct":
        return f"{v:.1f}"
    if fmt == "r2":
        s = f"{v:.2f}"
        return "0.00" if s == "-0.00" else s
    return efmt(v)


def _node_edge_code(spec, *, z, lw, lang, frame, gname, export, show_ci, head, note, size="single") -> str:
    g = node_geom(spec, lang, size)
    pos = node_pos(spec, lang, size)
    net = spec["recipe"] == "network"
    rows: list[tuple] = []
    texts: list[str] = []
    for n in spec["nodes"]:
        x, y = pos[n["id"]]["x"], 1 - pos[n["id"]]["y"]
        w, h, oval = g[n["id"]]
        if net:
            rows.append((10, x, y, None, None, ""))
            texts.append(f'text({_r(y)} {_r(x)} "{_q(_t(n["label"], lang))}", size({z["note"] * 0.8:.1f}pt) '
                         'place(c) color(black))')
            continue
        if oval:
            pts = oval_pts(x, y, w, h)
        else:
            pts = [(x - w / 2, y - h / 2), (x + w / 2, y - h / 2), (x + w / 2, y + h / 2), (x - w / 2, y + h / 2),
                   (x - w / 2, y - h / 2)]
        rows += [(1, a[0], a[1], b[0], b[1], "") for a, b in zip(pts, pts[1:])]
        texts.append(f'text({_r(y)} {_r(x)} "{_q(node_label(n, lang))}", size({z["tick"]}pt) place(c) color(black))')
    for el in edge_layout(spec, lang, size, show_ci):
        e = el["e"]
        y1, y2, cy = 1 - el["y1"], 1 - el["y2"], 1 - el["cy"]
        arrow = not net or spec.get("directed")
        if el["curve"]:
            pts = bezier(el["x1"], y1, el["cx"], cy, el["x2"], y2)
            if e["kind"] == "covariance":   # two-headed
                rows.append((4, pts[1][0], pts[1][1], pts[0][0], pts[0][1], ""))
            else:
                rows.append((3, pts[0][0], pts[0][1], pts[1][0], pts[1][1], ""))
            rows += [(3, a[0], a[1], b[0], b[1], "") for a, b in zip(pts[1:-2], pts[2:-1])]
            rows.append((4, pts[-2][0], pts[-2][1], pts[-1][0], pts[-1][1], ""))
        else:
            rows.append((4 if arrow else 3, el["x1"], y1, el["x2"], y2, ""))
        lab = "" if net else edge_label(e, show_ci)
        if lab:
            la = el.get("la", 0)
            tx = el["lx"] - la * max(el.get("lhw", 0) - 0.004, 0) if la else el["lx"]
            place = "e" if la == 1 else "w" if la == -1 else "c"
            texts.append(f'text({_r(1 - el["ly"])} {_r(tx)} "{_q(lab)}", size({z["note"]}pt) place({place}) '
                         "box fcolor(white) lcolor(white) margin(tiny) color(black))")
    w = f"{z['lw'] * (0.6 if net else 1):.2f}pt"
    ink = "gs9" if net else "black"
    plots = [f"(pcspike y x hi lo if layer == 1, lcolor(black) lwidth({lw}))",
             f"(pcspike y x hi lo if layer == 3, lcolor({ink}) lwidth({w}))",
             f"(pcarrow y x hi lo if layer == 4, lcolor({ink}) mcolor({ink}) lwidth({w}) "
             f"msize({z['msize'] * (0.5 if net else 0.8):.2f}pt) barbsize({z['msize'] * (0.3 if net else 0.5):.2f}pt))",
             f"(scatter y x if layer == 10, msymbol(O) mcolor(white) mlcolor(black) mlwidth({lw}) msize({z['msize'] * 1.6:.2f}pt))"]
    opts = ["xscale(range(0 1) off) yscale(range(0 1) off)", "xlabel(none) ylabel(none, nogrid)", 'xtitle("") ytitle("")']         + texts
    code = _finish(head + _input(frame, rows, labels=True), plots, opts, gname=gname, z=z, note=note, legend=None,
                   export=export, frame=frame)
    return code.replace("plotregion(color(white) lstyle(none))", "plotregion(color(white) lstyle(none) margin(zero))")


def xy_layer_code(L: dict, li: int, st: dict, lw: str, z: dict, lab: str, view: dict, band_i: int) -> tuple[list, list, str | None]:
    """Rows and twoway layers of the B-batch xy layers (bands with gaps / steps / outlines, areas, spikes, steps).
    Returns (rows, [(plot, legend label)], None) or None when the A-batch code handles the layer."""
    rows: list[tuple] = []
    plots: list[tuple[str, str | None]] = []
    if L["type"] == "band" and (L.get("role") in ("data", "ci", "area")):
        pts = step_pts(L["pts"]) if (L.get("step") or (view.get("step") and L.get("role") == "data")) else L["pts"]
        rows += [(li, p[0], None, p[1], p[2]) for p in pts]
        if L.get("role") == "area":
            fill = FILLS[min(L.get("style", 0), 3)]
            plots.append((f"(rarea lo hi x if layer == {li}, fcolor({fill}) lcolor(black) lwidth({lw}) cmissing(n))", lab))
        elif not view.get("outline"):
            # every group's band is a translucent grey (darker for the first), as in the panel's paper figure
            grey = ("gs10", "gs12", "gs11", "gs14")[min(band_i, 3)]
            plots.append((f"(rarea lo hi x if layer == {li}, color({grey}%30) lwidth(none) cmissing(n))", lab))
        else:
            pat = "dash" if band_i else "solid"
            col = st["color"]
            plots.append((f"(rline lo hi x if layer == {li}, lcolor({col}) lpattern({pat}) lwidth({z['lw'] * 0.8:.2f}pt) "
                          "cmissing(n))", lab))
        return rows, plots, None
    if L["type"] == "spike":
        rows += [(li, p[0], p[1], None, None) for p in L["pts"]]
        plots.append((f"(spike y x if layer == {li}, base({_r(L.get('base', 0))}) lcolor(black) lwidth({lw}))", lab))
        return rows, plots, None
    if L["type"] == "line" and L.get("step"):
        rows += [(li, p[0], p[1], None, None) for p in L["pts"]]
        plots.append((f"(line y x if layer == {li}, connect(stairstep) cmissing(n) lcolor({st['color']}) lwidth({lw}) "
                      f"lpattern({st['pattern']}))", lab))
        return rows, plots, None
    return None  # type: ignore[return-value]


# ----------------------------------------------------------------------------- do-file ----
def group_asserts_b(raw: dict, gi: int, _a, _pick) -> list[str] | None:
    rec = raw["recipe"]
    L: list[str] = []
    if rec == "box":
        for j, g in enumerate(raw["groups"], 1):
            for v, k in (("__n", "n"), ("__q1", "q1"), ("__md", "median"), ("__q3", "q3"), ("__mean", "mean"),
                         ("__lav", "lav"), ("__uav", "uav")):
                L.append(_a(f"{v}[{j}]", g[k]))
            L += [f"quietly count if __o{j}", f"assert r(N) == {len(g['outside'])}"]
            if g["outside"]:
                L += [f"quietly summarize {g['var']} if __o{j}", _a("r(sum)", math.fsum(g["outside"]))]
        return L
    if rec == "band":
        a = raw["args"]
        for s in raw["series"]:
            for i in _pick(len(s["pts"])):
                ob, p = s["obs"][i], s["pts"][i]
                L += [_a(f"{a['x']}[{ob}]", p[0]), _a(f"{a['lo']}[{ob}]", p[1]), _a(f"{a['hi']}[{ob}]", p[2])]
                if s.get("line"):
                    L.append(_a(f"{a['y'][0]}[{ob}]", s["line"][i][1]))
        return L
    if rec == "area":
        x = raw["args"]["x"]
        for s in raw["series"]:
            for i in _pick(len(s["pts"])):
                ob, p = s["obs"][i], s["pts"][i]
                L += [_a(f"{x}[{ob}]", p[0]), _a(f"__lo[{ob}]", p[1]), _a(f"__hi[{ob}]", p[2])]
        return L
    if rec in ("spike", "step") and raw.get("source") == "data":
        a = raw["args"]
        for s in raw["series"]:
            for i in _pick(len(s["pts"])):
                ob, p = s["obs"][i], s["pts"][i]
                L += [_a(f"{a['x']}[{ob}]", p[0]), _a(f"{a['y'][0]}[{ob}]", p[1])]
        return L
    if rec == "step":
        for s in raw["series"]:
            for i in _pick(len(s["pts"])):
                ob, p, b = s["obs"][i], s["pts"][i], s["band"][i]
                L += [_a(f"__t[{ob}]", p[0]), _a(f"__s[{ob}]", p[1]), _a(f"__lb[{ob}]", b[1]), _a(f"__ub[{ob}]", b[2])]
        return L
    if rec == "heatmap":
        if raw["source"] == "correlation":
            n = len(raw["rows"])
            for i in range(n):
                for j in range(i + 1):
                    L.append(_a(f"el(r(C), {i + 1}, {j + 1})", raw["cells"][i][j]))
            L.append(f"assert r(N) == {int(raw['n'])}")
            return L
        for i, row in enumerate(raw["obs"]):
            for j, ob in enumerate(row):
                if ob is None:
                    continue
                L += [_a(f"__v[{ob}]", raw["cells"][i][j]), _a(f"__n[{ob}]", raw["ns"][i][j])]
        return L
    if rec == "pie":
        for i, s in enumerate(raw["slices"], 1):
            L += [_a(f"__v[{i}]", s["v"]), _a(f"__n[{i}]", s["n"]), _a(f"__pct[{i}]", s["pct"])]
        return L
    if rec == "mediation":
        if gi == 0:
            for k, e in raw["paths"].items():
                if k.startswith("/") or e["se"] is None:
                    continue
                c = f'colnumb(r(table), "{k}")'
                L += [_a(f"el(r(table), 1, {c})", e["b"]), _a(f"el(r(table), 2, {c})", e["se"]),
                      _a(f"el(r(table), 5, {c})", e["ll"]), _a(f"el(r(table), 6, {c})", e["ul"])]
            return L
        for e in raw["effects"]:
            i = e["obs"]
            L += [_a(f"__b[{i}]", e["b"]), _a(f"__se[{i}]", e["se"]), _a(f"__lo[{i}]", e["ll"]), _a(f"__hi[{i}]", e["ul"])]
        for s in raw.get("specific") or []:
            i = s["obs"]
            L += [_a(f"__sb[{i}]", s["b"]), _a(f"__sse[{i}]", s["se"]), _a(f"__slo[{i}]", s["ll"]),
                  _a(f"__shi[{i}]", s["ul"])]
        return L
    if rec == "network":
        a = raw["args"]
        is_str = raw["var_info"][a["from"]]["is_string"]

        def key(expr, v):
            return f'assert {expr} == "{_q(v)}"' if is_str else _a(expr, float(v))
        if gi == 0:
            for e in raw["edges"]:
                i = e["obs"]
                L += [key(f"{a['from']}[{i}]", e["from"]), key(f"{a['to']}[{i}]", e["to"]), _a(f"__w[{i}]", e["w"]),
                      _a(f"__k[{i}]", e["k"])]
            L.append(f"assert _N == {len(raw['edges'])}")
            return L
        for n in raw["nodes"]:
            i = n["obs"]
            L += [key(f"__node[{i}]", n["id"]), _a(f"__deg[{i}]", n["degree"]), _a(f"__out[{i}]", n["out"]),
                  _a(f"__in[{i}]", n["in"]), _a(f"__sw[{i}]", n["strength"])]
        L.append(f"assert _N == {len(raw['nodes'])}")
        return L
    return None


def path_asserts(raw: dict, _a) -> list[str]:
    L = []
    for k, e in raw["coefs"].items():
        if e["se"] is None or e["b"] is None:
            continue
        c = f'colnumb(r(table), "{k}")'
        L += [_a(f"el(r(table), 1, {c})", e["b"]), _a(f"el(r(table), 2, {c})", e["se"]),
              _a(f"el(r(table), 5, {c})", e["ll"]), _a(f"el(r(table), 6, {c})", e["ul"])]
    return L

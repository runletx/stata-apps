"""Publication-figure style for Stata ``twoway`` code: the parts every stata-apps paper figure shares.

Generic (any coefficient-style figure: event study today; regression coefficients, DID comparisons, placebo
or heterogeneity plots later): column sizes and point sizes, the grayscale series styles, the "estimate with
capped CI" layers, axis / legend / note / region options and the export command. Nothing here knows about
event time, base periods or endpoints -- that lives in the figure module of each app (``figure.py`` for the
Event Study Lab). The frontend twin is ``frontend/src/pubfig/``; both follow DESIGN_SYSTEM.md.

Needs Stata 16+ (frames, used by the callers); absolute text sizes (``8pt``) need Stata 18.
"""

from __future__ import annotations

SIZES: dict[str, dict[str, float]] = {
    # width, height (in); axis-title, tick-label, note font sizes (pt); marker size, line width (pt)
    "single": {"w": 3.5, "h": 2.5, "title": 8, "tick": 7, "note": 6, "msize": 3.2, "lw": 0.6},
    "double": {"w": 7.0, "h": 3.6, "title": 9, "tick": 8, "note": 7, "msize": 3.8, "lw": 0.7},
}
# per series (overlay order): line colour (grayscale), line pattern, filled / hollow marker
STYLES = [
    {"color": "black", "pattern": "solid", "sym": "O", "hollow": "Oh"},
    {"color": "gs7", "pattern": "dash", "sym": "T", "hollow": "Th"},
    {"color": "black", "pattern": "shortdash", "sym": "D", "hollow": "Dh"},
    {"color": "gs7", "pattern": "dash_dot", "sym": "S", "hollow": "Sh"},
]  # up to four overlaid models; the frontend twin is pubfig/theme.ts FIG_STYLES
LAYERS_PER_SERIES = 3  # rcap, connected, hollow scatter: the legend keys on the 2nd layer of each series


def num(x: float | None) -> str:
    """A Stata numeric literal (missing for None)."""
    return "." if x is None else repr(float(x))


def offset(j: int, n: int) -> float:
    """Horizontal dodge of series j of n overlaid series (so the CIs do not overlap)."""
    if n <= 1:
        return 0.0
    step = 0.2 if n == 2 else 0.45 / (n - 1)  # two series: -0.1 / +0.1 (unchanged); up to four: within +-0.225
    return round((j - (n - 1) / 2) * step, 6)


def estimate_layers(j: int, cond: str, size: str, *, hollow_if: str = "base", skip_ci_if: str = "!base & !om") -> list[str]:
    """``twoway`` layers of series j: capped CI (``rcap hi lo x``), the connected estimates (broken at missing
    ``b``: never bridged) and hollow markers where ``hollow_if`` holds (e.g. a normalised reference point)."""
    z = SIZES[size]
    st = STYLES[j]
    lw, ms = f"{z['lw']}pt", f"{z['msize']}pt"
    return [f"        (rcap hi lo x if {cond} & {skip_ci_if}, lcolor({st['color']}) lwidth({lw}) msize({ms})) ///",
            f"        (connected b x if {cond}, cmissing(n) lcolor({st['color']}) lwidth({lw}) "
            f"lpattern({st['pattern']}) msymbol({st['sym']}) mcolor({st['color']}) msize({ms})) ///",
            f"        (scatter b x if {cond} & {hollow_if}, msymbol({st['sym']}) mfcolor(white) mlcolor({st['color']}) "
            f"mlwidth({lw}) msize({ms})) ///"]


def interval_layers_h(j: int, cond: str, size: str) -> list[str]:
    """Horizontal version for coefficient plots (variable names on the y axis): capped interval
    ``rcap hi lo y, horizontal`` and unconnected markers ``scatter y b`` of series j."""
    z = SIZES[size]
    st = STYLES[j]
    lw, ms = f"{z['lw']}pt", f"{z['msize']}pt"
    return [f"        (rcap hi lo y if {cond}, horizontal lcolor({st['color']}) lwidth({lw}) msize({ms})) ///",
            f"        (scatter y b if {cond}, msymbol({st['sym']}) mcolor({st['color']}) msize({ms})) ///"]


def category_ylabel(size: str, labels: list[str]) -> str:
    """Category axis: the value 1..k of y carries the k labels (top to bottom with ``yscale(reverse)``)."""
    z = SIZES[size]
    pairs = " ".join(f'{i + 1} "{lab.replace(chr(34), chr(39))}"' for i, lab in enumerate(labels))
    return f"ylabel({pairs}, angle(horizontal) labsize({z['tick']}pt) noticks nogrid) yscale(reverse)"


def axis_options(size: str, *, xlabels: str, xrange: tuple[float, float], xtitle: str, ytitle: str,
                 ydec_local: str = "es_dec") -> list[str]:
    """Left + bottom axes, no grid, horizontal y labels with leading zero, axis titles, zero line."""
    z = SIZES[size]
    return [f"xlabel({xlabels}, labsize({z['tick']}pt) nogrid)",
            f"ylabel(#5, labsize({z['tick']}pt) angle(horizontal) nogrid format(%9.`{ydec_local}'f))",
            f"xscale(range({xrange[0]} {xrange[1]}))",
            f'xtitle("{xtitle}", size({z["title"]}pt))',
            f'ytitle("{ytitle}", size({z["title"]}pt))',
            f"yline(0, lcolor(gs10) lwidth({z['lw'] * 0.8:.2f}pt))"]


def xline_option(size: str, at: float) -> str:
    """Dashed vertical reference line (e.g. treatment onset)."""
    z = SIZES[size]
    return f"xline({at}, lcolor(gs6) lpattern(dash) lwidth({z['lw'] * 0.8:.2f}pt))"


def legend_option(size: str, labels: list[str]) -> str:
    """Legend inside the plot, top left, only for overlays (``legend(off)`` for a single series)."""
    z = SIZES[size]
    n = len(labels)
    if n <= 1:
        return "legend(off)"
    order = " ".join(f'{LAYERS_PER_SERIES * j + 2} "{labels[j]}"' for j in range(n))
    return (f"legend(order({order}) ring(0) position(11) cols(1) size({z['tick']}pt) "
            "region(lstyle(none) fcolor(none)) symxsize(14pt))")


def finish_options(size: str, *, note_local: str, gname: str) -> list[str]:
    """Note under the plot, white regions, physical size, monochrome scheme, named graph."""
    z = SIZES[size]
    return [f"note(`{note_local}', size({z['note']}pt) span)",
            "graphregion(color(white) margin(small)) plotregion(color(white) lstyle(none))",
            f"xsize({z['w']}) ysize({z['h']}) scheme(s1mono) name({gname}, replace)"]


def ydec_lines(local: str = "es_dec") -> list[str]:
    """Decimals of the y labels from the drawn range (lo / hi variables of the current frame)."""
    return ["    * y 轴刻度：按区间宽度决定小数位，并保留前导零（0.5 而不是 .5）",
            "    quietly summarize lo, meanonly",
            "    local es_ymin = min(r(min), 0)",
            "    quietly summarize hi, meanonly",
            "    local es_ymax = max(r(max), 0)",
            f"    local {local} = max(0, min(4, ceil(-log10((`es_ymax' - `es_ymin') / 5))))"]


def ci_lines(level: float) -> list[str]:
    """t-based interval bounds from b, se, df (never 1.96)."""
    a = (100 - level) / 200
    return [f"    quietly generate double lo = b - invttail(df, {a!r})*se",
            f"    quietly generate double hi = b + invttail(df, {a!r})*se"]


def options_block(opts: list[str]) -> list[str]:
    """The ``, opt ///`` tail of a twoway command (last line without the continuation)."""
    lines = ["        , ///", *(f"        {o} ///" for o in opts)]
    lines[-1] = lines[-1].removesuffix(" ///")
    return lines


def export_command(path: str, gname: str, fmt: str = "pdf") -> str:
    return f'graph export "{path}", as({fmt}) name({gname}) replace'

"""Build the embedded interface font frontend/src/design/fonts/inter-sa.woff2 from the Inter variable font.

    uv run --no-project --with fonttools --with brotli python frontend/scripts/make-inter-subset.py "Inter[opsz,wght].ttf"

Source: Inter 4.001 (git-66647c0bb), the variable font of Google Fonts (github.com/google/fonts, ofl/inter/
Inter[opsz,wght].ttf), the same build that @fontsource-variable/inter 5.2.5 is cut from. Steps (fontTools):
  1. varLib.instancer: optical size pinned at 14 (Inter's text size, the default), weight axis kept as 400-700;
  2. subset to the Unicode blocks below (only the characters Inter actually has are kept), keeping the OpenType
     layout features listed in FEATURES (tnum for the tables' tabular figures, case, kerning, mark positioning);
  3. woff2. The family name stays "Inter" inside the file; the panels' CSS names the face "stata-apps Inter".
CJK and full-width Chinese punctuation are deliberately not included: they fall through to the system Chinese faces.
Writes the font's exact character map into the unicode-range of frontend/src/design/fonts.css (tests read it from
there) and prints the glyph / byte counts.
"""

from __future__ import annotations

import io
import re
import sys
import textwrap
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

OUT = Path(__file__).resolve().parents[1] / "src" / "design" / "fonts" / "inter-sa.woff2"
CSS = OUT.parents[1] / "fonts.css"
EXPECT_VERSION = "Version 4.001;git-66647c0bb"

BLOCKS = [
    (0x0020, 0x007E, "Basic Latin"),
    (0x00A0, 0x00FF, "Latin-1 Supplement"),
    (0x0100, 0x017F, "Latin Extended-A"),
    (0x0180, 0x024F, "Latin Extended-B"),
    (0x02B0, 0x02FF, "Spacing Modifier Letters"),
    (0x0300, 0x036F, "Combining Diacritical Marks"),
    (0x0370, 0x03FF, "Greek and Coptic"),
    (0x0400, 0x04FF, "Cyrillic"),
    (0x0500, 0x052F, "Cyrillic Supplement"),
    (0x1E00, 0x1EFF, "Latin Extended Additional (Vietnamese)"),
    (0x2000, 0x206F, "General Punctuation"),
    (0x2070, 0x209F, "Superscripts and Subscripts"),
    (0x20A0, 0x20CF, "Currency Symbols"),
    (0x2100, 0x214F, "Letterlike Symbols"),
    (0x2150, 0x218F, "Number Forms"),
    (0x2190, 0x21FF, "Arrows"),
    (0x2200, 0x22FF, "Mathematical Operators"),
    (0x25A0, 0x25FF, "Geometric Shapes"),
    (0x2303, 0x2304, "Misc Technical: up / down arrowhead (control key, menu chevron)"),
    (0x2318, 0x2318, "Misc Technical: place of interest (command key)"),
    (0x2325, 0x2325, "Misc Technical: option key"),
    (0x2713, 0x2713, "Dingbats: check mark (menus)"),
]
FEATURES = ["kern", "mark", "mkmk", "calt", "ccmp", "locl", "case", "tnum", "pnum"]


def ranges(cps: list[int]) -> str:
    out, start, prev = [], None, None
    for c in sorted(cps):
        if start is None:
            start = prev = c
        elif c == prev + 1:
            prev = c
        else:
            out.append((start, prev))
            start = prev = c
    out.append((start, prev))
    return ", ".join(f"U+{a:04X}" if a == b else f"U+{a:04X}-{b:04X}" for a, b in out)


def build(src: str, blocks=BLOCKS, out: Path | None = OUT) -> bytes:
    font = TTFont(src, recalcTimestamp=False)
    ver = font["name"].getDebugName(5)
    if ver != EXPECT_VERSION:
        raise SystemExit(f"unexpected Inter build: {ver!r} (expected {EXPECT_VERSION!r})")
    font = instancer.instantiateVariableFont(font, {"opsz": 14, "wght": (400, 700)})
    tmp = io.BytesIO()
    font.save(tmp)   # round-trip so the subsetter sees fully compiled tables
    font = TTFont(io.BytesIO(tmp.getvalue()), recalcTimestamp=False)
    wanted = [c for a, b, _ in blocks for c in range(a, b + 1)]
    opts = subset.Options()
    opts.layout_features = FEATURES
    opts.flavor = "woff2"
    opts.name_IDs = ["*"]
    opts.notdef_outline = True
    sub = subset.Subsetter(opts)
    sub.populate(unicodes=wanted)
    sub.subset(font)
    buf = io.BytesIO()
    font.flavor = "woff2"
    font.recalcTimestamp = False   # reproducible bytes: keep the source font's head.modified
    font.save(buf)
    data = buf.getvalue()
    if out is not None:
        out.write_bytes(data)
    return data


if __name__ == "__main__":
    data = build(sys.argv[1])
    f = TTFont(io.BytesIO(data))
    cmap = f.getBestCmap()
    print(f"{OUT.name}: {len(data):,} bytes, {len(f.getGlyphOrder())} glyphs, {len(cmap)} characters")
    rng = ranges(list(cmap))
    css = CSS.read_text(encoding="utf-8")
    new = "  unicode-range: " + "\n    ".join(textwrap.wrap(rng, 112, break_on_hyphens=False)) + ";"
    css, n = re.subn(r"  unicode-range:[^;]+;", lambda m: new, css, count=1)
    assert n == 1, "no unicode-range in fonts.css"
    CSS.write_text(css, encoding="utf-8", newline="\n")
    print("unicode-range written to", CSS.name)

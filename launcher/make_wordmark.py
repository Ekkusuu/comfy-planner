"""Draws the README header: the mark beside "Comfy Planner", as one SVG per GitHub theme (text as outlines, so no font is needed).
Uses the mark geometry from make_icons.py and the app's own typeface (Geist, from the UI's font package, weight 600).
Run: uv run --with fonttools --with brotli python launcher/make_wordmark.py
Writes assets/brand/comfy-planner-wordmark-dark.svg (light text, for dark pages) and -light.svg (dark text, for light pages).
"""
import pathlib
import sys

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "launcher"))
import make_icons  # noqa: E402

FONT = ROOT / "ui" / "node_modules" / "@fontsource-variable" / "geist" / "files" / "geist-latin-wght-normal.woff2"
TEXT = "Comfy Planner"
WEIGHT = 600
MARK = 64            # mark size in the SVG (the mark's own 64 grid, 1:1)
GAP = 22             # space between mark and text
CAP = 30             # height of the capitals; the text is centred on the mark by its capital height
TRACK = -0.01        # letter spacing, in em
INKS = {"dark": "#E6EDF3", "light": "#1F2328"}   # GitHub's text colours in its dark and light themes


def text_path(font):
    """The text as one SVG path, baseline at y=0 and capitals CAP tall, plus its advance width."""
    glyphs, cmap, upem = font.getGlyphSet(), font.getBestCmap(), font["head"].unitsPerEm
    cap_height = font["OS/2"].sCapHeight or 0.7 * upem
    k = CAP / cap_height
    pen, x = SVGPathPen(glyphs), 0.0
    for ch in TEXT:
        name = cmap[ord(ch)]
        glyphs[name].draw(TransformPen(pen, (k, 0, 0, -k, x, 0)))
        x += glyphs[name].width * k + TRACK * upem * k
    return pen.getCommands(), x - TRACK * upem * k


def main():
    font = TTFont(str(FONT))
    if "fvar" in font:
        font = instantiateVariableFont(font, {"wght": WEIGHT})
    path, width = text_path(font)
    mark = make_icons.svg().split(">", 1)[1].rsplit("</svg>", 1)[0]     # the mark's shapes, without its <svg> wrapper
    pad = 2
    total_w = pad + MARK + GAP + width + pad
    total_h = MARK + 2 * pad
    baseline = pad + MARK / 2 + CAP / 2      # capitals centred on the mark's middle
    out = ROOT / "assets" / "brand"
    out.mkdir(parents=True, exist_ok=True)
    for theme, ink in INKS.items():
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_w:.1f} {total_h:.1f}" width="{total_w:.0f}" height="{total_h:.0f}">'
               f'<title>Comfy Planner</title>'
               f'<g transform="translate({pad} {pad})">{mark}</g>'
               f'<path transform="translate({pad + MARK + GAP:.2f} {baseline:.2f})" fill="{ink}" d="{path}"/></svg>')
        (out / f"comfy-planner-wordmark-{theme}.svg").write_text(svg, encoding="utf-8")
    print("ok", round(total_w), round(total_h))


if __name__ == "__main__":
    main()

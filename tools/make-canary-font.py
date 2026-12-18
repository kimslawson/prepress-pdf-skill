#!/usr/bin/env python3
"""Build prepress-pdf/canary/assets/CanaryBlock.woff2: a tiny original block
font (uppercase C A N R Y, space) used by the canary board to exercise the
uploaded-font path. Drawn from rectangles; MIT like the rest of the repo."""
import pathlib
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

S, W, H = 140, 620, 700  # stroke, advance-ish width, cap height


def rect(pen, x0, y0, x1, y1):
    pen.moveTo((x0, y0)); pen.lineTo((x0, y1)); pen.lineTo((x1, y1)); pen.lineTo((x1, y0)); pen.closePath()


def quad(pen, pts):
    pen.moveTo(pts[0]); [pen.lineTo(p) for p in pts[1:]]; pen.closePath()


def glyph(draw):
    p = TTGlyphPen(None); draw(p); return p.glyph()


G = {
    ".notdef": glyph(lambda p: rect(p, 50, 0, 450, H)),
    "space": glyph(lambda p: None),
    "C": glyph(lambda p: (rect(p, 40, 0, 180, H), rect(p, 40, H - S, W - 40, H), rect(p, 40, 0, W - 40, S))),
    "A": glyph(lambda p: (rect(p, 40, 0, 180, H), rect(p, W - 180, 0, W - 40, H), rect(p, 40, H - S, W - 40, H),
                          rect(p, 40, 300, W - 40, 300 + S))),
    "N": glyph(lambda p: (rect(p, 40, 0, 180, H), rect(p, W - 180, 0, W - 40, H),
                          quad(p, [(40, H), (180, H), (W - 40, 0), (W - 180, 0)]))),
    "R": glyph(lambda p: (rect(p, 40, 0, 180, H), rect(p, 40, H - S, W - 40, H), rect(p, W - 180, 330, W - 40, H),
                          rect(p, 40, 330, W - 40, 330 + S), quad(p, [(300, 330), (450, 330), (W - 40, 0), (W - 190, 0)]))),
    "Y": glyph(lambda p: (rect(p, (W - S) // 2, 0, (W + S) // 2, 360),
                          quad(p, [(40, H), (190, H), ((W + S) // 2, 330), ((W - S) // 2, 330)]),
                          quad(p, [(W - 190, H), (W - 40, H), ((W + S) // 2, 330), ((W - S) // 2, 330)]))),
}
order = list(G)
fb = FontBuilder(1000, isTTF=True)
fb.setupGlyphOrder(order)
fb.setupCharacterMap({0x20: "space", ord("C"): "C", ord("A"): "A", ord("N"): "N", ord("R"): "R", ord("Y"): "Y"})
fb.setupGlyf(G)
fb.setupHorizontalMetrics({g: (300 if g == "space" else W + 60, 0) for g in order})
fb.setupHorizontalHeader(ascent=800, descent=-200)
fb.setupNameTable({"familyName": "Canary Block", "styleName": "Regular", "fullName": "Canary Block Regular",
                   "psName": "CanaryBlock-Regular", "copyright": "prepress-pdf canary font, MIT license"})
fb.setupOS2(sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200, usWeightClass=900, fsType=0)
fb.setupPost()
out = pathlib.Path(__file__).resolve().parent.parent / "prepress-pdf/canary/assets/CanaryBlock.woff2"
fb.font.flavor = "woff2"
fb.save(out)
print("wrote", out)

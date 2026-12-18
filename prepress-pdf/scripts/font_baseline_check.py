#!/usr/bin/env python3
"""Find (and optionally fix) glyphs drawn at the wrong height in a font, like
Google Fonts' Nanum Gothic, whose i, period and comma sit about 5% of the em
below the baseline. Such bugs are invisible in most words and only show on
narrow letters and punctuation.

Check:  font_baseline_check.py FONT.ttf [FONT2.woff2 ...]
Fix:    font_baseline_check.py FONT.ttf --fix --family "New Family Name" [--out DIR]

Checks the Latin letters and punctuation that should sit on the baseline
(bottom near 0, allowing round overshoot), the period against the '!' dot,
and the comma's top against the period's top. With --fix, each flagged glyph
is moved vertically by the measured offset, the font is renamed (OFL fonts
with a Reserved Font Name may not keep their name once modified), and a TTF
plus a Latin-subset WOFF2 are written.
"""
from __future__ import annotations
import argparse, pathlib, sys
from fontTools.ttLib import TTFont

FLAT = "hiklmnrvwxzHIKLMNTVWXYZEFBDPR1"  # flat-bottomed: bottom should be ~0
ROUND = "abcdeosuUtCGOS0368!"            # round overshoot below 0 is normal


def contours(gl, name):
    c, ends, _ = gl[name].getCoordinates(gl)
    out, s = [], 0
    for e in ends:
        out.append(c[s:e + 1]); s = e + 1
    return out


def measure(font):
    gl = font["glyf"] if "glyf" in font else None
    cmap = font.getBestCmap()
    upm = font["head"].unitsPerEm
    gs = font.getGlyphSet()
    from fontTools.pens.boundsPen import BoundsPen
    def bounds(ch):
        if ord(ch) not in cmap:
            return None
        p = BoundsPen(gs); gs[cmap[ord(ch)]].draw(p); return p.bounds
    tol_flat, tol_round = 0.012 * upm, 0.03 * upm
    issues = {}
    for ch in FLAT + ROUND:
        b = bounds(ch)
        if not b:
            continue
        ymin = b[1]
        tol = tol_round if ch in ROUND else tol_flat
        if ymin < -tol or (ch in FLAT and ymin > tol):
            issues[ch] = -ymin
    # period vs the dot of '!'
    bp, be = bounds("."), bounds("!")
    if bp and be and gl is not None:
        dot = min(min(y for x, y in c) for c in contours(gl, cmap[ord("!")]))
        if abs(bp[1] - dot) > tol_round:
            issues["."] = dot - bp[1]
            # period and comma are drawn as a pair; move the comma with it
            if bounds(","):
                issues[","] = issues["."]
    return issues


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("fonts", nargs="+"); ap.add_argument("--fix", action="store_true")
    ap.add_argument("--family"); ap.add_argument("--out", default=".")
    a = ap.parse_args()
    bad = False
    for fn in a.fonts:
        f = TTFont(fn)
        name = f["name"].getDebugName(4)
        issues = measure(f)
        if not issues:
            print(f"OK    {name} ({fn})"); continue
        bad = True
        print(f"SHIFT {name} ({fn}): " + ", ".join(f"'{c}' {dy:+.0f}" for c, dy in issues.items())
              + f" units (em = {f['head'].unitsPerEm})")
        if a.fix:
            if "glyf" not in f:
                print("      --fix supports TrueType outlines only"); continue
            gl, cmap = f["glyf"], f.getBestCmap()
            for ch, dy in issues.items():
                g = gl[cmap[ord(ch)]]
                if g.isComposite():
                    for comp in g.components:
                        comp.y += round(dy)
                else:
                    g.getCoordinates(gl)[0].translate((0, round(dy)))
                g.recalcBounds(gl)
            fam = a.family or (f["name"].getDebugName(1) + " Fixed")
            wt = f["OS/2"].usWeightClass
            style = {100: "Thin", 200: "ExtraLight", 300: "Light", 400: "Regular", 500: "Medium",
                     600: "SemiBold", 700: "Bold", 800: "ExtraBold", 900: "Black"}.get(round(wt / 100) * 100, "Regular")
            if f["head"].macStyle & 2: style = (style if style != "Regular" else "") + "Italic"
            ps = fam.replace(" ", "") + "-" + style
            for r in f["name"].names:
                if r.nameID in (1, 16): r.string = fam
                elif r.nameID == 4: r.string = f"{fam} {style}"
                elif r.nameID == 6: r.string = ps
                elif r.nameID == 3: r.string = ps + "-baselinefix"
            out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
            ttf = out / f"{ps}.ttf"; f.save(ttf)
            from fontTools.subset import Subsetter, Options
            o = Options(); o.flavor = "woff2"; o.layout_features = ["*"]; o.name_IDs = ["*"]
            s = Subsetter(o)
            s.populate(unicodes=list(range(0x20, 0x7F)) + list(range(0xA0, 0x180)) + [0x2013, 0x2014, 0x2018, 0x2019, 0x201C, 0x201D, 0x2022, 0x2026])
            w = TTFont(ttf); s.subset(w); w.flavor = "woff2"; w.save(out / f"{ps}.woff2")
            print(f"      fixed -> {ttf} and {ps}.woff2 (family '{fam}')")
    sys.exit(1 if bad and not a.fix else 0)


if __name__ == "__main__":
    main()

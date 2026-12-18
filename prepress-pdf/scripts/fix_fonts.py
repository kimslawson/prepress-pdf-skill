#!/usr/bin/env python3
"""Make local (non-Google) web fonts embed as real CID TrueType in Chrome's PDF.

Chrome's PDF backend embeds two kinds of font as Type 3 (glyph procedures, no
real font program, and outline_pdf.py cannot read them):
  1. variable fonts (an `fvar` table), whatever their outline format;
  2. static OpenType fonts with CFF/CFF2 (PostScript) outlines, usually .otf.
render_pdf.py calls this module for every @font-face whose src is a local
file: CFF fonts are converted to TrueType outlines (cu2qu, max error 1 unit),
and variable fonts get one static instance per (weight, width, optical size,
style) combination the page actually uses, at the axis values the browser would
have used.

Run alone to inspect fonts:  fix_fonts.py FONT...
Python 3.9+, fontTools only (brotli for .woff2).
"""
from __future__ import annotations
import re, sys, pathlib, hashlib, urllib.parse
from fontTools.ttLib import TTFont, newTable
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.ttGlyphPen import TTGlyphPen


def kind(path) -> str | None:
    """'variable', 'cff' or None (already fine)."""
    f = TTFont(str(path), lazy=True)
    if "fvar" in f:
        return "variable"
    if "CFF " in f or "CFF2" in f:
        return "cff"
    return None


def to_truetype(font: TTFont, max_err=1.0) -> TTFont:
    """Replace CFF/CFF2 outlines with quadratic TrueType outlines, in place."""
    if "glyf" in font:
        return font
    gs = font.getGlyphSet(); order = font.getGlyphOrder(); glyphs = {}
    for n in order:
        pen = TTGlyphPen(gs)
        gs[n].draw(Cu2QuPen(pen, max_err, reverse_direction=True))
        glyphs[n] = pen.glyph()
    for t in ("CFF ", "CFF2", "VORG"):
        if t in font:
            del font[t]
    font["loca"] = newTable("loca")
    g = font["glyf"] = newTable("glyf"); g.glyphOrder = order; g.glyphs = glyphs
    m = font["maxp"] = newTable("maxp"); m.tableVersion = 0x00010000
    for a in ("maxPoints", "maxContours", "maxCompositePoints", "maxCompositeContours",
              "maxTwilightPoints", "maxStorage", "maxFunctionDefs", "maxInstructionDefs",
              "maxStackElements", "maxSizeOfInstructions", "maxComponentElements",
              "maxComponentDepth"):
        setattr(m, a, 0)
    m.maxZones = 1; m.numGlyphs = len(glyphs)
    font["head"].glyphDataFormat = 0
    post = font["post"]; post.formatType = 2.0; post.extraNames = []; post.mapping = {}
    post.glyphOrder = order
    font.sfntVersion = "\x00\x01\x00\x00"; font.recalcBBoxes = True
    return font


def rename(font: TTFont, family: str):
    for r in font["name"].names:
        if r.nameID in (1, 4, 16):
            r.string = family
        elif r.nameID == 6:
            r.string = re.sub(r"[^A-Za-z0-9-]", "-", family)[:63]
        elif r.nameID == 17:
            r.string = "Regular"


def convert_cff(src, outdir: pathlib.Path) -> pathlib.Path:
    dst = outdir / (pathlib.Path(src).stem + ".tt.ttf")
    if not dst.exists():
        f = TTFont(str(src)); f.flavor = None
        to_truetype(f).save(str(dst))
    return dst


def axes(path):
    f = TTFont(str(path), lazy=True)
    return {a.axisTag: (a.minValue, a.defaultValue, a.maxValue) for a in f["fvar"].axes}


def instance(src, loc: dict, family: str, outdir: pathlib.Path) -> pathlib.Path:
    from fontTools.varLib import instancer
    tag = hashlib.sha1(f"{src}{sorted(loc.items())}".encode()).hexdigest()[:10]
    dst = outdir / f"{pathlib.Path(src).stem}-{tag}.ttf"
    if not dst.exists():
        f = TTFont(str(src)); f.flavor = None
        g = instancer.instantiateVariableFont(f, loc)
        to_truetype(g); rename(g, family); g.save(str(dst))
    return dst


# ---------- @font-face discovery -------------------------------------------------
FACE_RE = re.compile(r"@font-face\s*{([^}]*)}", re.S | re.I)


def _desc(block, name):
    m = re.search(rf"(?<![-\w]){name}\s*:\s*([^;]+)", block, re.I)
    return m.group(1).strip() if m else None


def _range(v, default, conv):
    if not v:
        return (default, default)
    parts = [conv(p) for p in v.split()]
    return (parts[0], parts[-1])


def _weight(p):
    return {"normal": 400, "bold": 700}.get(p, None) or float(p)


def _stretch(p):
    return float(p.rstrip("%")) if p.endswith("%") else {
        "ultra-condensed": 50, "extra-condensed": 62.5, "condensed": 75, "semi-condensed": 87.5,
        "normal": 100, "semi-expanded": 112.5, "expanded": 125}.get(p, 100)


def faces_in_css(css: str, base_uri: str):
    """Every @font-face in a stylesheet whose src is a local file."""
    out = []
    for m in FACE_RE.finditer(css):
        b = m.group(1)
        fam = (_desc(b, "font-family") or "").strip("'\" ")
        src = _desc(b, "src") or ""
        u = re.search(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", src)
        if not fam or not u:
            continue
        url = urllib.parse.urljoin(base_uri, u.group(1))
        if not url.startswith("file:"):
            continue
        path = pathlib.Path(urllib.parse.unquote(urllib.parse.urlparse(url).path))
        if not path.exists():
            continue
        out.append({"family": fam, "path": str(path),
                    "weight": _range(_desc(b, "font-weight"), 400, _weight),
                    "stretch": _range(_desc(b, "font-stretch"), 100, _stretch),
                    "style": (_desc(b, "font-style") or "normal").split()[0]})
    return out


def collect_faces(html: str, page_uri: str):
    """@font-face rules from inline <style> and linked local stylesheets (one @import level)."""
    faces = []
    for css in re.findall(r"<style[^>]*>(.*?)</style>", html, re.S | re.I):
        faces += faces_in_css(css, page_uri)
    def sheet(uri, depth=0):
        p = pathlib.Path(urllib.parse.unquote(urllib.parse.urlparse(uri).path))
        if not p.exists():
            return
        css = p.read_text(encoding="utf-8", errors="replace")
        faces.extend(faces_in_css(css, uri))
        if depth < 2:
            for imp in re.findall(r"@import\s+(?:url\()?['\"]([^'\"]+)['\"]", css):
                sheet(urllib.parse.urljoin(uri, imp), depth + 1)
    for href in re.findall(r"<link[^>]+rel=[\"']?stylesheet[^>]*>", html, re.I):
        h = re.search(r"href=[\"']([^\"']+)", href)
        if h:
            u = urllib.parse.urljoin(page_uri, h.group(1))
            if u.startswith("file:"):
                sheet(u)
    return faces


def face_css(family, path, weight, stretch, style):
    return (f"@font-face{{font-family:'{family}';src:url('{pathlib.Path(path).as_uri()}');"
            f"font-weight:{weight};font-stretch:{stretch}%;font-style:{style}}}")


if __name__ == "__main__":
    for p in sys.argv[1:]:
        k = kind(p)
        print(p, "->", k or "ok (static TrueType)", axes(p) if k == "variable" else "")

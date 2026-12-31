#!/usr/bin/env python3
"""Make a copy of a PDF with every glyph converted to vector outlines, for
printers that ask for "fonts outlined" or "no live type".

Usage: outline_pdf.py IN.pdf OUT.pdf
   or: render_pdf.py ... --curves   (renders, then writes OUT-curves.pdf too)

Why: a PDF with embedded font subsets prints correctly anywhere, but design
apps that OPEN a PDF for editing (Affinity, Illustrator) ignore embedded fonts
and substitute any font that is not installed. With curves there is nothing to
substitute.

How: for each text run PyMuPDF reports (font, size, colour, glyph ids and
origins), the glyph outlines are read from the font program embedded in the
PDF (fontTools) and drawn back as filled vector paths at the same place. Then
all text is removed with a text-only redaction, which leaves images and vector
art untouched. Nothing is rasterized.

Limits: needs embedded TrueType/OpenType fonts; runs in other fonts (Type 3)
are reported as skipped. Outlines are drawn on top of the page, so a picture
or shape that was originally drawn OVER text would end up under it (rare in
flyers; check the proof). Live text is gone afterwards, so keep the vector PDF
as well. Where Ghostscript exists,
`gs -o out.pdf -dNoOutputFonts -sDEVICE=pdfwrite in.pdf` is the standard
alternative.
"""
from __future__ import annotations
import io, sys
import pymupdf
from fontTools.ttLib import TTFont
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.basePen import BasePen


class ShapePen(BasePen):
    """Glyph-space pen that draws into a pymupdf Shape through a transform."""
    def __init__(self, glyphset, shape, xf):
        super().__init__(glyphset)
        self.shape, self.xf, self.cur = shape, xf, None
    def P(self, p):
        return pymupdf.Point(*self.xf(p))
    def _moveTo(self, p):
        self.cur = p
    def _lineTo(self, p):
        self.shape.draw_line(self.P(self.cur), self.P(p)); self.cur = p
    def _curveToOne(self, c1, c2, p):
        self.shape.draw_bezier(self.P(self.cur), self.P(c1), self.P(c2), self.P(p)); self.cur = p
    def _qCurveToOne(self, c, p):
        p0 = self.cur
        c1 = (p0[0] + 2 / 3 * (c[0] - p0[0]), p0[1] + 2 / 3 * (c[1] - p0[1]))
        c2 = (p[0] + 2 / 3 * (c[0] - p[0]), p[1] + 2 / 3 * (c[1] - p[1]))
        self._curveToOne(c1, c2, p)
    def _closePath(self):
        pass


def _tounicode(doc, xref):
    """gid -> unicode text, from the font's ToUnicode CMap (bfchar and bfrange)."""
    import re
    t = doc.xref_get_key(xref, "ToUnicode")
    if t[0] != "xref":
        return {}
    try:
        cm = doc.xref_stream(int(t[1].split()[0])).decode("latin-1")
    except Exception:
        return {}
    def u(h):
        b = bytes.fromhex(h)
        try:
            return b.decode("utf-16-be")
        except Exception:
            return ""
    out = {}
    for blk in re.findall(r"beginbfchar(.*?)endbfchar", cm, re.S):
        for a, b in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", blk):
            out[int(a, 16)] = u(b)
    for blk in re.findall(r"beginbfrange(.*?)endbfrange", cm, re.S):
        for a, b, rest in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(\[[^\]]*\]|<[0-9A-Fa-f]+>)", blk):
            lo, hi = int(a, 16), int(b, 16)
            if rest.startswith("["):
                for i, h in enumerate(re.findall(r"<([0-9A-Fa-f]+)>", rest)):
                    out[lo + i] = u(h)
            else:
                base = u(rest[1:-1])
                if base:
                    for i in range(hi - lo + 1):
                        out[lo + i] = base[:-1] + chr(ord(base[-1]) + i)
    return out


def embedded_fonts(doc, page):
    """[(name without subset prefix, TTFont, gid->unicode)] for fonts embedded on this page.
    Kept as a list: two subsets can share a name, and text traces cut names at 24 characters,
    so "...-Grotesque-10" arrives as "...-Grotesque-1" (see pick_font)."""
    out = []
    for xref, ext, ftype, basefont, *_ in page.get_fonts(full=True):
        key = basefont.split("+")[-1]
        cands = [xref]
        desc = doc.xref_get_key(xref, "DescendantFonts")
        if desc[0] == "array":
            cands.append(int(desc[1].strip("[]").split()[0]))
        for x in cands:
            try:
                buf = doc.extract_font(x)[3]
                if buf:
                    out.append((key, TTFont(io.BytesIO(buf)), _tounicode(doc, xref))); break
            except Exception as e:
                print(f"  cannot read font {basefont}: {e}")
    return out


def pick_font(fonts, name, chars, size=None, direction=(1, 0)):
    """The embedded font a trace span uses. Names can be cut short and shared, so among the
    fonts whose name starts with the trace's, keep those whose ToUnicode map agrees with the
    span's (unicode, glyph id) pairs, then take the one whose advance widths best explain the
    spacing of the glyph origins (instances of one family often share a ToUnicode map)."""
    cands = [f for f in fonts if f[0].startswith(name)]
    if len(cands) <= 1:
        return cands[0][1] if cands else None
    def tu_score(f):
        tu = f[2]
        return sum(1 for ch in chars if tu.get(ch[1]) == chr(ch[0]))
    best = max(tu_score(f) for f in cands)
    cands = [f for f in cands if tu_score(f) == best]
    if len(cands) == 1 or not size:
        return cands[0][1]
    c, sn = direction
    def fit_err(f):
        tt = f[1]; order = tt.getGlyphOrder(); hm = tt["hmtx"]; k = size / tt["head"].unitsPerEm
        res = []
        for a_, b_ in zip(chars, chars[1:]):
            if a_[0] == 32 or b_[0] == 32 or not (0 <= a_[1] < len(order)):
                continue
            gap = (b_[2][0] - a_[2][0]) * c + (b_[2][1] - a_[2][1]) * sn
            res.append(gap - hm[order[a_[1]]][0] * k)
        if not res:
            return 0.0
        m = sorted(res)[len(res) // 2]          # letter spacing shifts every gap alike
        return sum(abs(r - m) for r in res)
    return min(cands, key=fit_err)[1]


def ink_boxes(page):
    """(x, y) of each glyph origin -> its ink box, from MuPDF's accurate glyph boxes.
    These follow the full text matrix in every PyMuPDF version."""
    out = {}
    raw = page.get_text("rawdict", flags=pymupdf.TEXT_ACCURATE_BBOXES)
    for b in raw["blocks"]:
        for l in b.get("lines", []):
            for sp in l["spans"]:
                for ch in sp["chars"]:
                    out[(round(ch["origin"][0], 1), round(ch["origin"][1], 1))] = ch["bbox"]
    return out


def v_scale(t, tt, s, boxes):
    """Vertical-to-horizontal scale of a trace span. A trace's "size" follows the horizontal
    scale of the text matrix, so text squeezed with Tz or scaleX() reports a smaller size and
    would be outlined short. Compare each glyph's ink height on the page with its height in
    the font at that size; unscaled text gives 1."""
    c, sn = t["dir"]
    if abs(sn) > 0.01:
        return 1.0
    gs, order = tt.getGlyphSet(), tt.getGlyphOrder()
    ks = []
    for ch in t["chars"]:
        box = boxes.get((round(ch[2][0], 1), round(ch[2][1], 1)))
        if box is None or not (0 <= ch[1] < len(order)):
            continue
        bp = BoundsPen(gs); gs[order[ch[1]]].draw(bp)
        if not bp.bounds or bp.bounds[3] - bp.bounds[1] < 50:
            continue
        ks.append((box[3] - box[1]) / ((bp.bounds[3] - bp.bounds[1]) * s))
        if len(ks) >= 7:
            break
    if not ks:
        return 1.0
    k = sorted(ks)[len(ks) // 2]
    return 1.0 if abs(k - 1) < 0.01 else k


def outline(src, dst):
    """Write dst: src with every glyph converted to filled vector paths."""
    doc = pymupdf.open(src)
    for page in doc:
        fonts = embedded_fonts(doc, page)
        boxes = ink_boxes(page)
        shape = page.new_shape()
        drawn = skipped = 0
        for t in page.get_texttrace():
            if t["type"] == 3 or t.get("opacity", 1) == 0:
                continue  # invisible text (OCR layers) is simply dropped
            name = t["font"].split("+")[-1]  # trace names are cut at 24 chars
            tt = pick_font(fonts, name, t["chars"], t["size"], t["dir"])
            if tt is None:
                skipped += len(t["chars"]); continue
            gs, order = tt.getGlyphSet(), tt.getGlyphOrder()
            s = t["size"] / tt["head"].unitsPerEm
            c, sn = t["dir"]
            ky = v_scale(t, tt, s, boxes)
            col = tuple(t["color"])[:3] if t.get("color") is not None else (0, 0, 0)
            for ch in t["chars"]:
                gid, (ox, oy) = ch[1], ch[2]
                if not (0 <= gid < len(order)):
                    continue
                xf = lambda p, ox=ox, oy=oy: (ox + s * (p[0] * c + p[1] * ky * sn), oy + s * (p[0] * sn - p[1] * ky * c))
                gs[order[gid]].draw(ShapePen(gs, shape, xf))
                shape.finish(fill=col, color=None, fill_opacity=t.get("opacity", 1),
                             closePath=True, even_odd=False, width=0)
                drawn += 1
        page.add_redact_annot(page.rect)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                              text=pymupdf.PDF_REDACT_TEXT_REMOVE)
        shape.commit(overlay=True)
        print(f"page {page.number + 1}: outlined {drawn} glyphs"
              + (f", SKIPPED {skipped} glyphs in unreadable fonts" if skipped else ""))
    doc.save(dst, garbage=4, deflate=True, clean=True)
    left = sum("/Type /Font" in doc.xref_object(x) for x in range(1, doc.xref_length()))
    print("wrote", dst, "(no fonts left)" if not left else f"(WARNING: {left} font objects remain)")
    import pathlib
    n = pathlib.Path(str(src) + ".notes")
    if n.exists():
        pathlib.Path(str(dst) + ".notes").write_text(n.read_text(encoding="utf-8"))


def main():
    outline(sys.argv[1], sys.argv[2])


if __name__ == "__main__":
    main()

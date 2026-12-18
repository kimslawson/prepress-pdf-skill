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


def embedded_fonts(doc, page):
    """basefont (subset prefix stripped) -> TTFont, for fonts embedded on this page."""
    out = {}
    for xref, ext, ftype, basefont, *_ in page.get_fonts(full=True):
        key = basefont.split("+")[-1]
        if key in out:
            continue
        cands = [xref]
        desc = doc.xref_get_key(xref, "DescendantFonts")
        if desc[0] == "array":
            cands.append(int(desc[1].strip("[]").split()[0]))
        for x in cands:
            try:
                buf = doc.extract_font(x)[3]
                if buf:
                    out[key] = TTFont(io.BytesIO(buf)); break
            except Exception as e:
                print(f"  cannot read font {basefont}: {e}")
    return out


def outline(src, dst):
    """Write dst: src with every glyph converted to filled vector paths."""
    doc = pymupdf.open(src)
    for page in doc:
        fonts = embedded_fonts(doc, page)
        shape = page.new_shape()
        drawn = skipped = 0
        for t in page.get_texttrace():
            if t["type"] == 3 or t.get("opacity", 1) == 0:
                continue  # invisible text (OCR layers) is simply dropped
            name = t["font"].split("+")[-1]  # trace names are cut at 24 chars
            tt = fonts.get(name) or next((f for k, f in fonts.items() if k.startswith(name)), None)
            if tt is None:
                skipped += len(t["chars"]); continue
            gs, order = tt.getGlyphSet(), tt.getGlyphOrder()
            s = t["size"] / tt["head"].unitsPerEm
            c, sn = t["dir"]
            col = tuple(t["color"])[:3] if t.get("color") is not None else (0, 0, 0)
            for ch in t["chars"]:
                gid, (ox, oy) = ch[1], ch[2]
                if not (0 <= gid < len(order)):
                    continue
                xf = lambda p, ox=ox, oy=oy: (ox + s * (p[0] * c + p[1] * sn), oy + s * (p[0] * sn - p[1] * c))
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

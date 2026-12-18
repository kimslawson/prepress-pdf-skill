#!/usr/bin/env python3
"""Prepress preflight for a PDF: page size (and bleed), fonts, image
resolution, rasterized regions, transparency, glyph-baseline bugs.

Pure Python (PyMuPDF + fontTools): no poppler or other command-line tools, so
it runs the same on macOS, Windows and Linux.

Usage: preflight.py FILE.pdf [--trim 8.5x11] [--bleed 0.125] [--min-ppi 300] [--png proof.png]

Multi-page: every page is checked. --trim and --bleed take one value for all
pages or a comma list with one per page (--trim 8.5x11,4x6 --bleed 0.125,0).
Without --trim, each page's own TrimBox is reported and checked for an even
bleed on all sides. --png writes proof.png, or proof-1.png, proof-2.png, ...

Prints a PASS / WARN / FAIL list (exit 1 if anything FAILs). --png also writes
a 150 dpi proof image.
"""
from __future__ import annotations

import argparse, io, os, pathlib, re, sys

import pymupdf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

FONT_TYPES = {"CIDFontType2": "CID TrueType", "CIDFontType0": "CID Type 0C", "Type3": "Type 3",
              "TrueType": "TrueType", "Type1": "Type 1", "Type1C": "Type 1C", "MMType1": "Type 1"}


def font_rows(doc, page):
    """One row per font on the page: (name, type label, embedded, subset, xref, descendant xref)."""
    rows = []
    for xref, ext, ftype, base, *_ in page.get_fonts(full=True):
        desc_x = None
        dk = doc.xref_get_key(xref, "DescendantFonts")
        if dk[0] == "array":
            desc_x = int(dk[1].strip("[]").split()[0])
        target = desc_x or xref
        sub = doc.xref_get_key(target, "Subtype")[1].lstrip("/")
        label = FONT_TYPES.get(sub, sub or ftype)
        if label == "Type 3":
            emb = True  # glyphs are drawn by the font's own procedures
        else:
            fd = doc.xref_get_key(target, "FontDescriptor")
            emb = False
            if fd[0] == "xref":
                fdx = int(fd[1].split()[0])
                emb = any(doc.xref_get_key(fdx, k)[0] == "xref" for k in ("FontFile", "FontFile2", "FontFile3"))
        rows.append((base or "(unnamed)", label, emb, bool(re.match(r"^[A-Z]{6}\+", base or "")), xref, desc_x))
    return rows


def image_rows(doc, page):
    """One row per distinct image drawn on the page: (w, h, ppi, color, enc, xref)."""
    rows, seen = [], set()
    for info in page.get_image_info(xrefs=True):
        x = info.get("xref") or 0
        if x and x in seen:
            continue
        seen.add(x)
        w, h = info["width"], info["height"]
        bb = pymupdf.Rect(info["bbox"])
        if bb.width <= 0 or bb.height <= 0:
            continue
        ppi = min(w / (bb.width / 72), h / (bb.height / 72))
        color, enc = {1: "gray", 3: "rgb", 4: "cmyk"}.get(info.get("colorspace"), "?"), "image"
        if x:
            cs = doc.xref_get_key(x, "ColorSpace")
            if "ICCBased" in cs[1] or cs[0] == "xref":
                color = "icc"
            if "DCTDecode" in doc.xref_get_key(x, "Filter")[1]:
                enc = "jpeg"
        rows.append((w, h, ppi, color, enc, x))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf"); ap.add_argument("--trim"); ap.add_argument("--bleed", default="0")
    ap.add_argument("--min-ppi", type=int, default=300); ap.add_argument("--png")
    a = ap.parse_args()
    out = []

    def say(level, msg):
        out.append((level, msg))

    doc = pymupdf.open(a.pdf)
    n = doc.page_count
    multi = n > 1
    tag = (lambda k: f"page {k + 1}: ") if multi else (lambda k: "")

    def per_page(value, conv):
        vals = [conv(v) for v in str(value).split(",")]
        if len(vals) == 1:
            return vals * n
        if len(vals) != n:
            sys.exit(f"{len(vals)} values given for {n} pages")
        return vals

    trims = per_page(a.trim, lambda t: tuple(float(x) for x in t.lower().split("x"))) if a.trim else [None] * n
    bleeds = per_page(a.bleed, float)
    sizes = []
    for k, pg in enumerate(doc):
        mb, tb = pg.mediabox, pg.trimbox
        w, h = mb.width / 72, mb.height / 72
        sizes.append(f"{w:.3f} x {h:.3f}")
        has_trimbox = abs(tb.width - mb.width) > 0.5 or abs(tb.height - mb.height) > 0.5
        if has_trimbox:
            bx, by = (mb.width - tb.width) / 2 / 72, (mb.height - tb.height) / 2 / 72
            say("INFO", f"{tag(k)}TrimBox marks a {tb.width / 72:.3f} x {tb.height / 72:.3f} in trim inside the page")
            if a.trim is None:
                if abs(bx - by) < 0.005:
                    say("PASS", f"{tag(k)}even bleed of {bx:.3f} in on every side")
                else:
                    say("WARN", f"{tag(k)}uneven bleed: {bx:.3f} in left/right, {by:.3f} in top/bottom")
        if trims[k]:
            tw, th = trims[k]; b = bleeds[k]
            ew, eh = tw + 2 * b, th + 2 * b
            if abs(w - ew) < 0.01 and abs(h - eh) < 0.01:
                say("PASS", f"{tag(k)}page = {tw}x{th} trim + {b} in bleed each side")
            else:
                say("FAIL", f"{tag(k)}page should be {ew:.3f} x {eh:.3f} in for {tw}x{th} trim + {b} in bleed (is {w:.3f} x {h:.3f})")
    if multi:
        say("INFO", f"{n} pages: " + ", ".join(f"{k + 1}) {sz}" for k, sz in enumerate(sizes)) + " in")
    else:
        say("INFO", f"1 page(s), {sizes[0]} in")
    first, mb = doc[0], doc[0].mediabox

    # fonts
    fonts, seen = [], set()
    for pg in doc:
        for row in font_rows(doc, pg):
            if row[0] not in seen:
                seen.add(row[0]); fonts.append(row)
    if not fonts:
        say("INFO", "no fonts (text outlined, or no text)")
    glyphless = any("Glyphless" in f[0] for f in fonts)
    for name, label, emb, sub, *_ in fonts:
        if "Glyphless" in name:
            say("WARN", "invisible 'Glyphless' text layer: page was flattened to an image by the exporter")
        elif not emb:
            say("FAIL", f"font NOT embedded: {name} ({label})")
        elif label == "Type 3":
            say("WARN", f"Type 3 font {name}: some RIPs choke and outline_pdf.py cannot read it; Chrome makes these from variable fonts and CFF (.otf) fonts, which render_pdf.py converts, so check where this one came from")
        else:
            say("PASS", f"embedded{' subset' if sub else ''}: {name} ({label})")

    # images
    images = [r + (k,) for k, pg in enumerate(doc) for r in image_rows(doc, pg)]
    producer = (doc.metadata or {}).get("producer") or ""
    # Fingerprint of the Claude Design canvas's own Export PDF (first seen 2026-12-03): no producer,
    # one JPEG over the whole page at 288 ppi (4 px per pt), invisible Glyphless text.
    # Keep in step with the compatibility table in SKILL.md.
    if glyphless and len(images) == 1 and doc.page_count == 1 and not producer.strip():
        if abs(images[0][0] / mb.width - 4) < 0.05:
            say("WARN", "this looks like a Claude Design canvas Export PDF: the page is one picture "
                        f"({images[0][0]}x{images[0][1]} px), no real fonts or vectors. Rebuild from the board with render_pdf.py")
    for iw, ih, ppi, color, enc, _, k in images:
        tag_ = f"{tag(k)}image {iw}x{ih}px at {ppi:.0f} ppi ({color}, {enc})"
        if ppi < 150:
            say("FAIL", tag_ + f": well under {a.min_ppi} ppi, will print soft")
        elif ppi < a.min_ppi * 0.95:
            say("WARN", tag_ + f": under {a.min_ppi} ppi")
        else:
            say("PASS", tag_)

    # rasterized repeats, transparency
    tiles = grad_masks = img_masks = shadings = 0
    for x in range(1, doc.xref_length()):
        o = " ".join(doc.xref_object(x).split())
        if "/PatternType 1" in o and "/XObject" in o:
            tiles += 1
        if "/PatternType 2" in o:
            shadings += 1
        m = re.search(r"/SMask\s*<<[^>]*?/S\s*/Luminosity[^>]*?/G\s+(\d+)\s+0\s+R", o)
        if m:
            g = doc.xref_object(int(m.group(1)))
            if "/Pattern" in g or "/Shading" in g:
                grad_masks += 1
            else:
                img_masks += 1
    if tiles:
        say("WARN", f"{tiles} tiling pattern(s) holding raster images: repeated backgrounds were "
                    "rasterized (Chrome does this at 72 dpi). Re-render with render_pdf.py, which expands them to vectors")
    if grad_masks:
        say("WARN", f"{grad_masks} transparent gradient(s) stored as luminosity soft masks: Affinity, pdf.js "
                    "and some RIPs draw these as solid boxes or magenta. Re-render without --keep-transparency to flatten them")
    if img_masks:
        say("INFO", f"{img_masks} soft-masked effect(s) (blurred shadows or glows): most apps handle these; "
                    "if an editor draws a box, drop the blur in the print version")

    # glyph-height bugs in embedded fonts (e.g. Nanum Gothic's low i . ,)
    from font_baseline_check import measure
    from fontTools.ttLib import TTFont
    for name, label, emb, sub, xref, desc_x in fonts:
        key = name.split("+")[-1]
        if key == "Glyphless" or not emb or label == "Type 3":
            continue
        buf = None
        for x in (xref, desc_x):
            if x:
                try:
                    buf = doc.extract_font(x)[3]
                except Exception:
                    buf = None
                if buf:
                    break
        if not buf:
            continue
        try:
            iss = measure(TTFont(io.BytesIO(buf)))
        except Exception:
            continue
        if iss:
            say("FAIL", f"font {key}: glyphs drawn off the baseline: "
                + ", ".join(f"'{c}' {dy:+.0f}" for c, dy in iss.items())
                + " units. Fix with font_baseline_check.py --fix and re-render")
        else:
            say("PASS", f"font {key}: baseline glyphs line up")
    if shadings:
        say("INFO", f"{shadings} vector gradient(s) (smooth shading): fine")
    if images:
        say("INFO", "colors are RGB; most digital/office printers convert fine, offset printers may ask for CMYK")

    notes = pathlib.Path(a.pdf + ".notes")
    if notes.exists():
        for line in notes.read_text(encoding="utf-8").splitlines():
            if line.strip():
                say("WARN", "render note: " + line.strip())

    for level, msg in out:
        print(f"{level:5} {msg}")
    if a.png:
        base = a.png[:-4] if a.png.endswith(".png") else a.png
        for k, pg in enumerate(doc):
            png = f"{base}-{k + 1}.png" if multi else base + ".png"
            pg.get_pixmap(dpi=150).save(png)
            print("proof:", png)
    sys.exit(1 if any(l == "FAIL" for l, _ in out) else 0)


if __name__ == "__main__":
    main()

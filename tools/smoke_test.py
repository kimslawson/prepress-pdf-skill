#!/usr/bin/env python3
"""Repo smoke test, the same on macOS, Windows and Linux.

Renders the sample flyer (all four PDFs), preflights them, checks the planted
problems are reported and the fixed ones are not, renders the multi-page
example (three pages, three sizes, mixed bleed), then runs the offline canary. Prints SMOKE TEST PASSED and exits 0, or says what failed.
"""
from __future__ import annotations

import pathlib, re, shutil, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
S = ROOT / "prepress-pdf" / "scripts"
OUT = ROOT / "out"
PY = sys.executable
problems = []


def run(*args):
    r = subprocess.run([PY, *map(str, args)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout + r.stderr


def expect(cond, what):
    print(("ok    " if cond else "FAIL  ") + what)
    if not cond:
        problems.append(what)


def main():
    shutil.rmtree(OUT, ignore_errors=True); OUT.mkdir()
    rc, text = run(S / "doctor.py", "--quick")
    print(text.strip().splitlines()[-1])
    if rc:
        print(text); sys.exit("SMOKE TEST FAILED: environment not ready")

    rc, log = run(S / "render_pdf.py", ROOT / "examples/sample-flyer/index.html", OUT / "sample.pdf",
                  "--width", "8.5in", "--height", "11in", "--bleed", "0.125in", "--curves")
    (OUT / "render.log").write_text(log, encoding="utf-8")
    expect(rc == 0, "render_pdf.py ran")
    for f in ("sample.pdf", "sample-curves.pdf", "sample-bleed.pdf", "sample-bleed-curves.pdf"):
        expect((OUT / f).exists(), f"{f} written")

    def pf(name, *args):
        _, t = run(S / "preflight.py", OUT / name, *args)
        (OUT / (name + ".preflight.txt")).write_text(t, encoding="utf-8")
        return t

    bleed = pf("sample-bleed.pdf", "--trim", "8.5x11", "--bleed", "0.125", "--png", OUT / "sample-proof.png")
    curves = pf("sample-bleed-curves.pdf", "--trim", "8.5x11", "--bleed", "0.125")
    trim = pf("sample.pdf", "--trim", "8.5x11")
    trim_curves = pf("sample-curves.pdf", "--trim", "8.5x11")

    expect("WARN  render note: a photo merged into a flattened region is only 46 ppi" in bleed, "low-res photo reported")
    expect("FAIL  font NanumGothic" in bleed, "Nanum Gothic baseline bug reported")
    expect(len(re.findall(r"^FAIL", bleed, re.M)) == 1, "exactly one FAIL in the bleed PDF")
    expect("PASS  page = 8.5x11.0 trim + 0.125 in bleed" in bleed, "bleed page size")
    expect("TrimBox marks a 8.500 x 11.000 in trim" in bleed, "TrimBox set")
    for bad in ("Type 3", "tiling pattern", "transparent gradient(s) stored"):
        expect(bad not in bleed, f"no '{bad}' in the bleed PDF")
    expect("no fonts" in curves, "curves PDF has no fonts")
    expect("PASS  page = 8.5x11.0 trim + 0.0 in bleed" in trim, "trimmed page size")
    expect("no fonts" in trim_curves and "PASS  page = 8.5x11.0 trim + 0.0 in bleed" in trim_curves, "trimmed curves PDF")

    # multi-page: 8.5x11 + 4x6 with 0.125in bleed, then a 3x3 with none
    rc, log = run(S / "render_pdf.py", OUT / "multi.pdf", "--manifest", ROOT / "examples/multipage/manifest.json", "--curves")
    (OUT / "multi-render.log").write_text(log, encoding="utf-8")
    expect(rc == 0, "multi-page render ran")
    for f in ("multi.pdf", "multi-curves.pdf", "multi-bleed.pdf", "multi-bleed-curves.pdf"):
        expect((OUT / f).exists(), f"{f} written")
    mb = pf("multi-bleed.pdf", "--trim", "8.5x11,4x6,3x3", "--bleed", "0.125,0.125,0")
    expect("3 pages: 1) 8.750 x 11.250, 2) 4.250 x 6.250, 3) 3.000 x 3.000 in" in mb, "multi-page sizes with bleed")
    for k, trim in ((1, "8.5x11.0"), (2, "4.0x6.0")):
        expect(f"PASS  page {k}: page = {trim} trim + 0.125 in bleed" in mb, f"page {k} trim + bleed")
    expect("PASS  page 3: page = 3.0x3.0 trim + 0.0 in bleed" in mb, "page 3 has no bleed")
    auto = pf("multi-bleed-curves.pdf")
    expect(auto.count("even bleed of 0.125 in on every side") == 2 and "no fonts" in auto, "per-page TrimBoxes survive outlining")
    mt = pf("multi.pdf", "--trim", "8.5x11,4x6,3x3")
    expect("3 pages: 1) 8.500 x 11.000, 2) 4.000 x 6.000, 3) 3.000 x 3.000 in" in mt, "each page cropped to its own trim")
    expect(len(re.findall(r"^FAIL", mt, re.M)) == 1 and "FAIL  font NanumGothic" in mt, "multi-page: only the planted font FAIL")
    expect("tiling pattern" not in mt, "multi-page: SVG tiles expanded on every page")

    # several scrims per photo, inside a scale() transform: every one must be
    # flattened, and every flattened image must land inside the page
    rc, log = run(S / "render_pdf.py", ROOT / "examples/scrims/index.html", OUT / "scrims.pdf",
                  "--width", "4in", "--height", "6in")
    (OUT / "scrims-render.log").write_text(log, encoding="utf-8")
    expect(rc == 0 and log.count("flattened a transparent gradient") == 4, "all four scrims flattened")
    sc = pf("scrims.pdf", "--trim", "4x6")
    expect("transparent gradient(s) stored" not in sc, "scrims: no soft masks left")
    import pymupdf
    pg = pymupdf.open(str(OUT / "scrims.pdf"))[0]
    off = [i["bbox"] for i in pg.get_image_info()
           if i["bbox"][0] < -1 or i["bbox"][1] < -1 or i["bbox"][2] > pg.rect.width + 1 or i["bbox"][3] > pg.rect.height + 1]
    expect(not off, "scrims: flattened images placed inside the page under scale()")

    # many instances of one family (names cut short in text traces) and squeezed text:
    # the outlined copy must match the vector PDF glyph for glyph
    rc, log = run(S / "render_pdf.py", ROOT / "examples/instances/index.html", OUT / "instances.pdf",
                  "--width", "4in", "--height", "6in", "--curves")
    (OUT / "instances-render.log").write_text(log, encoding="utf-8")
    expect(rc == 0 and (OUT / "instances-curves.pdf").exists(), "instances page rendered and outlined")
    if rc == 0 and (OUT / "instances-curves.pdf").exists():
        import pymupdf
        from PIL import Image, ImageChops, ImageFilter
        def png(f):
            pix = pymupdf.open(str(OUT / f))[0].get_pixmap(dpi=150)
            return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        a, b = png("instances.pdf"), png("instances-curves.pdf")
        d = ImageChops.difference(a, b).convert("L").point(lambda v: 255 if v > 120 else 0)
        solid = d.filter(ImageFilter.MinFilter(3)).histogram()[255]   # anti-aliasing fringes erode away
        expect(solid == 0, f"outlined text matches the vector PDF ({solid} px differ)")

    rc, text = run(S / "canary.py", "local", "--out", OUT / "canary")
    (OUT / "canary.txt").write_text(text, encoding="utf-8")
    expect(rc == 0 and "CANARY PASSED" in text, "offline canary passed")

    if problems:
        sys.exit(f"SMOKE TEST FAILED: {len(problems)} check(s); see {OUT}")
    print("SMOKE TEST PASSED")


if __name__ == "__main__":
    main()

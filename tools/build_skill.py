#!/usr/bin/env python3
"""Package prepress-pdf/ as dist/prepress-pdf.skill (a zip with the skill folder
at the top), ready to upload as a Claude skill. Same on every OS."""
import pathlib, zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
src, dist = ROOT / "prepress-pdf", ROOT / "dist"
dist.mkdir(exist_ok=True)
out = dist / "prepress-pdf.skill"
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for f in sorted(src.rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts and f.name != ".DS_Store":
            z.write(f, f.relative_to(ROOT).as_posix())
            print("  ", f.relative_to(ROOT).as_posix())
print("wrote", out)

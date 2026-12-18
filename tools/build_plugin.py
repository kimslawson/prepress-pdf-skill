#!/usr/bin/env python3
"""Package the plugin for uploading in Claude (Customize > Plugins > Add >
Upload plugin): dist/prepress-pdf-plugin.zip holding .claude-plugin/plugin.json,
the prepress-pdf/ skill, README and LICENSE. Leaves out the repo-only parts
(examples, tools, CI, the marketplace file). Same on every OS."""
import pathlib, zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
dist = ROOT / "dist"; dist.mkdir(exist_ok=True)
out = dist / "prepress-pdf-plugin.zip"
files = [ROOT / ".claude-plugin" / "plugin.json", ROOT / "README.md", ROOT / "LICENSE"]
files += [f for f in sorted((ROOT / "prepress-pdf").rglob("*"))
          if f.is_file() and "__pycache__" not in f.parts and f.name != ".DS_Store"]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for f in files:
        z.write(f, "prepress-pdf-plugin/" + f.relative_to(ROOT).as_posix())
print("wrote", out, f"({len(files)} files)")

#!/usr/bin/env python3
"""Turn a Design canvas's artboards into a page manifest for render_pdf.py.

  canvas_pages.py canvas.json [--boards A.dc.html,B.dc.html] [--bleed 0.125in]
                  [--page-name "Print"] [--out pages.json]

One artboard = one page, in the canvas's `order` (or the --boards order).
Board frames are CSS px (96 per inch). With --bleed, each frame is taken to
INCLUDE the bleed, so the trim size is frame - 2 x bleed; a frame that is too
small for that is an error. --page-name keeps only the boards on that canvas
page. Board files are referenced relative to canvas.json (they sit beside it
in project/).
"""
from __future__ import annotations

import argparse, json, pathlib, re, sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("canvas"); ap.add_argument("--boards"); ap.add_argument("--bleed", default="0in")
    ap.add_argument("--page-name"); ap.add_argument("--out", default="pages.json")
    a = ap.parse_args()
    c = json.loads(pathlib.Path(a.canvas).read_text(encoding="utf-8"))
    boards = c.get("boards", {})
    names = a.boards.split(",") if a.boards else list(c.get("order") or boards)
    if a.page_name:
        ids = {p["id"] for p in c.get("pages", []) if p.get("name") == a.page_name}
        first = (c.get("pages") or [{}])[0].get("id")
        names = [n for n in names if (boards.get(n, {}).get("page") or first) in ids]
    m = re.fullmatch(r"([\d.]+)\s*(in|mm|px|pt)?", a.bleed.strip())
    b_px = float(m.group(1)) * {"in": 96, "mm": 96 / 25.4, "px": 1, "pt": 4 / 3, None: 96}[m.group(2)]
    pages = []
    for n in names:
        if n not in boards:
            sys.exit(f"no board {n!r} in {a.canvas}")
        w, h = boards[n]["w"] - 2 * b_px, boards[n]["h"] - 2 * b_px
        if w <= 0 or h <= 0:
            sys.exit(f"{n}: frame {boards[n]['w']}x{boards[n]['h']} px is too small for {a.bleed} bleed")
        pages.append({"source": n, "width": f"{w / 96:.4g}in", "height": f"{h / 96:.4g}in"})
        print(f"{n}: trim {w / 96:.4g} x {h / 96:.4g} in" + (f" (frame includes {a.bleed} bleed)" if b_px else ""))
    out = pathlib.Path(a.out)
    out.write_text(json.dumps({"bleed": a.bleed, "pages": pages}, indent=2) + "\n", encoding="utf-8")
    print("wrote", out, "- move it beside the board files, or keep paths relative to it")


if __name__ == "__main__":
    main()

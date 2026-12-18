#!/usr/bin/env python3
"""Canary self-test: prove the whole pipeline still works against the current
Claude artifact renderer before running it on a real design.

  canary.py prepare --assets MAP.json --out DIR
      Fill the canary board with the URLs the assets got when uploaded to the
      canary canvas (MAP.json: {"stars.svg": "/_blob/<id>", ...}) and write
      DIR/project/Canary.dc.html and DIR/project/canvas.json, ready to publish.

  canary.py check BOARD.dc.html --canvas-json canvas.json --blobs DIR
                  [--contract X] [--type-release X] [--capture-sha X] [--runtime-sha X]
                  [--out DIR]
      BOARD and canvas.json as READ BACK from the canvas, DIR holding every
      /_blob/<id> the board uses as <id>.<ext>. Checks the board format and
      the renderer fingerprint against canary/expected.json, renders all four
      PDFs, preflights each, and compares with the expected results.
      Exit 0 = pipeline good (compatibility drift is reported but not fatal),
      exit 1 = something the skill relies on broke: do not run it on real work
      until that is understood.

  canary.py local [--out DIR]
      Offline: give the canary assets stand-in /_blob/ ids, prepare the board
      and run `check` on it with no canvas involved. Tests the pipeline only,
      not the round trip through the artifact renderer (the repo smoke test).

  canary.py check-export EXPORT.pdf
      Optional: the canary exported with the canvas's own Export PDF. Confirms
      the export still matches the known fingerprint, or reports that the
      canvas export changed (then re-check what this skill is still needed for).
"""
from __future__ import annotations
import argparse, datetime, json, pathlib, re, subprocess, sys

HERE = pathlib.Path(__file__).resolve().parent
CANARY = HERE.parent / "canary"
EXPECTED = json.loads((CANARY / "expected.json").read_text(encoding="utf-8"))

results = []


def report(level, msg):
    results.append((level, msg))
    print(f"{level:5} {msg}", flush=True)


def prepare(a):
    amap = json.loads(pathlib.Path(a.assets).read_text(encoding="utf-8"))
    src = (CANARY / "Canary.dc.html").read_text(encoding="utf-8")
    names = set(re.findall(r"__ASSET:([^_]+?)__", src))
    missing = names - set(amap)
    if missing:
        sys.exit(f"no uploaded URL for: {sorted(missing)}")
    for n in names:
        src = src.replace(f"__ASSET:{n}__", amap[n])
    out = pathlib.Path(a.out) / "project"
    out.mkdir(parents=True, exist_ok=True)
    (out / "Canary.dc.html").write_text(src, encoding="utf-8")
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    canvas = {"v": 3, "createdOnFiles": {"v": 1, "at": now}, "title": "prepress-pdf canary",
              "launch": {"view": "canvas"}, "pages": [],
              "boards": {"Canary.dc.html": {"x": 0, "y": 0, "w": 408, "h": 600, "title": "Canary, 4x6 with 0.125in bleed"}},
              "order": ["Canary.dc.html"], "notes": {}, "designSystems": []}
    (out / "canvas.json").write_text(json.dumps(canvas), encoding="utf-8")
    print("wrote", out / "Canary.dc.html", "and", out / "canvas.json")


def check(a):
    board = pathlib.Path(a.board).read_text(encoding="utf-8")
    exp = EXPECTED

    # 1. board format, as the renderer stores it today
    for m in exp["board_markers"]:
        report("PASS" if m in board else "FAIL", f"board format: has {m!r}")
    if "__ASSET:" in board:
        report("FAIL", "board still has __ASSET:...__ placeholders: publish the prepared file, not the template")
    if a.canvas_json:
        cj = json.loads(pathlib.Path(a.canvas_json).read_text(encoding="utf-8"))
        v = cj.get("v")
        report("PASS" if v == exp["compat"]["canvas_json_v"] else "FAIL", f"canvas.json version {v}")
        report("PASS" if "Canary.dc.html" in cj.get("boards", {}) else "FAIL", "canvas.json lists Canary.dc.html")

    # 2. every asset the board uses was fetched back
    ids = sorted(set(re.findall(r"/_blob/([0-9a-f]{16,64})", board)))
    blobs = pathlib.Path(a.blobs)
    have = [i for i in ids if list(blobs.glob(i + ".*")) or (blobs / i).exists()]
    report("PASS" if ids and len(have) == len(ids) else "FAIL", f"assets read back: {len(have)} of {len(ids)}")

    # 3. renderer fingerprint (drift is a warning: the run below decides)
    c = exp["compat"]
    for key, val in [("contract", a.contract), ("type_release", a.type_release),
                     ("capture_js_sha256", a.capture_sha), ("dc_runtime_js_sha256", a.runtime_sha)]:
        if val is None:
            report("INFO", f"{key}: not given, not compared")
        elif val == c[key]:
            report("PASS", f"{key} unchanged ({val[:16]})")
        else:
            report("DRIFT", f"{key} changed: recorded {c[key][:16]}, now {val[:16]}. Update the table in SKILL.md "
                            "and canary/expected.json once the run below passes")

    # 4. render all four PDFs
    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    pdf = out / "canary.pdf"
    r = subprocess.run([sys.executable, str(HERE / "render_pdf.py"), a.board, str(pdf), *exp["render"]["args"],
                        "--blobs", a.blobs], capture_output=True, text=True)
    log = r.stdout + r.stderr
    (out / "render.log").write_text(log, encoding="utf-8")
    report("PASS" if r.returncode == 0 else "FAIL", f"render_pdf.py exit {r.returncode} (log: {out / 'render.log'})")
    for pat in exp["render"]["stdout_must"]:
        report("PASS" if re.search(pat, log) else "FAIL", f"render: {pat}")
    for pat in exp["render"]["stdout_must_not"]:
        report("FAIL" if re.search(pat, log) else "PASS", f"render: no {pat}")

    # 5. preflight each file
    for name, spec in exp["files"].items():
        f = out / name
        if not f.exists():
            report("FAIL", f"{name}: not written"); continue
        p = subprocess.run([sys.executable, str(HERE / "preflight.py"), str(f), *spec["preflight"]],
                           capture_output=True, text=True)
        text = p.stdout
        (out / (name + ".preflight.txt")).write_text(text, encoding="utf-8")
        fails = len(re.findall(r"^FAIL", text, re.M))
        report("PASS" if fails == spec["fails"] else "FAIL", f"{name}: {fails} FAIL line(s), expected {spec['fails']}")
        for pat in spec["must"]:
            report("PASS" if re.search(pat, text) else "FAIL", f"{name}: {pat}")
        for pat in spec["must_not"]:
            report("FAIL" if re.search(pat, text) else "PASS", f"{name}: no {pat}")

    import pymupdf
    pymupdf.open(str(out / "canary-bleed.pdf"))[0].get_pixmap(dpi=100).save(str(out / "canary-proof.png"))
    bad = [m for l, m in results if l == "FAIL"]
    drift = [m for l, m in results if l == "DRIFT"]
    print()
    if bad:
        print(f"CANARY FAILED: {len(bad)} check(s). The pipeline no longer matches the artifact renderer; "
              "fix this before running the skill on real work.")
        sys.exit(1)
    print("CANARY PASSED" + (f" with {len(drift)} fingerprint change(s): update the compatibility records" if drift else "")
          + f". Proof: {out / 'canary-proof.png'}")


def local(a):
    import hashlib, shutil
    out = pathlib.Path(a.out); blobs = out / "blobs"; blobs.mkdir(parents=True, exist_ok=True)
    amap = {}
    for f in sorted((CANARY / "assets").iterdir()):
        bid = hashlib.sha256(f.read_bytes()).hexdigest()[:32]
        shutil.copy(f, blobs / (bid + f.suffix))
        amap[f.name] = f"/_blob/{bid}"
    (out / "assets.json").write_text(json.dumps(amap), encoding="utf-8")
    prepare(argparse.Namespace(assets=str(out / "assets.json"), out=str(out)))
    check(argparse.Namespace(board=str(out / "project/Canary.dc.html"), canvas_json=str(out / "project/canvas.json"),
                             blobs=str(blobs), contract=None, type_release=None, capture_sha=None, runtime_sha=None,
                             out=str(out / "run")))


def check_export(a):
    p = subprocess.run([sys.executable, str(HERE / "preflight.py"), a.pdf], capture_output=True, text=True)
    print(p.stdout)
    ok = all(re.search(pat, p.stdout) for pat in EXPECTED["canvas_export"]["must"])
    if ok:
        print("CANVAS EXPORT UNCHANGED: still a flattened picture of the page; the skill is needed as before.")
    else:
        print("CANVAS EXPORT CHANGED: it no longer matches the recorded fingerprint. Look at the report above "
              "(real fonts? vectors? bleed?) and update SKILL.md, preflight.py and canary/expected.json.")
    sys.exit(0 if ok else 2)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare"); p.add_argument("--assets", required=True); p.add_argument("--out", required=True)
    p.set_defaults(fn=prepare)
    c = sub.add_parser("check"); c.add_argument("board"); c.add_argument("--canvas-json"); c.add_argument("--blobs", required=True)
    c.add_argument("--contract"); c.add_argument("--type-release"); c.add_argument("--capture-sha"); c.add_argument("--runtime-sha")
    c.add_argument("--out", default="canary-out"); c.set_defaults(fn=check)
    l = sub.add_parser("local"); l.add_argument("--out", default="canary-local"); l.set_defaults(fn=local)
    e = sub.add_parser("check-export"); e.add_argument("pdf"); e.set_defaults(fn=check_export)
    a = ap.parse_args(); a.fn(a)


if __name__ == "__main__":
    main()

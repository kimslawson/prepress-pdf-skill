#!/usr/bin/env python3
"""Run the whole prepress pipeline in phases, stopping at the first one that fails.

  prepress.py INPUT.html OUT.pdf --width 8.5in --height 11in [--bleed 0.125in] [--curves]
              [--blobs DIR] [--skip-doctor] [--skip-canary] [render_pdf options...]
  prepress.py OUT.pdf --manifest pages.json [--curves] ...        (several pages, sizes may differ)
  prepress.py OUT.pdf --page a.html=8.5x11in --page b.html=4x6in [--bleed 0.125in] ...

Phases
  1. environment  doctor.py --quick: Python, packages, a working Chromium
  2. canary       canary.py local: the full pipeline on the bundled test card
                  (offline; checks the scripts and this machine's browser)
  3. render       render_pdf.py with the given options: every requested PDF
  4. preflight    preflight.py on each PDF, with trim and bleed filled in
  5. report       one summary table, also written to OUT-report.txt

Exit 0 when every phase ran and no preflight FAILed; 1 otherwise. A FAIL in
preflight is about the design (a low-res photo, a broken font), not the
pipeline, so the report still gets written.
"""
from __future__ import annotations

import argparse, pathlib, re, subprocess, sys, time

HERE = pathlib.Path(__file__).resolve().parent
PY = sys.executable


def phase(n, name):
    print(f"\n=== phase {n}: {name} ===", flush=True)
    return time.time()


def run(cmd, log=None):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    text = r.stdout + r.stderr
    if log:
        pathlib.Path(log).write_text(text, encoding="utf-8")
    return r.returncode, text


def to_in(v):
    n, u = float(re.match(r"[\d.]+", v).group()), re.sub(r"[\d.\s]", "", v) or "in"
    return n * {"in": 1, "px": 1 / 96, "pt": 1 / 72, "mm": 1 / 25.4, "cm": 1 / 2.54}[u]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("args", nargs="+", metavar="[INPUT] OUT")
    ap.add_argument("--width"); ap.add_argument("--height")
    ap.add_argument("--page", action="append"); ap.add_argument("--manifest")
    ap.add_argument("--bleed"); ap.add_argument("--curves", action="store_true"); ap.add_argument("--blobs")
    ap.add_argument("--skip-doctor", action="store_true"); ap.add_argument("--skip-canary", action="store_true")
    a, extra = ap.parse_known_args()
    multi = bool(a.page or a.manifest)
    if len(a.args) != (1 if multi else 2) or (not multi and not (a.width and a.height)):
        ap.error("INPUT OUT --width --height for one page, or OUT with --page/--manifest")
    out = pathlib.Path(a.args[-1]).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    logs = out.with_name(out.stem + "-logs"); logs.mkdir(exist_ok=True)
    summary = []

    if not a.skip_doctor:
        t = phase(1, "environment")
        rc, text = run([PY, str(HERE / "doctor.py"), "--quick"], logs / "doctor.txt")
        print(text.strip())
        if rc:
            sys.exit("STOPPED at phase 1: the environment is not ready (fixes above)")
        summary.append(("environment", "ok", f"{time.time() - t:.0f}s"))

    if not a.skip_canary:
        t = phase(2, "canary")
        rc, text = run([PY, str(HERE / "canary.py"), "local", "--out", str(logs / "canary")], logs / "canary.txt")
        print("\n".join(l for l in text.splitlines() if l.startswith(("FAIL", "DRIFT", "CANARY"))))
        if rc:
            sys.exit(f"STOPPED at phase 2: the canary failed; see {logs / 'canary.txt'}")
        summary.append(("canary", "passed", f"{time.time() - t:.0f}s"))

    t = phase(3, "render")
    if multi:
        cmd = [PY, str(HERE / "render_pdf.py"), str(out), *extra]
        for spec in a.page or []:
            cmd += ["--page", spec]
        if a.manifest:
            cmd += ["--manifest", a.manifest]
    else:
        cmd = [PY, str(HERE / "render_pdf.py"), a.args[0], str(out), "--width", a.width, "--height", a.height, *extra]
    if a.bleed: cmd += ["--bleed", a.bleed]
    if a.curves: cmd += ["--curves"]
    if a.blobs: cmd += ["--blobs", a.blobs]
    rc, text = run(cmd, logs / "render.txt")
    print(text.strip())
    if rc:
        sys.exit(f"STOPPED at phase 3: render failed; see {logs / 'render.txt'}")
    summary.append(("render", "ok", f"{time.time() - t:.0f}s"))

    t = phase(4, "preflight")
    trim = None if multi else f"{to_in(a.width):g}x{to_in(a.height):g}"
    files = [(out, 0.0)]
    if a.curves: files.append((out.with_name(out.stem + "-curves.pdf"), 0.0))
    if a.bleed or multi:
        b = to_in(a.bleed) if a.bleed else 0.0
        files.append((out.with_name(out.stem + "-bleed.pdf"), b))
        if a.curves: files.append((out.with_name(out.stem + "-bleed-curves.pdf"), b))
    any_fail = False
    for f, b in files:
        if not f.exists():
            if multi and "-bleed" in f.name:
                continue  # no page had bleed, so no bleed version was made
            summary.append((f.name, "MISSING", "")); any_fail = True; continue
        # multi-page: each page is checked against its own TrimBox
        args = ["--trim", trim, "--bleed", str(b)] if trim else []
        rc, text = run([PY, str(HERE / "preflight.py"), str(f), *args], logs / (f.stem + "-preflight.txt"))
        counts = {k: len(re.findall(rf"^{k}", text, re.M)) for k in ("FAIL", "WARN", "PASS")}
        any_fail |= counts["FAIL"] > 0
        summary.append((f.name, "FAIL" if counts["FAIL"] else "ok",
                        f"{counts['PASS']} pass, {counts['WARN']} warn, {counts['FAIL']} fail"))
        for line in text.splitlines():
            if line.startswith(("FAIL", "WARN")):
                print(f"  {f.name}: {line}")

    phase(5, "report")
    width = max(len(s[0]) for s in summary) + 2
    report = "\n".join(f"{n:<{width}}{s:<9}{d}" for n, s, d in summary)
    print(report)
    (out.with_name(out.stem + "-report.txt")).write_text(report + "\n", encoding="utf-8")
    print(f"\nlogs: {logs}")
    sys.exit(1 if any_fail else 0)


if __name__ == "__main__":
    main()

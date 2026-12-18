#!/usr/bin/env python3
"""Environment check for prepress-pdf: run it first on any machine.

  doctor.py            check everything, print OK / WARN / FAIL with fixes
  doctor.py --quick    skip the test render
  doctor.py --json     also print the versions as JSON (for the compatibility table)

Checks Python, the Python packages, that a Chromium can start, that a real
test render embeds fonts the way the pipeline expects (CID TrueType, not
Type 3), and that Google Fonts can be reached. Exit 1 if something the
pipeline needs is missing. Works the same on macOS, Windows and Linux.
"""
from __future__ import annotations

import asyncio, json, os, pathlib, platform, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
results, versions = [], {}


def say(level, msg, fix=None):
    results.append(level)
    print(f"{level:4}  {msg}")
    if fix and level != "OK":
        for line in fix.splitlines():
            print(f"      fix: {line}")


def setup_hint():
    if sys.platform == "darwin":
        return ("python3 -m venv .venv && source .venv/bin/activate\n"
                "pip install -r requirements.txt && python -m playwright install chromium\n"
                "(Homebrew Python refuses global pip installs; the venv avoids that.)")
    if sys.platform.startswith("win"):
        return ("py -m venv .venv ; .venv\\Scripts\\activate\n"
                "pip install -r requirements.txt ; python -m playwright install chromium")
    return ("python3 -m venv .venv && . .venv/bin/activate\n"
            "pip install -r requirements.txt && python -m playwright install --with-deps chromium")


def check_python():
    v = sys.version_info
    versions["python"] = platform.python_version()
    versions["os"] = f"{platform.system()} {platform.release()} ({platform.machine()})"
    print(f"      {versions['os']}, Python {versions['python']} at {sys.executable}")
    if v < (3, 9):
        say("FAIL", f"Python {versions['python']} is too old; 3.9 or newer is needed", setup_hint())
    else:
        say("OK", f"Python {versions['python']}")


def check_packages():
    from importlib.metadata import version, PackageNotFoundError
    need = [("playwright", "playwright"), ("pymupdf", "pymupdf"), ("fontTools", "fonttools"),
            ("brotli", "brotli"), ("PIL", "pillow")]
    ok = True
    for mod, dist in need:
        try:
            __import__(mod)
            versions[dist] = version(dist)
            say("OK", f"{dist} {versions[dist]}")
        except (ImportError, PackageNotFoundError):
            ok = False
            say("FAIL", f"{dist} is not installed", setup_hint())
    return ok


async def check_browser_and_render(quick):
    sys.path.insert(0, str(HERE))
    from render_pdf import launch_browser
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        try:
            b = await launch_browser(p)
        except SystemExit as e:
            say("FAIL", "no Chromium could be started", str(e))
            return
        versions["browser"] = b.version
        say("OK", f"Chromium {b.version} starts")
        if quick:
            await b.close(); return
        font = (HERE.parent / "canary" / "assets" / "CanaryBlock.woff2").resolve().as_uri()
        html = (f"<html><head><style>@font-face{{font-family:T;src:url({font}) format('woff2')}}"
                "@page{size:2in 1in;margin:0}body{margin:0}</style></head>"
                "<body><div style=\"font:64px T\">CANARY</div></body></html>")
        work = pathlib.Path(tempfile.mkdtemp())
        (work / "t.html").write_text(html, encoding="utf-8")
        pg = await b.new_page()
        await pg.goto((work / "t.html").as_uri())
        await pg.evaluate("document.fonts.ready")
        out = work / "t.pdf"
        await pg.pdf(path=str(out), width="2in", height="1in", print_background=True)
        await b.close()
    import pymupdf
    doc = pymupdf.open(str(out))
    fonts = doc[0].get_fonts(full=True)
    kinds = set()
    for xref, ext, ftype, base, *_ in fonts:
        dk = doc.xref_get_key(xref, "DescendantFonts")
        target = int(dk[1].strip("[]").split()[0]) if dk[0] == "array" else xref
        kinds.add(doc.xref_get_key(target, "Subtype")[1].lstrip("/"))
    versions["pdf_producer"] = (doc.metadata or {}).get("producer", "")
    if not fonts:
        say("FAIL", "test render has no fonts: the web font did not load (file access blocked?)")
    elif kinds == {"CIDFontType2"}:
        say("OK", f"test render embeds fonts as CID TrueType (producer {versions['pdf_producer']})")
    else:
        say("WARN", f"test render embedded fonts as {sorted(kinds)}, not CID TrueType: this browser's PDF "
                    "output differs from the tested one; run the canary before real work")


def check_network():
    import urllib.request
    try:
        urllib.request.urlopen("https://fonts.googleapis.com/css2?family=Montserrat:wght@800", timeout=10).read(100)
        say("OK", "Google Fonts reachable")
    except Exception as e:
        say("WARN", f"Google Fonts not reachable ({type(e).__name__}): designs that use them will render in fallback fonts",
            "check the network or proxy (HTTPS_PROXY is honoured), or self-host the fonts")


def main():
    quick = "--quick" in sys.argv
    print("prepress-pdf doctor")
    check_python()
    if check_packages():
        try:
            asyncio.run(check_browser_and_render(quick))
        except Exception as e:
            say("FAIL", f"browser test failed: {type(e).__name__}: {str(e).splitlines()[0][:200]}", setup_hint())
    check_network()
    if "--json" in sys.argv:
        print(json.dumps(versions, indent=2))
    bad = results.count("FAIL")
    print(f"\n{'READY' if not bad else 'NOT READY'}: {results.count('OK')} ok, {results.count('WARN')} warning(s), {bad} problem(s)")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Render an HTML page (or a Design canvas .dc.html artboard) to a print PDF
with headless Chrome: real vector text with embedded font subsets, images at
their native resolution, exact page size (bleed included if the page has it).

Usage, one page:
  render_pdf.py INPUT.html OUT.pdf --width 8.5in --height 11in [--bleed 0.125in]

Usage, several pages (sizes may differ), merged into one PDF in the order given:
  render_pdf.py OUT.pdf --page cover.html=8.5x11in --page card.dc.html=4x6in [--bleed 0.125in]
  render_pdf.py OUT.pdf --manifest pages.json
      pages.json: {"bleed": "0.125in",
                   "pages": [{"source": "cover.html", "width": "8.5in", "height": "11in"},
                             {"source": "card.dc.html", "width": "4in", "height": "6in", "bleed": "0"}]}
      Sources are relative to the manifest. A page's "bleed" overrides the
      document's. Sizes are always the TRIM size; each source must be built at
      trim + 2 x its bleed. A source taller than its page flows onto more pages
      of the same size.
      [--blobs DIR]   folder holding /_blob/<id> assets saved as <id>.<ext>
      [--wait-ms N]   extra settle time after fonts and images report ready
      [--bleed L]     --width/--height are then the TRIM size; the page is
                      rendered at trim + 2 x bleed (the HTML must be built at
                      that size) and two PDFs are written:
                        OUT-bleed.pdf  full page, with TrimBox and BleedBox
                        OUT.pdf        cropped to the trim size
                      Without --bleed, --width/--height are the page size and
                      OUT.pdf is the only render.
      [--curves]      also write a "-curves" copy of each PDF: every glyph
                      converted to vector outlines, no fonts left
      [--keep-transparency]  skip flattening (see below)
      [--ppi N]       minimum resolution for flattened regions, default 300; rounded
                      up to a whole multiple of 96 (300 gives 384) so edges stay crisp

Transparent gradients (fades) are flattened by default: each is captured with
what lies beneath it at --ppi and replaced by an opaque image. Left alone,
Chrome writes them as PDF luminosity soft masks, which Affinity, pdf.js and
some RIPs render as solid boxes or magenta.

Notes
- A .dc.html file is unwrapped: the <x-dc> content and its <helmet> styles are
  kept, the DC runtime script is dropped. Template holes ({{...}}) cannot be
  filled outside the runtime, so the script stops if it finds any.
- Network (Google Fonts) goes through HTTPS_PROXY when set.
"""
from __future__ import annotations
import argparse, asyncio, json, math, os, pathlib, re, sys, tempfile

EXPAND_JS = r"""
(svgs) => {
  // Chrome's PDF backend rasterizes repeating backgrounds (CSS background-image
  // and SVG <pattern>) at 72 dpi. Replace each repeating SVG background with an
  // inline SVG holding one copy of the tile per repeat: pure vector output.
  let count = 0;
  for (const el of document.querySelectorAll('*')) {
    const cs = getComputedStyle(el);
    const m = cs.backgroundImage.match(/^url\("?(file:[^")]+\.svg)"?\)$/);
    if (!m || !svgs[m[1]] || cs.backgroundRepeat.startsWith('no-repeat')) continue;
    const doc = new DOMParser().parseFromString(svgs[m[1]], 'image/svg+xml').documentElement;
    const vb = (doc.getAttribute('viewBox') || `0 0 ${parseFloat(doc.getAttribute('width'))} ${parseFloat(doc.getAttribute('height'))}`).split(/[\s,]+/).map(Number);
    let [tw, th] = cs.backgroundSize.split(' ').map(parseFloat);
    if (!tw) { tw = parseFloat(doc.getAttribute('width')) || vb[2]; }
    if (!th) { th = tw * vb[3] / vb[2]; }
    const [px, py] = cs.backgroundPosition.split(' ').map(v => v.endsWith('px') ? parseFloat(v) : 0);
    const W = el.clientWidth, H = el.clientHeight;
    const x0 = ((px % tw) + tw) % tw - tw, y0 = ((py % th) + th) % th - th;
    const NS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('width', W); svg.setAttribute('height', H); svg.setAttribute('aria-hidden', 'true');
    svg.style.cssText = 'position:absolute;left:0;top:0;z-index:-1;pointer-events:none;overflow:hidden';
    const inner = doc.innerHTML;
    let tiles = '';
    for (let y = y0; y < H; y += th) for (let x = x0; x < W; x += tw)
      tiles += `<g transform="translate(${x} ${y}) scale(${tw / vb[2]} ${th / vb[3]}) translate(${-vb[0]} ${-vb[1]})">${inner}</g>`;
    svg.innerHTML = tiles;
    if (cs.position === 'static') el.style.position = 'relative';
    el.style.isolation = 'isolate';
    el.style.backgroundImage = 'none';
    el.insertBefore(svg, el.firstChild);
    count++;
  }
  return count;
}
"""

FLATTEN_FIND_JS = r"""
() => {
  // Elements whose background is a gradient with transparent stops. Chrome
  // writes these as luminosity soft masks, which Affinity, pdf.js and some RIPs
  // render wrong (solid boxes, magenta). Each one is captured together with
  // whatever is painted beneath it and replaced by a plain opaque image.
  const alphaStop = s => /transparent/.test(s) ||
    [...s.matchAll(/rgba?\([^)]*?[,\/]\s*([\d.]+)\s*\)/g)].some(m => parseFloat(m[1]) < 1);
  const all = [...document.body.querySelectorAll('*')];
  const out = [];
  all.forEach((el, i) => {
    const bg = getComputedStyle(el).backgroundImage;
    if (!/gradient\(/.test(bg) || !alphaStop(bg)) return;
    let r = el.getBoundingClientRect();
    let x0 = r.left, y0 = r.top, x1 = r.right, y1 = r.bottom;
    // merge earlier images it overlaps, so the photo is captured whole (no seam)
    const merged = [], srcPpi = [];
    for (const img of all.slice(0, i)) {
      if (img.tagName !== 'IMG') continue;
      const q = img.getBoundingClientRect();
      if (q.right <= x0 || q.left >= x1 || q.bottom <= y0 || q.top >= y1) continue;
      x0 = Math.min(x0, q.left); y0 = Math.min(y0, q.top); x1 = Math.max(x1, q.right); y1 = Math.max(y1, q.bottom);
      merged.push(all.indexOf(img));
      srcPpi.push(Math.round(Math.min(img.naturalWidth / (q.width / 96), img.naturalHeight / (q.height / 96))));
    }
    // whole CSS pixels only: with a whole-number device scale the capture then
    // starts and ends on device pixels, so its edges never blend with what is beside it
    x0 = Math.ceil(x0); y0 = Math.ceil(y0); x1 = Math.floor(x1); y1 = Math.floor(y1);
    out.push({ i, merged, srcPpi, rect: { x: x0 + scrollX, y: y0 + scrollY, width: x1 - x0, height: y1 - y0 } });
  });
  return out;
}
"""

FLATTEN_HIDE_JS = r"""
(t) => {
  // hide everything painted after the target (later in document order),
  // except its ancestors, so the capture holds only the target and what is beneath
  const all = [...document.body.querySelectorAll('*')];
  const el = all[t.i];
  window.__hidden = [];
  all.slice(t.i + 1).forEach(e => {
    if (e.contains(el)) return;
    window.__hidden.push([e, e.style.visibility]);
    e.style.visibility = 'hidden';
  });
}
"""

FLATTEN_REPLACE_JS = r"""
([t, src]) => {
  for (const [e, v] of window.__hidden) e.style.visibility = v;
  const all = [...document.body.querySelectorAll('*')];
  const el = all[t.i];
  const op = el.offsetParent || document.body;
  const o = op.getBoundingClientRect();
  const img = document.createElement('img');
  img.src = src; img.alt = '';
  img.style.cssText = `position:absolute;display:block;margin:0;left:${t.rect.x - scrollX - o.left - op.clientLeft}px;top:${t.rect.y - scrollY - o.top - op.clientTop}px;width:${t.rect.width}px;height:${t.rect.height}px`;
  el.after(img);
  el.style.backgroundImage = 'none';
  el.style.background = 'none';
  t.merged.forEach(k => { all[k].style.visibility = 'hidden'; });
  return new Promise(r => img.complete ? r() : (img.onload = r));
}
"""


def unwrap_dc(src: str) -> str:
    m = re.search(r"<x-dc>(.*)</x-dc>", src, re.S)
    if not m:
        return src  # plain HTML
    body = m.group(1)
    helmet = ""
    hm = re.search(r"<helmet>(.*?)</helmet>", body, re.S)
    if hm:
        helmet = hm.group(1)
        body = body.replace(hm.group(0), "")
    if "{{" in body:
        holes = sorted(set(re.findall(r"\{\{\s*([^}]+?)\s*\}\}", body)))
        sys.exit(f"Template holes found, render them first: {holes[:10]}")
    lang = re.search(r'<html[^>]*lang="([^"]+)"', src)
    title = re.search(r"<title>(.*?)</title>", src, re.S)
    return (f'<!doctype html><html lang="{lang.group(1) if lang else "en"}"><head><meta charset="utf-8">'
            f'<title>{title.group(1) if title else "print"}</title>{helmet}</head><body>{body}</body></html>')


def localize_google_fonts(html: str, work: pathlib.Path) -> str:
    """Swap Google Fonts <link>s for local static TTFs.

    Browsers are served variable woff2 files, which Chrome's PDF backend embeds
    as Type 3 fonts (bad for prepress). Asked without a browser User-Agent, the
    css2 API returns one static TrueType file per weight instead, which Chrome
    embeds as proper CID TrueType subsets.
    """
    import urllib.request
    links = re.findall(r'<link[^>]+href="(https://fonts\.googleapis\.com/css2?[^"]+)"[^>]*>', html)
    for href in links:
        url = href.replace("&amp;", "&")
        css = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "curl/8"})).read().decode()
        def fetch(m):
            u = m.group(1); dest = work / u.rsplit("/", 1)[-1]
            if not dest.exists():
                dest.write_bytes(urllib.request.urlopen(u).read())
            return f"url({dest.as_uri()})"
        css = re.sub(r"url\((https://fonts\.gstatic\.com/[^)]+)\)", fetch, css)
        html = re.sub(r'<link[^>]+href="' + re.escape(href) + r'"[^>]*>', "<style>" + css + "</style>", html)
        print("localized Google Fonts:", sorted(set(re.findall(r"font-family: '([^']+)'", css))))
    html = re.sub(r'<link[^>]+fonts\.(googleapis|gstatic)\.com[^>]*>', "", html)  # preconnects
    return html


def resolve_blobs(html: str, blob_dir: pathlib.Path | None) -> str:
    ids = sorted(set(re.findall(r"/_blob/([0-9a-f]{16,64})", html)))
    if not ids:
        return html
    if not blob_dir:
        sys.exit(f"Page uses {len(ids)} /_blob/ assets; pass --blobs DIR with <id>.<ext> files")
    missing = []
    for i in ids:
        hits = list(blob_dir.glob(i + ".*")) + ([blob_dir / i] if (blob_dir / i).exists() else [])
        if not hits:
            missing.append(i); continue
        html = html.replace(f"/_blob/{i}", hits[0].resolve().as_uri())
    if missing:
        sys.exit(f"Missing assets for blob ids: {missing}")
    return html


def to_pt(v: str) -> float:
    return css_px(v) * 0.75


def set_print_boxes(path: pathlib.Path, bleed_pt: float):
    """Mark trim and bleed on a full-bleed PDF: BleedBox = page, TrimBox = page inset by the bleed."""
    import pymupdf
    doc = pymupdf.open(path)
    for pg in doc:
        r = pg.mediabox
        pg.set_bleedbox(r)
        pg.set_trimbox(pymupdf.Rect(r.x0 + bleed_pt, r.y0 + bleed_pt, r.x1 - bleed_pt, r.y1 - bleed_pt))
    tmp = path.with_suffix(".tmp.pdf"); doc.save(tmp, garbage=1, deflate=True); doc.close(); tmp.replace(path)


def set_page_boxes(path: pathlib.Path, bleeds_pt: list):
    """Per page: BleedBox = page, TrimBox = page inset by that page's bleed (0 = no boxes)."""
    import pymupdf
    doc = pymupdf.open(path)
    for pg, b in zip(doc, bleeds_pt):
        if b > 0:
            r = pg.mediabox
            pg.set_bleedbox(r)
            pg.set_trimbox(pymupdf.Rect(r.x0 + b, r.y0 + b, r.x1 - b, r.y1 - b))
    tmp = path.with_suffix(".tmp.pdf"); doc.save(tmp, garbage=1, deflate=True); doc.close(); tmp.replace(path)


def trim_copy(src: pathlib.Path, dst: pathlib.Path, bleed_pt: float = None):
    """Write dst: src with every page cropped to its own TrimBox (its bleed cut off).
    Pages with no TrimBox are copied as they are. bleed_pt is accepted for old callers."""
    import pymupdf
    doc = pymupdf.open(src)
    for pg in doc:
        r, t = pg.mediabox, pg.trimbox
        bx, by = (r.width - t.width) / 2, (r.height - t.height) / 2
        if bx > 0.01 or by > 0.01:  # bleed is the same on opposite sides, so crop symmetrically
            pg.set_mediabox(pymupdf.Rect(r.x0 + bx, r.y0 + by, r.x1 - bx, r.y1 - by))
    doc.save(dst, garbage=3, deflate=True)
    n = pathlib.Path(str(src) + ".notes")
    if n.exists():
        pathlib.Path(str(dst) + ".notes").write_text(n.read_text(encoding="utf-8"))


def css_px(v: str) -> float:
    n, u = float(re.match(r"[\d.]+", v).group()), re.sub(r"[\d.\s]", "", v) or "px"
    return n * {"in": 96, "px": 1, "pt": 4 / 3, "mm": 96 / 25.4, "cm": 96 / 2.54}[u]


NOTES: list[str] = []  # facts preflight cannot see in the PDF; written to OUT.pdf.notes


BROWSER_HELP = """No Chromium-based browser could be started. Any one of these works:
  python -m playwright install chromium        (recommended: same browser on every OS)
  or install Google Chrome (macOS, Windows, Linux) or use Microsoft Edge (Windows)
  or set PREPRESS_BROWSER to the path of a Chrome or Chromium executable.
Run scripts/doctor.py for a full environment check."""


async def launch_browser(p):
    """Start a Chromium the same way on macOS, Windows and Linux, and say which one.

    Order: $PREPRESS_BROWSER, Playwright's own Chromium (identical everywhere),
    installed Google Chrome, Microsoft Edge, then common Linux paths."""
    args = ["--no-sandbox", "--allow-file-access-from-files", "--font-render-hinting=none"]
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    if proxy:
        args.append(f"--proxy-server={proxy}")
    tries = []
    if os.environ.get("PREPRESS_BROWSER"):
        tries.append(("PREPRESS_BROWSER", {"executable_path": os.environ["PREPRESS_BROWSER"]}))
    tries += [("Playwright Chromium", {}), ("Google Chrome", {"channel": "chrome"}), ("Microsoft Edge", {"channel": "msedge"})]
    tries += [(path, {"executable_path": path}) for path in
              ("/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser") if os.path.exists(path)]
    errors = []
    for name, kw in tries:
        try:
            b = await p.chromium.launch(args=args, **kw)
            print(f"browser: {name} {b.version}")
            return b
        except Exception as e:
            errors.append(f"{name}: {str(e).splitlines()[0][:120]}")
    sys.exit(BROWSER_HELP + "\n\nTried:\n  " + "\n  ".join(errors))


async def flatten_transparency(pg, ppi: int):
    """Replace transparent-gradient layers with opaque images captured at `ppi`."""
    import base64, io
    from PIL import Image
    targets = await pg.evaluate(FLATTEN_FIND_JS)
    for t in targets:
        await pg.evaluate(FLATTEN_HIDE_JS, t)
        png = await pg.screenshot(clip=t["rect"], full_page=True, animations="disabled")
        im = Image.open(io.BytesIO(png)).convert("RGB")
        buf = io.BytesIO(); im.save(buf, "JPEG", quality=92, subsampling=0, dpi=(ppi, ppi))
        src = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
        await pg.evaluate(FLATTEN_REPLACE_JS, [t, src])
        r = t["rect"]
        print(f"flattened a transparent gradient: {r['width']:.0f}x{r['height']:.0f} px region -> {im.width}x{im.height} px image at {ppi} ppi"
              + (f" (merged with {len(t['merged'])} photo)" if t["merged"] else ""))
        for sp in t.get("srcPpi", []):
            if sp < ppi * 0.95:
                msg = (f"a photo merged into a flattened region is only {sp} ppi at its printed size; "
                       f"its image is upsampled to {ppi} ppi but has no more detail than before")
                NOTES.append(msg)
                print("  NOTE:", msg)
    return len(targets)


async def render(html_path: pathlib.Path, out: pathlib.Path, w: str, h: str, wait_ms: int, svgs: dict,
                 flatten: bool = True, ppi: int = 300):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await launch_browser(p)
        # Device scale for flattened captures: a WHOLE number (ceil(ppi/96), so 300 asks
        # for 4x = 384 ppi). A fractional scale puts element edges on half device pixels,
        # which leaves a faint gray line along the edges of every flattened image.
        dsf = max(1, math.ceil(ppi / 96))
        pg = await b.new_page(viewport={"width": int(css_px(w)) + 1, "height": int(css_px(h)) + 1},
                              device_scale_factor=dsf)
        msgs = []
        pg.on("console", lambda m: msgs.append(m.text))
        pg.on("requestfailed", lambda r: msgs.append(f"FAILED {r.url} {r.failure}"))
        await pg.goto(html_path.as_uri(), wait_until="networkidle")
        await pg.evaluate("document.fonts.ready")
        await pg.evaluate("""Promise.all([...document.images].map(i => i.complete ? 0 : new Promise(r => { i.onload = i.onerror = r; })))""")
        n = await pg.evaluate(EXPAND_JS, svgs)
        if n:
            print(f"expanded {n} repeating SVG background(s) into vector tiles")
        if flatten:
            await flatten_transparency(pg, dsf * 96)
        await pg.wait_for_timeout(wait_ms)
        loaded = await pg.evaluate("[...document.fonts].filter(f => f.status === 'loaded').map(f => f.family + ' ' + f.weight)")
        broken = await pg.evaluate("[...document.images].filter(i => !i.naturalWidth).map(i => i.src.slice(-60))")
        await pg.pdf(path=str(out), width=w, height=h, print_background=True,
                     margin={"top": "0", "right": "0", "bottom": "0", "left": "0"}, prefer_css_page_size=False)
        await b.close()
    print("fonts loaded:", sorted(set(loaded)))
    if broken:
        print("BROKEN IMAGES:", broken)
    for m in msgs:
        print("browser:", m)


def parse_size(spec: str):
    """'8.5x11in', '8.5inx11in', '216x279mm', '816x1056px' -> ('8.5in', '11in')."""
    m = re.fullmatch(r"\s*([\d.]+)\s*([a-z]*)\s*x\s*([\d.]+)\s*([a-z]*)\s*", spec.lower())
    if not m:
        sys.exit(f"cannot read page size {spec!r}: use e.g. 8.5x11in or 216x279mm")
    w, wu, h, hu = m.groups()
    unit = hu or wu or "in"
    return f"{w}{wu or unit}", f"{h}{unit}"


def render_one(source: pathlib.Path, out: pathlib.Path, width: str, height: str, a) -> list:
    """Render one source at one page size (bleed included). Returns its render notes."""
    NOTES.clear()
    src = source.read_text(encoding="utf-8")
    work = pathlib.Path(tempfile.mkdtemp())
    html = resolve_blobs(unwrap_dc(src), pathlib.Path(a.blobs) if a.blobs else None)
    html = localize_google_fonts(html, work)
    page_css = f"<style>@page{{size:{width} {height};margin:0}}html,body{{margin:0;padding:0}}</style>"
    src_dir = source.resolve().parent
    base = f'<base href="{src_dir.as_uri()}/">'  # keep relative asset paths working
    html = re.sub(r"<head[^>]*>", lambda m: m.group(0) + base, html, count=1) if "<head" in html else base + html
    html = html.replace("</head>", page_css + "</head>", 1)
    tmp = work / "page.html"
    tmp.write_text(html, encoding="utf-8")
    # SVG files the page may tile as backgrounds: anything next to the input or in --blobs
    roots = [src_dir] + ([pathlib.Path(a.blobs).resolve()] if a.blobs else [])
    svgs = {f.resolve().as_uri(): f.read_text(encoding="utf-8") for r in roots for f in r.rglob("*.svg")}
    # ...plus every .svg the page names by a relative path, wherever it lives (e.g. ../shared/bg.svg)
    for ref in re.findall(r"""(?:url\(\s*["']?|src=["'])([^"')\s]+\.svg)""", html):
        if ref.startswith(("file:", "http:", "https:", "data:")):
            continue
        f = (src_dir / ref).resolve()
        if f.is_file():
            svgs[f.as_uri()] = f.read_text(encoding="utf-8")
    asyncio.run(render(tmp, out, width, height, a.wait_ms, svgs, flatten=not a.keep_transparency, ppi=a.ppi))
    return list(NOTES)


def page_list(a):
    """[(source, trim_w, trim_h, bleed)] from the one-page flags, --page or --manifest."""
    if a.manifest:
        mpath = pathlib.Path(a.manifest)
        m = json.loads(mpath.read_text(encoding="utf-8"))
        doc_bleed = m.get("bleed") or a.bleed or "0in"
        return [((mpath.parent / pg["source"]), pg["width"], pg["height"], str(pg.get("bleed", doc_bleed)))
                for pg in m["pages"]]
    if a.page:
        out = []
        for spec in a.page:
            if "=" not in spec:
                sys.exit(f"--page needs SOURCE=SIZE, got {spec!r}")
            src, size = spec.rsplit("=", 1)
            out.append((pathlib.Path(src),) + parse_size(size) + (a.bleed or "0in",))
        return out
    if not (a.width and a.height):
        sys.exit("give --width and --height (one page), or --page / --manifest (several pages)")
    return [(pathlib.Path(a.args[0]), a.width, a.height, a.bleed or "0in")]


def main():
    ap = argparse.ArgumentParser(description="Render HTML or .dc.html pages to a print PDF. See the module docstring.")
    ap.add_argument("args", nargs="+", metavar="[INPUT] OUT", help="INPUT OUT for one page; just OUT with --page or --manifest")
    ap.add_argument("--width"); ap.add_argument("--height")
    ap.add_argument("--page", action="append", help="SOURCE=SIZE, e.g. card.html=4x6in; repeat for each page, in order")
    ap.add_argument("--manifest", help="JSON page list (see the module docstring)")
    ap.add_argument("--blobs"); ap.add_argument("--wait-ms", type=int, default=500)
    ap.add_argument("--curves", action="store_true", help="also write a -curves copy of each PDF, text as outlines")
    ap.add_argument("--bleed", help="bleed per side, e.g. 0.125in or 3mm; page sizes are then the trim size")
    ap.add_argument("--keep-transparency", action="store_true",
                    help="do not flatten transparent gradients into images (they become PDF soft masks)")
    ap.add_argument("--ppi", type=int, default=300, help="minimum ppi for flattened regions (default 300, rounded up to a multiple of 96)")
    a = ap.parse_args()
    multi = bool(a.page or a.manifest)
    if len(a.args) != (1 if multi else 2):
        ap.error("expected OUT with --page/--manifest, or INPUT OUT for one page")
    out = pathlib.Path(a.args[-1]).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    pages = page_list(a)

    import pymupdf
    work = pathlib.Path(tempfile.mkdtemp())
    merged, bleeds_pt, all_notes = pymupdf.open(), [], []
    for n, (src, tw, th, bleed) in enumerate(pages, 1):
        b_in = css_px(bleed) / 96 if bleed and float(re.match(r"[\d.]+", bleed).group()) else 0.0
        w = f"{css_px(tw) / 96 + 2 * b_in:.4f}in"
        h = f"{css_px(th) / 96 + 2 * b_in:.4f}in"
        part = work / f"p{n}.pdf"
        label = f"page {n} ({src.name}, {tw} x {th}" + (f" + {bleed} bleed" if b_in else "") + ")"
        print(label + (f": rendering at {w} x {h}" if b_in else ""))
        notes = render_one(src, part, w, h, a)
        all_notes += [(f"{label.split(' (')[0]}: " if len(pages) > 1 else "") + x for x in notes]
        doc = pymupdf.open(part)
        if doc.page_count > 1:
            print(f"  flowed onto {doc.page_count} pages of that size")
        merged.insert_pdf(doc)
        bleeds_pt += [b_in * 72] * doc.page_count
    has_bleed = any(b > 0 for b in bleeds_pt)
    render_to = out.with_name(out.stem + "-bleed" + out.suffix) if has_bleed else out
    merged.save(render_to, garbage=3, deflate=True)
    if has_bleed:
        set_page_boxes(render_to, bleeds_pt)
    print(f"wrote {render_to} ({len(bleeds_pt)} page{'s' if len(bleeds_pt) != 1 else ''})")
    notes = pathlib.Path(str(render_to) + ".notes")
    if all_notes:
        notes.write_text("\n".join(all_notes) + "\n", encoding="utf-8")
        print("render notes for preflight:", notes)
    elif notes.exists():
        notes.unlink()
    curves = lambda p: p.with_name(p.stem + "-curves" + p.suffix)
    if a.curves:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from outline_pdf import outline
        outline(str(render_to), str(curves(render_to)))
    if has_bleed:
        for full, trimmed in [(render_to, out)] + ([(curves(render_to), curves(out))] if a.curves else []):
            trim_copy(full, trimmed)
            print(f"wrote {trimmed} (each page cropped to its trim)")


if __name__ == "__main__":
    main()

---
name: prepress-pdf
description: Final prepress pass that turns an HTML page or Design canvas artboard into a print-ready PDF (real embedded fonts, vector art, exact trim plus bleed), with an optional text-to-curves copy that needs no fonts, plus a preflight report. Use when a print piece is headed to a printer or a design app, or an exported PDF looks flattened, soft or has font problems.
---

# Prepress PDF

The Design canvas's own Export PDF flattens the whole page into one JPEG
(288 ppi) with an invisible "Glyphless" text layer: no real fonts, no vectors,
no control. This skill renders the same source with headless Chrome under
settings chosen for print, then checks the result the way a print shop's
preflight would.

## From a Claude artifact to press-ready

This is the main use: someone designed a flyer, poster or card as a Claude
artifact and now needs a file a print shop will accept. The artifact's source
is HTML, so it can be re-rendered for print instead of exported.

1. **Find the board.** For a Design canvas, `list_files` on the artifact and
   pick the `project/<board>.dc.html` to print (the one the user means, or
   the only one). For a hand-built HTML artifact, `read_artifact` gives the
   page itself. Several boards to print as one document (a card front and
   back, a program, mixed sizes): see Multi-page documents.
2. **Fetch its assets.** Every `/_blob/<id>` the board uses (photos, logos,
   SVGs, uploaded fonts): save each as `blobs/<id>.<ext>` with the artifact
   tools (`read_asset`, or `read_file` with `paths`), or use local copies if
   you uploaded them in this session.
3. **Add bleed in the artifact** if the board has none: a separate print
   board, so the screen version stays as it is (step 2 of the Workflow).
4. **Render, preflight, deliver** as in the Workflow below. Typical call:
   `render_pdf.py Print.dc.html flyer.pdf --width 8.5in --height 11in --bleed 0.125in --curves --blobs blobs`.
5. **Tell the user why** in one line when they used Export PDF first: that
   export is a picture of the page, these files are real print files.

## Self-test first: the canary

Before the first real job in a session, prove the pipeline still works
against the artifact renderer as it is today. `canary/` holds a 4 x 6 in
postcard board built to hit every known trap (Google variable font, Nanum
Gothic, an uploaded font, a repeating SVG background, a transparent fade over
a low-resolution photo, a blurred glow) and `canary/expected.json` holds what
each of the four PDFs must and must not show, plus the recorded fingerprint.

1. **Find or make the canary canvas.** `list_artifacts` with query
   `prepress-pdf canary`; reuse the user's own one. None: `create_from_type`
   with the Design type and title `prepress-pdf canary` (it stays private).
   Note `type.current` from that result: it is the type release.
2. **Upload the assets** in `canary/assets/` with `upload_asset`; write their
   urls to `assets.json` as `{"stars.svg": "/_blob/<id>", ...}`.
3. **Prepare and publish:** `canary.py prepare --assets assets.json --out pub`,
   then `publish_files` with `pub/project/canvas.json` and
   `pub/project/Canary.dc.html` (`list_files` first if the canvas has files).
4. **Read it back like a real job:** `read_file` with `paths` for both
   project files; `list_files` for the sha256 of `artifact-type/capture.js`
   and `artifact-type/dc-runtime.js`; `get_artifact` for `contract`;
   `list_assets`, then `read_asset` each into `blobs/<id>.<ext>`. Images and
   fonts come back as saved files: copy them. Text assets (SVG) come back as
   text: write them out (the C2PA `<metadata>` block the server adds can be
   left out, it does not draw); for the canary's own SVG, its original in
   `canary/assets/` is the same drawing.
5. **Check:** `canary.py check Canary.dc.html --canvas-json canvas.json
   --blobs blobs --contract X --type-release X --capture-sha X --runtime-sha X`.
   - `CANARY PASSED`: go ahead with the real design.
   - `PASSED with fingerprint change(s)`: the renderer changed but the
     pipeline still works. Go ahead, then update the table below and
     `canary/expected.json` (move the old values into `compat.history`).
   - `CANARY FAILED`: stop. Tell the user what broke before touching their
     design; fix the scripts (or the expectations, if the renderer now does
     something better) and re-run.
6. **Optional, needs the user:** ask them to Export PDF the canary board from
   the canvas and attach it; `canary.py check-export` says whether the
   canvas export still matches the recorded fingerprint. If it changed, the
   canvas export may have improved: re-check what this skill still adds.

Skip the canary only when it already passed in this session. Offline (no
canvas), `canary.py local` runs the same checks on the bundled assets; it
tests the scripts, not the renderer.

## Artifact renderer compatibility (keep this current)

This skill reads files written by Claude's artifact renderer and works around
how that renderer exports, so it depends on details that will change. Last
checked **2026-12-03** (canary passed) against:

| part | detected version | how to read it |
|---|---|---|
| Design canvas type | slug `bcd2878f-a88d-4094-a616-8e39d8a5fd8a`, release `1796322467-5ee0` (was `1796314028-47fe` earlier the same day) | `create_from_type` result: `type.current` |
| Runtime contract | `0.2.47` (server preferred `0.2.100`) | `get_artifact` or a publish result: `contract` |
| Board format | `.dc.html` (one `<x-dc>` root, `<helmet>` styles, `<script data-dc-script>`), index `project/canvas.json` v3, assets at `/_blob/<id>` | the type's `artifact-type/reference/format.md` |
| Type files the export uses | `artifact-type/capture.js` sha256 `a8ff8367…`, `dc-runtime.js` `526b268a…` (full values in `canary/expected.json`) | `list_files` on any canvas: `sha256` |
| Uploads | SVG uploads get a C2PA Content Credentials `<metadata>` block added (8 KB for a 300-byte SVG); images and fonts are stored unchanged | `list_assets`: `sha256` vs `source_sha256` |
| Canvas Export PDF | PDF 1.7, Producer and Creator empty, XMP title = board title, tagged; one RGB JPEG over the whole page at 3x CSS px (288 ppi); invisible "Glyphless" CID TrueType text layer; page = board frame, no bleed added | `preflight.py` on an exported PDF says "Design canvas Export PDF" when it sees this |
| This skill's renderer | Playwright Chromium 158.0.8127.88 (PDF producer `Skia/PDF m158`), Playwright 1.63.0, PyMuPDF 2.2 (MuPDF 1.28.6), fontTools 4.67.0, Pillow 13.0; also tested on Python 3.9.25 | `doctor.py --json` |

**When to re-check:** any time one of the values above reads differently, a
canvas Export PDF stops matching the fingerprint, `render_pdf.py` cannot
unwrap a board, or a user reports a new export problem.

**How to re-check:** run the canary (above), including its optional export
step, and the repo's `tools/smoke-test.sh`.
4. Update the table above (versions, date, fingerprint), the Known traps
   below, and the README. If the canvas export ever starts embedding real
   fonts or vectors, say so here: parts of this skill may become optional.

Deliverables, up to four PDFs plus a report:
1. **Vector PDF**: live text with embedded font subsets (CID TrueType), vector
   shapes, images at their native pixels.
2. **Curves PDF** (optional, `--curves`): the same page with every glyph
   turned into filled vector paths and no fonts left. Nothing can be
   substituted, whatever is installed. Make it when the file will be opened in
   a design app (Affinity, Illustrator), when the printer asks for "outlined
   fonts" or "text to curves", or when the user wants zero font dependence.
3. **Trim and bleed** (`--bleed`): each of the above comes as a trimmed
   page (finished size, for screens, office printing and shops that add their
   own bleed) and a bleed page (trim + bleed on every side, with TrimBox and
   BleedBox set, for printers who trim). With both options that is four files.
4. **Preflight report**: page size vs trim/bleed, fonts, image resolution,
   rasterized regions, glyph-baseline bugs, RGB note.

## Phase 0: environment (always first)

Everything runs wherever Claude runs (its own workspace), never on the user's
computer unless they ask for that. The scripts are pure Python plus Chromium:
no Poppler, Ghostscript or other command-line tools, so the same commands work
on macOS, Windows and Linux.

```
python3 scripts/doctor.py
```

It checks Python (3.9+), the packages, that a Chromium starts, that a test
render embeds fonts as CID TrueType, and that Google Fonts is reachable, and
prints the fix for anything missing. In Claude's workspace the usual fix is:

```
pip install --break-system-packages -q playwright pymupdf fonttools brotli pillow
python3 -m playwright install chromium
```

On a user's own machine, use a virtual environment (Homebrew Python refuses
global installs): `python3 -m venv .venv`, activate it, then
`pip install -r requirements.txt` and `python -m playwright install chromium`.
Do not continue past a FAIL from the doctor.

Scripts live in `scripts/` next to this file:

| script | does |
|---|---|
| `prepress.py IN.html OUT.pdf --width 8.5in --height 11in [--bleed 0.125in] [--curves] [--blobs DIR]` | the whole job in phases: environment, canary (offline), render, preflight, report; stops at the first failed phase. Also takes `OUT.pdf --manifest pages.json` or `--page` |
| `doctor.py [--quick] [--json]` | environment check with fixes; `--json` prints the versions for the compatibility table |
| `render_pdf.py IN.html OUT.pdf --width 8.5in --height 11in [--bleed 0.125in] [--curves] [--blobs DIR]` | HTML or `.dc.html` to PDF. With `--bleed`, width/height are the trim size and it writes `OUT.pdf` (trimmed) and `OUT-bleed.pdf`; `--curves` adds a `-curves` copy of each |
| `render_pdf.py OUT.pdf --page A.html=8.5x11in --page B.dc.html=4x6in [...]` or `--manifest pages.json` | several sources, one PDF, one page each in order, sizes may differ; see Multi-page documents |
| `canvas_pages.py canvas.json [--boards A,B] [--bleed 0.125in] [--page-name P]` | writes `pages.json` from a canvas's artboards, in canvas order, trim = frame minus bleed |
| `outline_pdf.py IN.pdf OUT.pdf` | curves copy of any PDF with embedded TrueType/OpenType fonts, nothing rasterized |
| `preflight.py FILE.pdf --trim 8.5x11 --bleed 0.125 [--png proof.png]` | PASS / WARN / FAIL report per page, optional 150 dpi proof of each page (PyMuPDF only). Several pages: comma lists (`--trim 8.5x11,4x6 --bleed 0.125,0`), or no `--trim` to check each page against its own TrimBox |
| `canary.py prepare / check / local / check-export` | the self-test, below |
| `font_baseline_check.py FONT... [--fix --family "Name"]` | find and repair glyphs drawn at the wrong height |

## Multi-page documents

One PDF, one page per source, in order, and each page may have its own size
and bleed (a letter flyer plus a 4x6 card plus a sticker sheet is fine; so is
a front and back pair). Each source is rendered on its own at its own size,
then the pages are merged. Per page:

- **Sizes are trim sizes.** A page's source must be built at trim + 2 x that
  page's bleed, exactly as for one page.
- **Boxes.** In `OUT-bleed.pdf` each page with bleed gets its own BleedBox
  (the whole page) and TrimBox (inset by its bleed); a page with no bleed
  gets neither. `OUT.pdf` crops every page to its own TrimBox, and the curves
  copies keep the same boxes.
- **Overflow.** A source taller than its page flows onto extra pages of the
  same size; the render says so. Usually that means the size is wrong.
- **Render notes** are labelled `page N:`, and preflight labels every
  per-page finding the same way. Fonts are listed once for the document.

Page list, either on the command line (one document bleed for all pages):

```
render_pdf.py program.pdf --page cover.dc.html=8.5x11in --page inside.dc.html=8.5x11in \
    --page ticket.dc.html=2x5.5in --bleed 0.125in --curves --blobs blobs
```

or as a manifest, where a page may override the bleed (`"bleed": "0"` for a
page that prints to the edge of nothing, e.g. a sticker on a white sheet):

```json
{"bleed": "0.125in",
 "pages": [{"source": "cover.dc.html", "width": "8.5in", "height": "11in"},
           {"source": "sticker.html", "width": "3in", "height": "3in", "bleed": "0"}]}
```

Sources in a manifest are relative to the manifest. `examples/multipage/` in
the repo is a working one (letter + 4x6 with bleed + 3x3 without).

**From a Design canvas:** every artboard is a candidate page. `canvas_pages.py
canvas.json --bleed 0.125in` writes `pages.json` in the canvas's board order
(or `--boards A.dc.html,B.dc.html` for a chosen set and order, or
`--page-name Print` for one canvas page), taking each board's frame as trim +
bleed. Put it beside the `.dc.html` files and render with `--manifest`. Check
the trim sizes it prints: a board built without bleed comes out too small by
2 x bleed, and needs its own manifest entry with `"bleed": "0"` (or a print
board with bleed, as in the Workflow).

Preflight a multi-page bleed file with comma lists (`--trim 8.5x11,4x6,3x3
--bleed 0.125,0.125,0`), or with no `--trim` at all: then each page's TrimBox
is reported and checked for an even bleed on every side. `prepress.py` does
the latter for multi-page jobs.

## Workflow

Before step 1: Phase 0 (`doctor.py`, above) and, once per session, the canary
against the live canvas (below). `prepress.py` then runs the environment
check, the offline canary, steps 4 and 5 and a summary report in one go; the
steps around it (getting the source, bleed, fonts, delivery) are Claude's.

1. **Get the source.**
   - A Design canvas artifact: `list_files`, then `read_file` for the
     `project/<board>.dc.html` file to print. Collect every `/_blob/<id>` it
     references and save each one (read_asset, or local copies you uploaded)
     as `blobs/<id>.<ext>`. `render_pdf.py` swaps them in and stops if one is
     missing or if the file still has `{{template}}` holes.
   - `<sc-if value="{{ name }}">` blocks (a QR-code toggle, say): pass
     `--set name=true` to keep one and `--set other=false` to drop one.
   - A board that links a design system's stylesheets in its `<head>`
     (`./ds/<folder>/styles.css`, fonts under `ds/<folder>/assets/fonts/`):
     save those files too (`read_file` with `paths`), at the same relative
     paths beside the `.dc.html`. The script keeps the links and loads the
     fonts from disk. A missing font file shows as a `FAILED ...
     ERR_FILE_NOT_FOUND` line, harmless only if nothing uses that face.
   - Plain HTML: use it directly.
   - Only a PDF exists (no source): run preflight, explain what it shows,
     and offer to rebuild from source. A flattened PDF cannot be repaired.

2. **Make sure the page has bleed.** Page = trim + 2 x bleed (US default
   0.125 in: Letter becomes 8.75 x 11.25 in = 840 x 1080 CSS px at 96 px/in).
   On a canvas, add a separate print artboard rather than changing the
   original: grow the frame by 12 px per side, extend full-bleed backgrounds
   and photos to the new edges, shift every content element by +12 px so the
   layout after trimming is identical, and re-phase any repeating background
   (`background-position` y = -(element top mod tile height)).

3. **Check the fonts** the page uses with `font_baseline_check.py` (Google
   Fonts: fetch the css2 URL without a browser User-Agent to get static TTFs).
   If it reports SHIFT, run `--fix --family "<new name>"`, upload the WOFF2 it
   writes, point the page's `@font-face` at it and drop the original family.
   Rename always: OFL fonts with a Reserved Font Name (Nanum, many others)
   may not keep the name once modified. Tell the user which glyphs moved.

4. **Render**: `render_pdf.py` with the TRIM size plus `--bleed` (e.g.
   `--width 8.5in --height 11in --bleed 0.125in --curves` for all four files;
   the HTML must be built at the bleed size). It:
   - replaces Google Fonts links with the static TTF files (browsers get
     variable WOFF2, which Chrome embeds as Type 3 fonts);
   - fixes local `@font-face` fonts (uploaded fonts, a design system's fonts;
     inline `<style>` or linked stylesheets with one level of `@import`) the
     same way, via `fix_fonts.py`. A static CFF font (most `.otf`) is
     converted to TrueType outlines. A variable font gets one static instance
     per combination the page uses: each text element's computed weight,
     `font-stretch`, size (as `opsz` under `font-optical-sizing: auto`), style
     and `font-variation-settings`, clamped to the font's axes. The log lists
     each conversion and instance ("static instance: … wght=800 wdth=75 opsz=96");
   - expands every repeating SVG background into tiled inline vector shapes
     (Chrome otherwise rasterizes CSS `background-image` tiles and SVG
     `<pattern>` fills at 72 dpi, and spaces them 2 px off);
   - flattens every transparent gradient (a fade to a color, a scrim over a
     photo): captures it with whatever lies beneath at 300 ppi (`--ppi`) and
     swaps in that opaque image, merging any photo it overlaps so there is no
     seam. Left alone, Chrome writes these as luminosity soft masks, which
     Affinity draws as solid boxes and pdf.js as magenta. `--keep-transparency`
     turns this off;
   - waits for fonts and images, then prints with zero margins and backgrounds on.
   - writes `OUT.pdf.notes` with facts the PDF can no longer show (a merged
     photo's real resolution); preflight reports them as WARN.
   - with `--bleed`: renders `OUT-bleed.pdf`, sets its TrimBox and BleedBox,
     then writes `OUT.pdf` cropped to the trim (same pixels, outer bleed cut
     off). `--curves` outlines the bleed render and crops that the same way.
   Check its output: every font family the design uses must appear under
   "fonts loaded" (instances show as "PP <family> N"), nothing under
   "BROKEN IMAGES", and preflight must list no Type 3 font.

5. **Preflight** each PDF (bleed files with `--trim W x H --bleed B`, trimmed
   files with `--trim` only). Run the bleed vector PDF with `--png`, then look at the proof. Zoom
   into small text and any patterned area at 600 dpi
   (`pdftocairo -png -r 600 -x X -y Y -W W -H H`): soft or stair-stepped
   edges mean something was rasterized.

6. **Curves** (when wanted, see Deliverables): `--curves` on the render, or
   `outline_pdf.py` on an existing PDF. Preflight it too (expect "no fonts").
   Compare the two the right way: font text and filled outlines anti-alias
   differently, so a raw pixel diff of a text-heavy page can show thousands of
   edge pixels (PyMuPDF) or a few hundred (Poppler) with nothing wrong.
   Instead render a patch of small text from both at 600 dpi and compare the
   ink coverage (dark pixels): it should match within about 0.5%. A missing
   glyph or a wrong font shows up as several percent or more. The script also
   reports glyphs it skipped in fonts it could not read.

7. **Deliver** the PDFs, named so nobody opens the wrong one, e.g.
   `<Name> 8.5x11 (fonts embedded).pdf`, `<Name> 8.5x11 (curves).pdf`,
   `<Name> 8.5x11 with 0.125in bleed (fonts embedded).pdf`,
   `<Name> 8.5x11 with 0.125in bleed (curves).pdf`, and say which is for what:
   bleed for printers that trim, trimmed for everything else; fonts embedded
   for printing, curves for design apps or zero font dependence. Summarize in plain words: trim and bleed size,
   fonts embedded or outlined, any image under 300 ppi (with its effective
   ppi), effects rasterized at 300 ppi (CSS `filter`, blurred `text-shadow`),
   and that colors are RGB. Suggest exporting only the bleed board, not
   "All artboards".

## Known traps

- **"Missing fonts" when a design app opens the PDF**: Affinity and
  Illustrator do not use fonts embedded in a PDF; they need the fonts
  installed and substitute otherwise. This is not an embedding failure (check
  with `pdffonts`) and does not affect printing. The curves PDF avoids it.
- **Transparent gradients** become luminosity soft masks: Affinity draws a
  solid box, pdf.js (the artifact viewer) magenta, while Preview and Chrome
  look fine. Flattened by default; preflight WARNs if any remain.
- **Several fades on one photo, or fades inside a `transform`**: both used to
  slip past the flattener. It now searches again after each replacement (the
  image it inserts shifts every later element's place in document order, so a
  list made up front pointed at the wrong elements and left most fades as soft
  masks), and it sizes each replacement in its parent's own CSS pixels, so a
  `scale()` on an ancestor no longer blows the image up past the page edge.
  Rotate and skew transforms are not handled. After rendering, check that
  preflight reports no soft masks and that no image's bbox
  (`page.get_image_info()`) lies outside the page.
- **Building a print layer to drop onto a template PDF**: render the layer at
  its own size (1 CSS px per final pt, so a 1746 x 2610 pt poster renders at
  18.1875 x 27.1875 in) and let `show_pdf_page` scale it into place. Vectors
  stay vectors and flattened images keep their full resolution; raise `--ppi`
  (for example 400, which renders at 480 and lands at 360 after the 4/3 scale)
  to make up for the enlargement.
- **Hairline around flattened images**: at a fractional device scale (300 ppi
  is 3.125x) element edges land on half pixels and the capture picks up a
  one-pixel gray edge. `render_pdf.py` captures at a whole-number scale
  (300 asks for 4x = 384 ppi) on whole CSS pixels. Zoom to 600 dpi on the
  edge of any flattened region when checking a proof.
- **Nanum Gothic weights differ**: the Regular weight also has capital I and
  Y too low, besides i, period and comma. Run the baseline check on every
  weight you use, not just one.
- **Flattening hides low resolution**: a merged photo is upsampled to 300
  ppi, so `pdfimages` reports 300. The render notes file keeps the truth.
- **Spotlight's `mdls -name kMDItemFonts`** often returns `(null)` for these
  PDFs. Do not use it as proof either way; `preflight.py` (or poppler's
  `pdffonts`, if installed) is reliable.
- **Portability**: every script reads and writes text as UTF-8 and runs on
  Python 3.9 (macOS's built-in version). The browser is found in this order:
  `$PREPRESS_BROWSER`, Playwright's own Chromium, installed Google Chrome,
  Microsoft Edge, common Linux paths; the render log names the one used.
  Playwright's Chromium gives identical output on every OS, so prefer it.

- **Canvas Export PDF**: one flattened JPEG at 288 ppi plus a "Glyphless"
  text layer, at the artboard's size. Search works, fonts do not exist.
- **Type 3 fonts**: Chrome makes them from any variable font and from static
  fonts with CFF (PostScript) outlines, i.e. most `.otf` files. They carry no
  real font program: some RIPs choke, and `outline_pdf.py` reports "SKIPPED …
  glyphs in unreadable fonts". `render_pdf.py` fixes both kinds for Google and
  local fonts. If preflight still shows Type 3, the font came from somewhere
  the script cannot see (a `data:` URL, a stylesheet not on disk, a font
  loaded by script): save it as a local file named in `@font-face` and render
  again. Instances follow the browser's computed values, so `opsz` tracks the
  font size as automatic optical sizing does; text inside SVG and `::before`
  / `::after` content is not instanced.
- **Repeating backgrounds**: rasterized at 72 dpi unless expanded (step 4).
  `pdfimages -list` does not show them; preflight finds them as tiling
  patterns that hold images.
- **CSS `filter` and blurred shadows**: rasterized at 300 ppi. Fine for print;
  for pure vector, drop the effect in the print board.
- **Linear gradients** stay vector (smooth shading). No action needed.
- **Nanum Gothic (Google Fonts build)**: `i`, period and comma sit 5 to 6% of
  the em too low. Narrow letters show it ("artist" reads "artjst").
- **PyMuPDF text traces** cut font names at 24 characters, so with ten or more
  instances of one family "...-Grotesque-10" arrives as "...-Grotesque-1".
  `outline_pdf.py` picks among the prefix matches by each font's ToUnicode map
  and then by how well its advance widths explain the glyph spacing; matching
  the first prefix drew whole lines in the wrong instance.
- **Squeezed text** (`scaleX()`, `Tz`): a trace reports the horizontal size
  only, and older PyMuPDF (1.26, the newest for Python 3.9) sizes trace character
  boxes from it too. `outline_pdf.py` compares MuPDF's ink-accurate glyph boxes
  with the glyphs' heights in the font, so outlined squeezed text keeps its height
  instead of coming out short and wide, in every PyMuPDF version.
- **Outlining draws text on top**: anything originally layered over text ends
  up under it. Check the proof.
- **CMYK**: this pipeline outputs RGB. Office and digital presses convert fine;
  if an offset printer demands CMYK, say so and ask for their ICC profile
  (conversion needs Ghostscript or the printer's own RIP).
- **Low-resolution photos**: preflight FAILs under 150 ppi and WARNs under
  300. Re-rendering cannot add detail; ask for the original image.

# prepress-pdf

A [Claude skill](https://docs.claude.com/en/docs/agents-and-tools/agent-skills/overview)
and a small set of Python scripts that turn an HTML page into a **print-ready
PDF** and check it the way a print shop's preflight would.

It started with a flyer. The design tool's "Export PDF" quietly flattened the
whole page into one JPEG with an invisible text layer, so no real fonts, no
vectors and no control over resolution. Re-rendering it properly turned up a
string of less obvious traps, and this repo collects the fixes for all of them.

## What you get

For one HTML page (or a Claude Design canvas artboard), up to four PDFs:

| output | what it is |
|---|---|
| **Vector PDF** | live text with embedded font subsets (CID TrueType), vector shapes, images at their native pixels, page = trim + bleed |
| **Curves PDF** (optional) | the same page with every glyph turned into filled vector paths and no fonts in the file, so nothing can be substituted: for printers that ask for outlined fonts, and for opening in Affinity or Illustrator |
| **Trimmed and bleed versions** (`--bleed`) | each PDF comes at the finished size and at trim + bleed (with TrimBox and BleedBox set), so with `--curves` you get four files |
| **Preflight report** | PASS / WARN / FAIL for page size vs trim and bleed, font embedding, image resolution, rasterized regions, glyph baseline bugs, and color space |

## The traps it handles

| problem | what happens | fix |
|---|---|---|
| Flattened exports | some tools' PDF export renders the page to a single JPEG plus an invisible "Glyphless" text layer | render from source with headless Chrome instead |
| Variable fonts | Google Fonts gives browsers variable WOFF2 files, which Chrome's PDF backend embeds as **Type 3** fonts, a common RIP complaint | fetch Google's static TTF instances and use those |
| Local `.otf` and variable fonts | an uploaded or design-system font with CFF outlines (most `.otf`), or any local variable font, is also embedded as **Type 3**, and outlining skips its glyphs | convert CFF fonts to TrueType outlines, and build one static instance per weight, width, optical size and style the page uses |
| Repeating backgrounds | CSS `background-image` tiles and SVG `<pattern>` fills are rasterized at **72 dpi**, tiled 2 px apart, and hidden from `pdfimages -list` | expand each repeating SVG background into inline vector tiles before printing; preflight detects image-filled tiling patterns |
| Transparent gradients | a fade or scrim with transparent stops becomes a PDF **luminosity soft mask**; Preview and Chrome draw it fine, but Affinity draws a solid box and pdf.js draws magenta | flattened by default: captured with what's beneath at 300 ppi into one opaque image, every fade on a photo and inside `scale()` transforms too (`--keep-transparency` to skip); preflight WARNs about any left |
| Effects | CSS `filter` and blurred `text-shadow` are rasterized (at 300 ppi) | reported by preflight so nothing is a surprise |
| Broken glyphs | Google Fonts' **Nanum Gothic** draws `i`, `.` and `,` 5 to 6% of the em below the baseline ("artist" reads "artjst") | `font_baseline_check.py` finds these in any font, inside a PDF too, and can write a corrected, renamed copy |
| Design apps | Affinity and Illustrator ignore fonts embedded in a PDF and substitute any that aren't installed, even though the PDF prints fine | `--curves` writes a copy with no fonts at all |
| Bleed | content has to stay put after trimming while backgrounds run off the edge | page size is trim + 2 x bleed; preflight verifies it |

## From a Claude artifact to press-ready

The main use case: a flyer, poster or card designed as a Claude artifact
(a Design canvas board, or a hand-built HTML artifact) that now has to go to a
print shop. The canvas's own Export PDF is a single 288 ppi picture of the
page, with no fonts, no vectors and no bleed; `preflight.py` recognizes those
exports and says so. Because the artifact's source is HTML, the skill
re-renders it for print instead: Claude fetches the board and its assets,
adds a bleed board if needed, renders the four PDFs, preflights them, and
explains what to send where. The steps are in
[`prepress-pdf/SKILL.md`](prepress-pdf/SKILL.md).

### Self-test: the canary

Before working on a real design, the skill can prove the pipeline still works
against today's artifact renderer. `prepress-pdf/canary/` holds a 4 x 6 in
postcard board that hits every known trap, and `canary/expected.json` records
what each of the four PDFs must and must not show, plus the renderer
fingerprint. Claude publishes the canary to a private `prepress-pdf canary`
canvas, reads it back with the same tools a real job uses, and runs
`canary.py check`, which verifies the board format, the assets, the
fingerprint, all four renders and every preflight expectation:

- **passed:** go ahead;
- **passed with fingerprint changes:** the renderer changed but everything
  still works, so update the records;
- **failed:** stop and fix before touching the real design.

On its first run (2026-12-03) it caught the Design type moving to a new
release the same day, with new export and runtime code, and confirmed the
pipeline still passed against it. `canary.py local` runs the same checks
offline (part of `tools/smoke_test.py`), and `canary.py check-export` checks a
canary exported with the canvas's own Export PDF against the known fingerprint.

### Keeping up with the artifact renderer

This depends on how Claude's artifact renderer stores boards and exports PDFs,
and that will change. `SKILL.md` has a compatibility table (Design type
release, runtime contract, board format, the Export PDF fingerprint, and this
pipeline's own Chrome/Playwright/PyMuPDF versions, last checked 2026-12-03)
and a short re-check procedure. `doctor.py --json` prints the toolchain
versions. If you notice the renderer behaving differently, please open an
issue or update the table.

## Install

This repo is three things at once: a **skill** (the `prepress-pdf/` folder:
instructions plus scripts), a **Claude Code plugin** that packages that skill
(`.claude-plugin/plugin.json`), and a one-plugin **marketplace**
(`.claude-plugin/marketplace.json`) so Claude Code can install it straight from
GitHub. Pick the line for where you use Claude:

| where | how |
|---|---|
| Claude Code | `/plugin marketplace add kimslawson/prepress-pdf-skill`, then `/plugin install prepress-pdf@prepress-pdf-skill` (or in one step on Claude Code 2.1.275+: `/plugin install prepress-pdf --marketplace kimslawson/prepress-pdf-skill`) |
| Claude Code, without the plugin | copy `prepress-pdf/` into `~/.claude/skills/` |
| Claude apps (claude.ai, desktop) | `python tools/build_skill.py`, then upload `dist/prepress-pdf.skill` where your account lets you add skills |

Then ask for a print-ready or prepress PDF of a design. In Claude Code the
skill shows as `prepress-pdf:prepress-pdf`. The instructions Claude follows
are in [`prepress-pdf/SKILL.md`](prepress-pdf/SKILL.md).

When Claude runs the skill, everything happens in Claude's own environment
(its workspace, or your terminal for Claude Code), and its first step is
`doctor.py`, which checks for and explains anything missing.

## Use the scripts directly

Requirements: Python 3.9 or newer (macOS's built-in `python3` is fine) and a
Chromium that Playwright installs for you. No Poppler, Ghostscript or other
command-line tools. Tested on Linux with Python 3.9 and 3.13; the CI workflow
runs the smoke test on macOS, Windows and Linux.

| OS | setup |
|---|---|
| macOS (Homebrew or system Python) | `python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt && python -m playwright install chromium` |
| Windows (PowerShell) | `py -m venv .venv ; .venv\Scripts\activate ; pip install -r requirements.txt ; python -m playwright install chromium` |
| Linux | `python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt && python -m playwright install --with-deps chromium` |

Then check the machine:

```
python prepress-pdf/scripts/doctor.py
```

It verifies Python, the packages, that Chromium starts and that a test render
embeds fonts correctly, and prints the fix for anything missing.

The whole job in one command, in phases (environment, offline canary,
render, preflight, report), stopping at the first phase that fails:

```
python prepress-pdf/scripts/prepress.py page.html out/flyer.pdf --width 8.5in --height 11in --bleed 0.125in --curves
```

Or the steps one at a time (macOS/Linux shell shown; on Windows use
`python` and `prepress-pdf\scripts\`):

```
S=prepress-pdf/scripts

# 1. render: give the TRIM size and the bleed (the HTML is built at
#    trim + bleed, here 8.75 x 11.25 in). Writes four files:
#      flyer.pdf               8.5 x 11, fonts embedded
#      flyer-curves.pdf        8.5 x 11, text as curves
#      flyer-bleed.pdf         8.75 x 11.25, fonts embedded, TrimBox/BleedBox set
#      flyer-bleed-curves.pdf  8.75 x 11.25, text as curves
python3 $S/render_pdf.py page.html flyer.pdf --width 8.5in --height 11in --bleed 0.125in --curves
#    (no --bleed: --width/--height are the page size and only flyer.pdf
#     and flyer-curves.pdf are written)

# 2. preflight, with a 150 dpi proof image
python3 $S/preflight.py flyer-bleed.pdf --trim 8.5x11 --bleed 0.125 --png proof.png
python3 $S/preflight.py flyer.pdf --trim 8.5x11

# curves copy of any existing PDF with embedded fonts:
python3 $S/outline_pdf.py some.pdf some-curves.pdf

# check fonts before you render, and fix a broken one
python3 $S/font_baseline_check.py SomeFont-Bold.ttf
python3 $S/font_baseline_check.py SomeFont-Bold.ttf --fix --family "Some Font Fixed" --out fonts/
```

`render_pdf.py` also accepts a Claude Design `.dc.html` artboard: pass
`--blobs DIR` with the canvas's `/_blob/<id>` assets saved as `<id>.<ext>`.

### Multi-page documents, mixed sizes

Several sources become one PDF, one page each, in order, and every page keeps
its own size and bleed:

```
python3 $S/render_pdf.py program.pdf --page cover.html=8.5x11in --page card.dc.html=4x6in --bleed 0.125in --curves
python3 $S/render_pdf.py program.pdf --manifest pages.json --curves
python3 $S/preflight.py program-bleed.pdf --trim 8.5x11,4x6 --bleed 0.125,0.125
python3 $S/preflight.py program-bleed.pdf          # or: check each page against its own TrimBox
```

`pages.json` lists `{"source", "width", "height"}` per page (trim sizes,
sources relative to the manifest), with a document `"bleed"` that any page
can override (`"bleed": "0"`). Each bleed page gets its own TrimBox and
BleedBox; the trimmed copy crops each page to its own TrimBox. For a Design
canvas, `canvas_pages.py canvas.json --bleed 0.125in` writes `pages.json`
from the artboards in canvas order (frame = trim + bleed). See
[`examples/multipage/`](examples/multipage/) (letter + 4x6 with bleed, 3x3
without).

`preflight.py` exits 1 when anything FAILs, so it can gate a build.

`render_pdf.py` options: `--bleed L` (width/height are the trim size; also
write the trimmed and bleed versions), `--curves` (also write curves copies),
`--keep-transparency` (don't flatten transparent gradients), `--ppi N`
(resolution for flattened regions, default 300), `--blobs DIR`, `--wait-ms N`.
It writes `OUT.pdf.notes` when it knows something the PDF can't show, such as
the real resolution of a photo merged into a flattened region, and
`preflight.py` reports those notes.

To check fonts in any PDF, use `preflight.py` (or Poppler's `pdffonts` if you
have it) rather than macOS Spotlight's `mdls -name kMDItemFonts`, which often
reports `(null)` for embedded CID fonts.

Browser choice: `$PREPRESS_BROWSER` (a path), else Playwright's Chromium, else
installed Google Chrome, else Microsoft Edge. Playwright's Chromium gives the
same output on every OS; the render log names the browser and version used.

### Bleed in CSS pixels

CSS uses 96 px per inch, so 0.125 in of bleed is 12 px per side. A Letter
page with bleed is 840 x 1080 px. Extend backgrounds and photos to that edge,
and keep text at least 52 px in (a 40 px margin plus the 12 px bleed).

## Example and smoke test

[`examples/sample-flyer/`](examples/sample-flyer/) is a small flyer that has
every trap above built in on purpose: a Google variable font, Nanum Gothic, a
repeating SVG background, a transparent fade, a blurred shadow, and a 46 ppi
photo.

```
python tools/smoke_test.py
```

(`tools/smoke-test.sh` is a wrapper for macOS/Linux.) It runs the doctor,
renders all four PDFs, preflights each, renders and checks the multi-page
example (three sizes, mixed bleed), runs the offline canary, and passes only when the
report shows exactly what is planted (a FAIL for the font, a render-note WARN
for the photo) and none of what the scripts should have fixed (no Type 3
fonts, no rasterized tiles, no gradient soft masks).

## How it works

- **`render_pdf.py`** unwraps `.dc.html` files, swaps in local assets, adds a
  `<base>` so relative paths work, replaces Google Fonts links with static TTF
  files, expands repeating SVG backgrounds into vector tiles in the live page,
  flattens transparent gradients (hiding everything painted above, taking a
  300 ppi screenshot of the region, and swapping in that image), waits for
  fonts and images, and prints with Playwright: zero margins,
  backgrounds on, exact page size.
- **`outline_pdf.py`** reads every text run with PyMuPDF (font, size, color,
  glyph ids, positions), pulls each glyph's outline from the font program
  embedded in the PDF with fontTools, draws it back as a filled path, then
  removes all text with a text-only redaction. Images and vector art are left
  alone, so nothing is rasterized. If you have Ghostscript,
  `gs -o out.pdf -dNoOutputFonts -sDEVICE=pdfwrite in.pdf` is the classic
  alternative.
- **`preflight.py`** reads the PDF with PyMuPDF only (page boxes, fonts and
  their embedding, image resolution, image-filled tiling patterns, soft masks)
  and runs the baseline check on every embedded font.
- **`doctor.py`** checks the environment with a real two-inch test render.
- **`prepress.py`** chains doctor, canary, render and preflight, stops at the
  first phase that fails, and writes a summary report and logs.
- **`font_baseline_check.py`** compares the bottoms of flat-bottomed letters to
  the baseline (allowing round overshoot), the period to the `!` dot, and moves
  the comma with the period.

## Known limits and ideas

- Output is RGB. Offset printers may want CMYK with their own ICC profile;
  that needs Ghostscript or the printer's RIP. A `--cmyk` path would be welcome.
- No crop marks or slug area. Most digital print shops don't need them, but
  an option would be nice.
- Outlining draws text on top of the page. Anything originally layered over
  text ends up under it, so check the proof.
- The baseline checker knows Latin letters and basic punctuation only.

## Contributing

Issues and pull requests are welcome, especially new traps with a minimal
HTML page that reproduces them. Please add the case to `examples/` and extend
`tools/smoke_test.py` so it stays fixed. The GitHub Actions workflow in
`.github/workflows/smoke.yml` runs the smoke test on macOS, Windows and Linux
with Python 3.9 and 3.12 for every push and pull request.

## License

[MIT](LICENSE). Fonts are not included: the scripts download them from Google
Fonts at render time under their own licenses (mostly SIL OFL). If you fix and
redistribute an OFL font with a Reserved Font Name, such as Nanum, the license
requires a new name, which is why `--fix` asks for `--family`.

# Fonts

Self-hosted web fonts for gitcalver.org: **Inter** for text, subset from the
official release, and **IBM Plex Mono** for code, served as IBM publishes it.

## Inter sources (vendored, pinned)

`src/inter/` holds the static **TrueType** (`glyf`) builds from the
[Inter 4.1](https://github.com/rsms/inter/releases/tag/v4.1) release archive
(`Inter-4.1.zip`, sha256
`9883fdd4a49d4fb66bd8177ba6625ef9a64aa45899767dde3d36aa425756b11e`; tag `v4.1`
at commit
[`e3a3d4c`](https://github.com/rsms/inter/commit/e3a3d4c57d5ecc01453a575621882a384c1995a3),
2024-11-16), taken from its `extras/ttf/` directory: Regular (400), Italic (400,
for prose emphasis), Medium (500), SemiBold (600), and Bold (700), under the SIL
Open Font License 1.1 (`src/inter/LICENSE.txt`; Inter declares no Reserved Font
Name).

Inter also ships a variable build (`InterVariable.ttf`, with weight and
optical-size axes). We ship static instances instead, on purpose. Lockdown
Mode's parser is reported to accept TrueType variable fonts but to disable their
variation, pinning every axis to its default
([lincolnquirk.com](https://www.lincolnquirk.com/2026/06/27/lockdown-fonts.html)),
so a variable Inter would render as Regular at every weight there. (The figure
renderer, `scripts/diagrams/render.mjs`, also measures label widths from the
static fonts' plain `hmtx` advances, though static snapshots could be instanced
for that if this ever changes.) That costs bytes: a variable subset built the
same way is one ~39 KB file, against ~16 KB per static face with three to five
faces per page. The static files come from the archive's `extras/ttf/`, which
are hinted, rather than its `web/` woff2, which are shipped unhinted to save
bytes; the subsetter keeps the hints, which matter for ClearType on low-density
Windows displays.

Inter is vendored as TrueType (`glyf`) builds, not the CFF `.otf` builds the
release also offers: iOS Lockdown Mode (Safari 26+) runs web fonts through a
memory-safe parser that rejects CFF's charstring interpreter, so a CFF subset
silently falls back to the system font. The `glyf` outlines pass the parser and
render normally.

## IBM Plex Mono

The `IBMPlexMono-*.woff2` files in `../site/assets/fonts/` are IBM's own split
files for the `Latin1` range, one for each weight, from `fonts/split/woff2/` in
`ibm-plex-mono.zip` of
[IBM Plex Mono 2.5.0](https://github.com/IBM/plex/releases/tag/%40ibm%2Fplex-mono%402.5.0)
(SHA-256 `6d23f01257663d8cc49a0d64c22ced630b79e0e2a0ac08a0da86e9a38bbc481c`),
committed byte for byte under IBM's names. The license (`src/ibm-plex/OFL.txt`)
is the SIL Open Font License 1.1 with the Reserved Font Name "Plex", so a file
subset or rewritten here would be a Modified Version that may not use the name.
No script writes these files, and `make check-fonts` fails unless each has the
SHA-256 that `MONO_SHA256` in `build.py` gives for it. Each has an `@font-face`
rule in `../site/assets/css/main.css` with the `unicode-range` from IBM's style
sheet for that file, at weight 400 (Regular), 500 (Medium), or 600 (SemiBold).

A character outside those ranges is drawn in code by Inter. `INTER_IN_MONO` in
`build.py` lists each such character of the site. In `main.css`, the family
`"Inter in Mono"`, which follows IBM Plex Mono in `--font-mono`, is the file of
Inter 400 with exactly those characters as its `unicode-range`; its one face
serves every weight. `--font-mono` must not name `Inter` itself, which would
then draw all mono text while an IBM Plex Mono file is loading or missing.

`make check-fonts` fails on a character of the rendered site that neither an IBM
Plex Mono rule draws at every weight nor the list holds, on a listed character
that the site does not use or that such a rule draws, on a `--font-mono` that
names `Inter`, and, while the list has entries, unless `--font-mono` names
`"Inter in Mono"` right after IBM Plex Mono and that family's rule names Inter
400's file and matches the list.

When it reports a new character, add it to `INTER_IN_MONO` and to the
`unicode-range` of the `"Inter in Mono"` rule. Inter is not monospaced, so a
character that must align in columns (an arrow in a text diagram, say) needs
IBM's file for its range instead: commit the release's file that has it (`Pi`,
`Latin2`, `Latin3`, or `Cyrillic`), for all three weights, with the
`unicode-range` from IBM's style sheet and its SHA-256 in `MONO_SHA256`. Preload
such a file in `../site/layouts/baseof.html` only on pages that all draw a
character from it, since an unused preload logs a console warning. A character
that Inter lacks (box drawing, say) must be replaced in the site's text even if
a file of the release has it, because `build.py` requires the Inter subsets to
hold every character of the site.

`src/ibm-plex/IBMPlexMono-Medium.ttf`, from
[IBM/plex](https://github.com/IBM/plex) at commit
[`2f9ba1b`](https://github.com/IBM/plex/commit/2f9ba1b25957d958db71a849e85d72e3ecfb845a)
(2026-05-26), is used only by `make social-card`, to draw the social card's
monospaced text.

## Regenerating

The Inter woff2 in `../site/assets/fonts/` are **subsets** — only the glyphs the
site actually renders (~80 KB for all five faces). The glyph set is derived
automatically from the built HTML, so adding a character anywhere on the site is
handled by regenerating:

```sh
make fonts        # rebuild the subsets + favicon from src/, then commit them
make check-fonts  # check the committed fonts and favicon, and test the guards
```

`make fonts` renders the site; `build.py` then collects every codepoint in the
output HTML (plus ASCII) and subsets each Inter TTF to those. The subsets keep
only the OpenType features browsers apply by default (kerning, contextual
alternates, glyph composition, marks, language forms); Inter's optional
stylistic sets and character variants are dropped, since no CSS enables them,
which halves the subsets. `build.py` refuses a rendered site whose CSS switches
on a feature outside that list, through `font-feature-settings` or a
`font-variant-*` keyword, and names the tag. To enable one, add it to
`LAYOUT_FEATURES` first, then run `make fonts`. `build.py` also outlines the
`gcv` favicon (`../site/static/favicon.svg`) from Inter SemiBold, so the favicon
carries no font dependency. `check-fonts` runs in CI
(`.github/workflows/check.yml`) and fails unless every Inter subset and the
favicon exactly match a clean regeneration and IBM Plex Mono covers the site's
characters, apart from those in `INTER_IN_MONO`. Because the glyph set comes
from the rendered site, this also catches a newly used glyph that has not been
committed yet.

A face new to the checkout bootstraps itself. `make fonts` starts from a site
render, and that render fingerprints every woff2 the templates reference, so a
face that does not exist yet would fail it. `make fonts` therefore first seeds
an empty placeholder for any Inter subset that is missing (`build.py seed`),
lets the render fingerprint it, and then overwrites it with the real subset. If
the build aborts before the overwrite, the empty file lingers and
`make check-fonts` reports it until `make fonts` succeeds.

Output is **byte-reproducible**: `fonttools`/`brotli` are version-pinned in the
Python project and `uv.lock`, and the source `head.modified` timestamp is
preserved (`recalcTimestamp=False`), so `make fonts` yields identical woff2
every run.

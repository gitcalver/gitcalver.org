#!/usr/bin/env python3
# Copyright © 2026 Michael Shields
# SPDX-License-Identifier: MIT
"""Regenerate the site's subsetted Inter web fonts and outlined favicon from
the vendored Inter TrueType files (fonts/src/), deriving the glyph set from the
rendered HTML so any character used on the site is covered. IBM Plex Mono is
served as IBM's own files, which nothing here writes; `check` verifies that
their @font-face rules cover the same characters, apart from the ones that
INTER_IN_MONO leaves to Inter.

TrueType (glyf) outlines, not the CFF .otf build: iOS Lockdown Mode (Safari 26+)
runs web fonts through a memory-safe parser that rejects CFF's charstring VM, so
CFF fonts silently fall back. glyf outlines pass it.

  python fonts/build.py seed                       # placeholders for a new face
  python fonts/build.py build <rendered-html-dir>  # write woff2 + favicon
  python fonts/build.py check <rendered-html-dir>  # verify committed fonts

Run via `make fonts` (seed, render, build) and `make check-fonts` (render,
check).
"""

import hashlib
import html
import pathlib
import re
import sys
import tempfile

from fontTools.misc.transform import Transform
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.subset import Options, Subsetter
from fontTools.ttLib import TTFont

REPO = pathlib.Path(__file__).resolve().parent.parent
SRC = REPO / "fonts" / "src"
INTER = SRC / "inter"
PLEX = SRC / "ibm-plex"
OUT_FONTS = REPO / "site" / "assets" / "fonts"
FAVICON = REPO / "site" / "static" / "favicon.svg"

# Source TTF -> published woff2. The @font-face weights in main.css match these.
WEIGHTS = [
    (INTER / "Inter-Regular.ttf", "inter-400.woff2"),
    (INTER / "Inter-Medium.ttf", "inter-500.woff2"),
    (INTER / "Inter-SemiBold.ttf", "inter-600.woff2"),
    (INTER / "Inter-Bold.ttf", "inter-700.woff2"),
    (INTER / "Inter-Italic.ttf", "inter-400-italic.woff2"),
]
# Each family's OFL text ships next to its fonts, as the license requires.
LICENSES = [
    (INTER / "LICENSE.txt", "OFL-Inter.txt"),
    (PLEX / "OFL.txt", "OFL-IBM-Plex.txt"),
]
FAVICON_SRC = INTER / "Inter-SemiBold.ttf"
GENERATED_FONT_FILES = [out for _, out in WEIGHTS] + [out for _, out in LICENSES]

# The IBM Plex Mono weights that main.css declares, by IBM's name for each.
MONO_STYLES = {400: "Regular", 500: "Medium", 600: "SemiBold"}
# The SHA-256 of each IBM Plex Mono file that main.css names, as IBM released
# it, by weight and by IBM's name for the file's range of characters. The
# license forbids serving a changed file under the name "Plex".
MONO_SHA256 = {
    400: {
        "Latin1": "e8993d946649b9d01abb1ed06d574b19d8ea3e66b5c3948602db335c44c18e56",
    },
    500: {
        "Latin1": "41201b658a328b9d00368215c2f1102770f80b15952ab82631e4006255e6365d",
    },
    600: {
        "Latin1": "b7acd05041ab65f3b7039e218ddd893065e11a07e85ea85019473152a51b6b7d",
    },
}
# The characters of the site that no committed IBM Plex Mono file covers, so
# that Inter draws them in mono text, through the "Inter in Mono" @font-face
# rule in main.css: a character added or removed here is added to or removed
# from that rule's unicode-range too. Inter is not monospaced: a character that
# must align in columns (an arrow in a text diagram, say) needs IBM's file for
# its range instead of an entry here.
INTER_IN_MONO = frozenset(
    {
        0x2081,  # subscript one
        0x2082,  # subscript two
        0x2192,  # rightwards arrow
    },
)

# The OpenType features browsers apply without being asked; the Inter subsets
# keep only these. Inter also carries optional features (ss01-ss08, cv01-cv14,
# tnum, case, ...) whose alternate glyphs are dropped, since no CSS enables
# them; closing over them would double the subsets. So before enabling one in
# CSS through font-feature-settings or a font-variant-* keyword, add its tag
# HERE: build_assets() refuses a rendered site that switches on a feature this
# list drops, since the subset would silently lack the glyphs and the CSS do
# nothing.
LAYOUT_FEATURES = [
    "ccmp",
    "locl",
    "mark",
    "mkmk",
    "kern",
    "liga",
    "clig",
    "calt",
    "rlig",
    "rclt",
]

# What CSS can switch on beyond the browser defaults. font-feature-settings
# names tags directly; each font-variant-* keyword stands for the tags listed
# here (CSS Fonts Level 4, §6.4-6.10). Values that switch a feature off
# (normal, none, no-...) need no glyphs and so are absent.
VARIANT_FEATURES: dict[str, tuple[str, ...]] = {
    # font-variant-ligatures
    "common-ligatures": ("liga", "clig"),
    "discretionary-ligatures": ("dlig",),
    "historical-ligatures": ("hlig",),
    "contextual": ("calt",),
    # font-variant-caps
    "small-caps": ("smcp",),
    "all-small-caps": ("c2sc", "smcp"),
    "petite-caps": ("pcap",),
    "all-petite-caps": ("c2pc", "pcap"),
    "unicase": ("unic",),
    "titling-caps": ("titl",),
    # font-variant-numeric
    "lining-nums": ("lnum",),
    "oldstyle-nums": ("onum",),
    "proportional-nums": ("pnum",),
    "tabular-nums": ("tnum",),
    "diagonal-fractions": ("frac",),
    "stacked-fractions": ("afrc",),
    "ordinal": ("ordn",),
    "slashed-zero": ("zero",),
    # font-variant-east-asian
    "jis78": ("jp78",),
    "jis83": ("jp83",),
    "jis90": ("jp90",),
    "jis04": ("jp04",),
    "simplified": ("smpl",),
    "traditional": ("trad",),
    "full-width": ("fwid",),
    "proportional-width": ("pwid",),
    "ruby": ("ruby",),
    # font-variant-position
    "sub": ("subs",),
    "super": ("sups",),
    # font-variant-alternates
    "historical-forms": ("hist",),
}
# The other font-variant-alternates values name @font-feature-values entries,
# whose tags only that at-rule knows, so the build refuses them.
ALTERNATE_FUNCTIONS = frozenset(
    {"stylistic", "styleset", "character-variant", "swash", "ornaments", "annotation"},
)

# Always keep printable ASCII + NBSP, independent of the current content.
MIN_CODEPOINT = 0x20  # drop C0 control characters
SURROGATES = range(0xD800, 0xE000)  # UTF-16 surrogate halves, never standalone
REPLACEMENT = 0xFFFD  # U+FFFD, emitted by decode errors
BASELINE = set(range(MIN_CODEPOINT, 0x7F)) | {0xA0}


def collect_codepoints(html_dir: str) -> set[int]:
    """Every codepoint appearing in the rendered HTML (a safe superset of the
    visible text — markup/URLs are ASCII and harmless to include). This also
    captures JS-injected strings, which are literals in the page source.

    Entities are decoded first so typographer output like `&rsquo;` / `&mdash;`
    counts as the glyph the browser renders, not as the ASCII of `&rsquo;`."""
    cps = set(BASELINE)
    for p in _pages(html_dir):
        text = html.unescape(p.read_text(encoding="utf-8", errors="replace"))
        cps.update(ord(c) for c in text)
    return {
        c
        for c in cps
        if c >= MIN_CODEPOINT and c not in SURROGATES and c != REPLACEMENT
    }


def _pages(html_dir: str) -> list[pathlib.Path]:
    files = sorted(pathlib.Path(html_dir).rglob("*.html"))
    if not files:
        sys.exit(f"no .html under {html_dir!r} — build the site first")
    return files


_STYLE_BLOCK = re.compile(r"<style\b[^>]*>(.*?)</style>", re.DOTALL | re.IGNORECASE)
_STYLE_ATTR = re.compile(r"""\sstyle\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)
_DECLARATION = re.compile(
    r"\bfont-(feature-settings|variant(?:-[a-z]+)*)\s*:\s*([^;}]*)",
    re.IGNORECASE,
)
_FEATURE_ITEM = re.compile(r"""["']([A-Za-z0-9]{4})["'](?:\s*(on|off|\d+))?""")
_KEYWORD = re.compile(r"[a-z][a-z0-9-]*")


def css_snippets(html_dir: str) -> list[tuple[str, str]]:
    """Every <style> element and style attribute in the rendered HTML as
    (page, css) pairs — main.css is inlined into each page, so this sees all
    the CSS a browser does."""
    root = pathlib.Path(html_dir)
    snippets: list[tuple[str, str]] = []
    for p in _pages(html_dir):
        text = p.read_text(encoding="utf-8", errors="replace")
        page = str(p.relative_to(root))
        snippets.extend((page, css) for css in _STYLE_BLOCK.findall(text))
        # Attribute values are entity-encoded; element text is not.
        snippets.extend(
            (page, html.unescape(dq or sq)) for dq, sq in _STYLE_ATTR.findall(text)
        )
    return snippets


def enabled_features(html_dir: str) -> dict[str, str]:
    """The OpenType feature tags the rendered site's CSS switches on, each
    with the first declaration doing so, for checking against LAYOUT_FEATURES."""
    enabled: dict[str, str] = {}
    for page, css in css_snippets(html_dir):
        for raw_prop, raw in _DECLARATION.findall(css):
            # font-* property names and font-variant-* keywords are ASCII
            # case-insensitive (CSS Fonts L4 §6); OpenType feature tags in
            # font-feature-settings are not, so `tag` below stays as written.
            prop = raw_prop.lower()
            value = raw.strip()
            where = f"{page}: font-{prop}:{value}"
            if prop == "feature-settings":
                for item in value.split(","):
                    m = _FEATURE_ITEM.fullmatch(item.strip())
                    if m is None:
                        sys.exit(f"{where}: cannot parse this font-feature-settings")
                    tag, state = m.groups()
                    switched_off = state == "off" or (
                        state not in (None, "on") and int(state) == 0
                    )
                    if not switched_off:
                        enabled.setdefault(tag, where)
                continue
            for keyword in _KEYWORD.findall(value.lower()):
                if keyword in ALTERNATE_FUNCTIONS:
                    sys.exit(
                        f"{where}: {keyword}() takes its tags from "
                        "@font-feature-values, which fonts/build.py cannot map; add "
                        "them to LAYOUT_FEATURES and teach enabled_features() the rule",
                    )
                for tag in VARIANT_FEATURES.get(keyword, ()):
                    enabled.setdefault(tag, where)
    return enabled


def _cmap(font: TTFont) -> dict[int, str]:
    """The font's best Unicode cmap, or fail loudly if it lacks one."""
    cmap = font.getBestCmap()
    if cmap is None:
        sys.exit("font has no usable Unicode cmap")
    return cmap


_FONT_FACE = re.compile(r"@font-face\s*\{([^}]*)\}", re.IGNORECASE)
_URL = re.compile(r"""url\(\s*["']?([^"')]+)""")
_MONO_STACK = re.compile(r"--font-mono\s*:([^;}]*)")


def _codepoints(ranges: str) -> set[int]:
    """The codepoints that a CSS unicode-range value includes."""
    cps: set[int] = set()
    for item in ranges.split(","):
        first, _, last = item.strip()[2:].partition("-")
        low = int(first.replace("?", "0"), 16)
        high = int((last or first).replace("?", "F"), 16)
        cps.update(range(low, high + 1))
    return cps


def require_mono_coverage(html_dir: str, inter_in_mono: frozenset[int]) -> None:
    """Fail unless, at each weight in MONO_STYLES, every codepoint of the site
    is in `inter_in_mono` or in the unicode-range of an IBM Plex Mono @font-face
    rule whose file has a glyph for it. Anything else changes font in mono text
    without notice. Fail too on an entry of `inter_in_mono` that the site does
    not use or that such a rule covers, and on a rule whose file does not have
    the SHA-256 that MONO_SHA256 gives. Fail on a --font-mono that names Inter
    itself and, while `inter_in_mono` has entries, unless --font-mono names
    "Inter in Mono" right after IBM Plex Mono and that family's one @font-face
    rule has Inter 400's file and exactly `inter_in_mono` as its
    unicode-range."""
    cps = collect_codepoints(html_dir)
    covered: dict[int, set[int]] = {weight: set() for weight in MONO_STYLES}
    sheets = [css for _, css in css_snippets(html_dir)]
    blocks = {b for css in sheets for b in _FONT_FACE.findall(css)}
    stand_ins: list[dict[str, str]] = []
    for block in sorted(blocks):
        rule = {
            name.strip().lower(): value.strip()
            for name, _, value in (d.partition(":") for d in block.split(";"))
        }
        family = rule.get("font-family", "").strip("\"'").lower()
        if family == "inter in mono":
            stand_ins.append(rule)
        if family != "ibm plex mono":
            continue
        weight = int(rule["font-weight"])
        url = _URL.search(rule.get("src", ""))
        if weight not in MONO_STYLES or url is None:
            sys.exit(f"unexpected IBM Plex Mono @font-face rule: {block}")
        # Without one, the browser fetches the file on every page.
        if "unicode-range" not in rule:
            sys.exit(f"{url[1]}: its @font-face rule has no unicode-range")
        path = pathlib.Path(html_dir) / url[1].lstrip("/")
        expected = f"IBMPlexMono-{MONO_STYLES[weight]}-"
        if not path.name.startswith(expected) or not path.is_file():
            sys.exit(f"{url[1]}: the weight {weight} rule needs an {expected}* file")
        subset = path.name.removeprefix(expected).partition(".")[0]
        if _sha256(path) != MONO_SHA256[weight].get(subset):
            sys.exit(
                f"{url[1]}: its SHA-256 is not the one MONO_SHA256 has for IBM's "
                f"{subset} file at weight {weight} (see fonts/README.md)",
            )
        cmap = _cmap(TTFont(path))
        covered[weight] |= cps & cmap.keys() & _codepoints(rule["unicode-range"])
    problems = [
        f"no IBM Plex Mono @font-face rule in main.css draws these characters at "
        f"weight {weight}: {_names(cps - have - inter_in_mono)}. Add them to "
        "INTER_IN_MONO in fonts/build.py, so that Inter draws them in mono text, "
        "or commit the IBM file whose range has them"
        for weight, have in covered.items()
        if cps - have - inter_in_mono
    ]
    if unused := inter_in_mono - cps:
        problems.append(
            f"INTER_IN_MONO lists characters the site does not use: {_names(unused)}",
        )
    if drawn := inter_in_mono & set().union(*covered.values()):
        problems.append(
            f"INTER_IN_MONO lists characters IBM Plex Mono draws: {_names(drawn)}",
        )
    stacks = [
        [family.strip(" \"'").lower() for family in stack.split(",")]
        for css in sheets
        for stack in _MONO_STACK.findall(css)
    ]
    if any("inter" in stack for stack in stacks):
        problems.append(
            "--font-mono in main.css names Inter, which would draw all mono text "
            'while IBM Plex Mono is loading or missing; name "Inter in Mono"',
        )
    if inter_in_mono and (
        not stacks
        or any(stack[:2] != ["ibm plex mono", "inter in mono"] for stack in stacks)
    ):
        problems.append(
            '--font-mono in main.css does not name "Inter in Mono" right after '
            "IBM Plex Mono, so a system font draws the characters in INTER_IN_MONO",
        )
    if (inter_in_mono or stand_ins) and not (
        len(stand_ins) == 1 and _is_stand_in(stand_ins[0], inter_in_mono)
    ):
        problems.append(
            'main.css needs one "Inter in Mono" @font-face rule, with the file of '
            "Inter 400 (inter-400.woff2) and a unicode-range of exactly the "
            f"characters in INTER_IN_MONO: {_names(inter_in_mono)}",
        )
    if problems:
        sys.exit(
            "FONT CHECK FAILED (see fonts/README.md):\n"
            + "\n".join(f"  {problem}" for problem in problems),
        )


def _is_stand_in(rule: dict[str, str], inter_in_mono: frozenset[int]) -> bool:
    """Whether an @font-face rule gives Inter 400 for exactly `inter_in_mono`."""
    url = _URL.search(rule.get("src", ""))
    return (
        url is not None
        # The name before Hugo's fingerprint.
        and url[1].rpartition("/")[2].partition(".")[0] == "inter-400"
        and "unicode-range" in rule
        and _codepoints(rule["unicode-range"]) == inter_in_mono
    )


def _names(codepoints: set[int] | frozenset[int]) -> str:
    return ", ".join(f"U+{c:04X}" for c in sorted(codepoints))


def _subsetter() -> Subsetter:
    opt = Options()
    opt.flavor = "woff2"
    opt.layout_features = LAYOUT_FEATURES
    # Keep the full name table for license identification. fontTools accepts the
    # "*" wildcard at runtime, though its stub types name_IDs as list[int].
    opt.name_IDs = ["*"]  # ty: ignore[invalid-assignment]
    opt.drop_tables = [*opt.drop_tables, "meta"]  # not web-relevant; drop quietly
    return Subsetter(options=opt)


def build_assets(
    html_dir: str,
    out_fonts: pathlib.Path,
    favicon: pathlib.Path,
    *,
    announce: bool,
) -> int:
    """Generate every published font asset at caller-selected paths."""
    cps = collect_codepoints(html_dir)
    unkept = {
        tag: where
        for tag, where in enabled_features(html_dir).items()
        if tag not in LAYOUT_FEATURES
    }
    if unkept:
        sys.exit(
            "the rendered site switches on OpenType features that LAYOUT_FEATURES "
            "drops from the subsets, so the CSS would do nothing:\n"
            + "".join(f"  {tag}  {where}\n" for tag, where in sorted(unkept.items()))
            + "add them to LAYOUT_FEATURES in fonts/build.py, then run `make fonts`",
        )
    if announce:
        print(f"building fonts for {len(cps)} codepoints derived from {html_dir}")
    out_fonts.mkdir(parents=True, exist_ok=True)
    # Load and validate every font before saving any of them, so a glyph
    # missing from one weight aborts the build without leaving the others
    # already overwritten (a partially regenerated site/assets/fonts/).
    fonts: list[tuple[TTFont, str]] = []
    for ttf, out in WEIGHTS:
        # recalcTimestamp=False keeps the source's head.modified instead of
        # stamping "now", so the output woff2 are byte-reproducible.
        font = TTFont(ttf, recalcTimestamp=False)
        # The subsetter drops unmapped codepoints silently, which would ship
        # as a silent fallback to the system font for that character. Inter is
        # held to the whole set — a deliberate over-approximation, since the
        # HTML scan cannot tell prose from code, so a glyph only IBM Plex Mono
        # has (box drawing in a code sample, say) fails here too.
        missing = cps - _cmap(font).keys()
        if missing:
            names = ", ".join(f"U+{c:04X}" for c in sorted(missing))
            sys.exit(f"{ttf.name}: no glyph for {names}, which the site uses")
        fonts.append((font, out))
    for font, out in fonts:
        ss = _subsetter()
        ss.populate(unicodes=cps)
        ss.subset(font)
        font.flavor = "woff2"
        font.save(out_fonts / out)
        if announce:
            print(f"  {out:28} {(out_fonts / out).stat().st_size:>7} bytes")
    for src, out in LICENSES:
        (out_fonts / out).write_bytes(src.read_bytes())
    _favicon(favicon)
    if announce:
        print("  favicon.svg (outlined paths)")
    return len(cps)


def build(html_dir: str) -> None:
    build_assets(html_dir, OUT_FONTS, FAVICON, announce=True)


def seed_placeholders(out_fonts: pathlib.Path) -> list[pathlib.Path]:
    """Create an empty file for each published woff2 the checkout lacks.

    The site render in `make fonts` fingerprints every woff2 the templates
    reference, so a face added to WEIGHTS and main.css together would fail that
    render before the build could produce it. The build then overwrites every
    placeholder; should it abort first, they linger as empty files that
    `make check-fonts` reports until `make fonts` succeeds."""
    out_fonts.mkdir(parents=True, exist_ok=True)
    seeded = []
    for _, out in WEIGHTS:
        path = out_fonts / out
        if not path.exists():
            path.touch()
            seeded.append(path)
    return seeded


def seed() -> None:
    for path in seed_placeholders(OUT_FONTS):
        print(
            f"seeded empty {path.relative_to(REPO)} so the render can fingerprint "
            "it; the build overwrites it",
        )


def _favicon(path: pathlib.Path) -> None:
    """Outline 'gcv' (Inter SemiBold) to SVG paths — no font dependency."""
    font = TTFont(FAVICON_SRC)
    scale = 21.0 / font["head"].unitsPerEm  # ty: ignore[missing-attribute]
    cmap, gs, hmtx = _cmap(font), font.getGlyphSet(), font["hmtx"]
    names = [cmap[ord(c)] for c in "gcv"]
    penx, x = [], 0.0
    for n in names:
        penx.append(x)
        x += hmtx[n][0] * scale + -1.2  # advance + letter-spacing
    bounds = BoundsPen(gs)
    for n, px in zip(names, penx, strict=True):
        gs[n].draw(TransformPen(bounds, Transform(scale, 0, 0, -scale, px, 0)))
    if bounds.bounds is None:
        sys.exit("favicon: glyphs produced empty bounds")
    x0, y0, x1, y1 = bounds.bounds
    tx, ty = 32.0 - (x0 + x1) / 2.0, 34.0 - (y0 + y1) / 2.0  # center at (32,34)
    pen = SVGPathPen(gs, ntos=lambda v: format(round(v, 2) + 0, "g"))
    for n, px in zip(names, penx, strict=True):
        gs[n].draw(TransformPen(pen, Transform(scale, 0, 0, -scale, px + tx, ty)))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">\n'
        '  <rect width="64" height="64" rx="14" fill="#23262b"/>\n'
        f'  <path d="{pen.getCommands()}" fill="#ffffff"/>\n'
        "</svg>\n",
        encoding="utf-8",
    )


def _sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compare_assets(
    expected_fonts: pathlib.Path,
    expected_favicon: pathlib.Path,
    actual_fonts: pathlib.Path,
    actual_favicon: pathlib.Path,
) -> list[str]:
    """Return every missing or byte-different generated asset."""
    pairs = [
        *(
            (expected_fonts / name, actual_fonts / name)
            for name in GENERATED_FONT_FILES
        ),
        (expected_favicon, actual_favicon),
    ]
    problems = []
    for expected, actual in pairs:
        if not actual.is_file():
            problems.append(f"{actual.name}: missing")
        elif expected.read_bytes() != actual.read_bytes():
            problems.append(
                f"{actual.name}: committed sha256 {_sha256(actual)} "
                f"!= regenerated sha256 {_sha256(expected)}",
            )
    return problems


def check(html_dir: str) -> None:
    with tempfile.TemporaryDirectory(prefix="gitcalver-fonts-") as tmp:
        root = pathlib.Path(tmp)
        expected_fonts = root / "fonts"
        expected_favicon = root / "favicon.svg"
        used_count = build_assets(
            html_dir,
            expected_fonts,
            expected_favicon,
            announce=False,
        )
        problems = compare_assets(
            expected_fonts,
            expected_favicon,
            OUT_FONTS,
            FAVICON,
        )
    require_mono_coverage(html_dir, INTER_IN_MONO)
    if problems:
        print(
            "FONT CHECK FAILED — committed generated assets differ from the "
            "pinned build; run `make fonts` and commit the result:",
        )
        for p in problems:
            print("  " + p)
        sys.exit(1)
    print(
        "font check OK — committed Inter fonts and favicon exactly match the "
        f"pinned build, and of {used_count} used codepoints IBM Plex Mono covers "
        f"all but the {len(INTER_IN_MONO)} that INTER_IN_MONO leaves to Inter",
    )


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["seed"]:
            seed()
        case ["build", html_dir]:
            build(html_dir)
        case ["check", html_dir]:
            check(html_dir)
        case _:
            sys.exit(__doc__)

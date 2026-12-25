# Copyright © 2026 Michael Shields
# SPDX-License-Identifier: MIT
"""Prove the generated-asset comparison catches font and favicon tampering,
that a codepoint no vendored font covers or an OpenType feature the subsets
drop fails the build instead of shipping, that seeding creates only the
placeholders a new face needs, and that a changed IBM Plex Mono file, a
character neither drawn by an IBM Plex Mono rule nor listed for Inter, a stale
entry in that list, a mono font stack that names Inter or lacks "Inter in Mono"
second, or an "Inter in Mono" rule that differs from the list, fails the
check."""

import pathlib
import sys
import tempfile
from typing import TYPE_CHECKING

from fonts import build

if TYPE_CHECKING:
    from collections.abc import Callable


def matching_assets(
    root: pathlib.Path,
) -> tuple[pathlib.Path, pathlib.Path, pathlib.Path, pathlib.Path]:
    expected_fonts = root / "expected" / "fonts"
    actual_fonts = root / "actual" / "fonts"
    expected_fonts.mkdir(parents=True)
    actual_fonts.mkdir(parents=True)
    for name in build.GENERATED_FONT_FILES:
        content = f"generated {name}\n".encode()
        (expected_fonts / name).write_bytes(content)
        (actual_fonts / name).write_bytes(content)
    expected_favicon = root / "expected" / "favicon.svg"
    actual_favicon = root / "actual" / "favicon.svg"
    expected_favicon.write_bytes(b"<svg>generated</svg>\n")
    actual_favicon.write_bytes(expected_favicon.read_bytes())
    return expected_fonts, expected_favicon, actual_fonts, actual_favicon


def require_single_problem(
    problems: list[str],
    expected_name: str,
) -> None:
    if len(problems) != 1 or not problems[0].startswith(f"{expected_name}:"):
        sys.exit(
            f"tamper test failed: expected one {expected_name} mismatch, "
            f"got {problems!r}",
        )


def require_exit(what: str, needle: str, run: Callable[[], object]) -> None:
    """`run` must abort through sys.exit with `needle` in its message."""
    try:
        run()
    except SystemExit as exit_:
        if needle not in str(exit_.code):
            sys.exit(f"{what} test failed: unexpected exit {exit_.code!r}")
    else:
        sys.exit(f"{what} test failed: nothing aborted")


def page(root: pathlib.Path, body: str) -> str:
    """A one-page rendered site holding `body`, as build_assets takes it."""
    html_dir = root / "html"
    html_dir.mkdir(parents=True)
    (html_dir / "index.html").write_text(body, encoding="utf-8")
    return str(html_dir)


def build_of(root: pathlib.Path, body: str) -> Callable[[], int]:
    return lambda: build.build_assets(
        page(root, body),
        root / "fonts",
        root / "favicon.svg",
        announce=False,
    )


def require_feature_mapping(root: pathlib.Path) -> None:
    """Style elements and attributes both count; a feature switched off, or a
    keyword that only switches one off, does not; alternates are refused.
    Property names and font-variant-* keywords match case-insensitively, a
    multi-word longhand like font-variant-east-asian is recognized, and a
    feature-settings value needs no space before its on/off/integer state."""
    found = build.enabled_features(
        page(
            root / "mapping",
            '<style>p{font-feature-settings:"liga" 0,"ss01" 1,"cv01"1;'
            "Font-Variant-Numeric:Tabular-Nums;"
            "font-variant-east-asian:jis78}</style>"
            '<span style="font-variant-caps:all-small-caps;'
            'font-variant-ligatures:no-contextual">x</span>',
        ),
    )
    if set(found) != {"ss01", "cv01", "tnum", "jp78", "c2sc", "smcp"}:
        sys.exit(f"feature mapping test failed: {found!r}")
    require_exit(
        "alternates",
        "font-variant-alternates",
        lambda: build.enabled_features(
            page(
                root / "alternates",
                "<style>p{font-variant-alternates:stylistic(x)}</style>",
            ),
        ),
    )


def require_seed_only_missing(root: pathlib.Path) -> None:
    """Seeding creates exactly the absent woff2, empty, and touches nothing else."""
    fonts = root / "fonts"
    fonts.mkdir(parents=True)
    present = fonts / build.WEIGHTS[0][1]
    present.write_bytes(b"real")
    seeded = build.seed_placeholders(fonts)
    if (
        seeded != [fonts / out for _, out in build.WEIGHTS[1:]]
        or any(p.stat().st_size for p in seeded)
        or present.read_bytes() != b"real"
    ):
        sys.exit(f"seed test failed: {seeded!r}")
    if build.seed_placeholders(fonts):
        sys.exit("seed test failed: a second run seeded again")


def mono_face(
    weight: int,
    name: str,
    ranges: str | None,
) -> str:
    """An @font-face rule in the form the minified site carries."""
    unicode_range = f";unicode-range:{ranges}" if ranges else ""
    return (
        f"@font-face{{font-family:ibm plex mono;font-weight:{weight};"
        f'src:url(/fonts/{name}.woff2)format("woff2"){unicode_range}}}'
    )


def stand_in(ranges: str | None, name: str = "inter-400") -> str:
    """The "Inter in Mono" @font-face rule, with a fingerprinted URL."""
    unicode_range = f";unicode-range:{ranges}" if ranges else ""
    return (
        "@font-face{font-family:inter in mono;font-weight:400;"
        f'src:url(/fonts/{name}.0a1b.woff2)format("woff2"){unicode_range}}}'
    )


def require_mono_coverage(root: pathlib.Path) -> None:
    """The committed files cover ASCII through their ranges, and the exception
    list excuses an arrow; a missing rule or range, a wrong or changed file, a
    character neither covered nor listed, a stale list entry, a mono font stack
    that names Inter or lacks "Inter in Mono" second, or an "Inter in Mono"
    rule that differs from the list, fails."""
    latin1 = "U+20-7E,U+A0-FF"
    good = {
        weight: mono_face(weight, f"IBMPlexMono-{style}-Latin1", latin1)
        for weight, style in build.MONO_STYLES.items()
    }
    arrow = frozenset({0x2192})
    good_stack = '"IBM Plex Mono","Inter in Mono",monospace'

    def check(
        case: str,
        faces: dict[int, str],
        text: str = "→",
        listed: frozenset[int] = arrow,
        changed: str = "",
        stack: str = good_stack,
        inter: str | None = None,
    ) -> None:
        if inter is None:
            inter = stand_in(",".join(f"U+{c:X}" for c in sorted(listed)))
        css = "".join(faces.values()) + inter + f":root{{--font-mono:{stack}}}"
        html_dir = page(root / case, f"<style>{css}</style><p>{text}</p>")
        fonts = pathlib.Path(html_dir) / "fonts"
        fonts.mkdir()
        for source in build.OUT_FONTS.glob("IBMPlexMono-*.woff2"):
            extra = b"\0" if source.name == changed else b""
            (fonts / source.name).write_bytes(source.read_bytes() + extra)
        build.require_mono_coverage(html_dir, listed)

    check("good", good)
    broken_faces = {
        "no-rule": (
            {400: good[400], 600: good[600]},
            "weight 500: U+0020",
        ),
        "no-range": (
            good | {500: mono_face(500, "IBMPlexMono-Medium-Latin1", None)},
            "no unicode-range",
        ),
        "wrong-range": (
            good | {600: mono_face(600, "IBMPlexMono-SemiBold-Latin1", "U+21??")},
            "weight 600: U+0020",
        ),
        "wrong-file": (
            good | {500: mono_face(500, "IBMPlexMono-Regular-Latin1", latin1)},
            "needs an IBMPlexMono-Medium-",
        ),
    }
    for case, (faces, needle) in broken_faces.items():
        require_exit(case, needle, lambda c=case, f=faces: check(c, f))
    require_exit("unlisted", "U+2081", lambda: check("unlisted", good, "→₁"))
    claims_more = good | {
        400: mono_face(400, "IBMPlexMono-Regular-Latin1", f"{latin1},U+2081"),
    }
    require_exit(
        "no-glyph",
        "weight 400: U+2081",
        lambda: check("no-glyph", claims_more, "→₁"),
    )
    require_exit(
        "unused-entry",
        "does not use: U+2500",
        lambda: check("unused-entry", good, listed=arrow | {0x2500}),
    )
    require_exit(
        "covered-entry",
        "IBM Plex Mono draws: U+0041",
        lambda: check("covered-entry", good, listed=arrow | {0x41}),
    )
    broken_stacks = {
        "no-stand-in": ('"IBM Plex Mono",monospace', 'not name "Inter in Mono"'),
        "inter-itself": (f"{good_stack},Inter", "names Inter,"),
    }
    for case, (stack, needle) in broken_stacks.items():
        require_exit(case, needle, lambda c=case, s=stack: check(c, good, stack=s))
    broken_stand_ins = {
        "stand-in-missing": "",
        "stand-in-no-range": stand_in(None),
        "stand-in-gains": stand_in("U+2192-2193"),
        "stand-in-wrong-file": stand_in("U+2192", "inter-400-italic"),
        "stand-in-twice": stand_in("U+2192") + stand_in("U+2192", "inter-500"),
    }
    for case, rules in broken_stand_ins.items():
        require_exit(
            case,
            'one "Inter in Mono" @font-face rule',
            lambda c=case, r=rules: check(c, good, inter=r),
        )
    require_exit(
        "stand-in-loses",
        'one "Inter in Mono" @font-face rule',
        lambda: check(
            "stand-in-loses",
            good,
            text="→₁",
            listed=arrow | {0x2081},
            inter=stand_in("U+2192"),
        ),
    )
    require_exit(
        "changed-file",
        "MONO_SHA256",
        lambda: check("changed-file", good, changed="IBMPlexMono-Medium-Latin1.woff2"),
    )


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="gitcalver-font-test-") as tmp:
        root = pathlib.Path(tmp)
        # U+1F600 is in no font the site has.
        require_exit(
            "missing-glyph",
            "U+1F600",
            build_of(root / "missing-glyph", "<p>\U0001f600</p>"),
        )
        # tabular-nums stands for tnum, which LAYOUT_FEATURES drops.
        require_exit(
            "unkept-feature",
            "tnum",
            build_of(
                root / "unkept-feature",
                "<style>p{font-variant-numeric:tabular-nums}</style><p>1</p>",
            ),
        )
        require_feature_mapping(root)
        require_seed_only_missing(root / "seed")
        require_mono_coverage(root / "mono")

        paths = matching_assets(root)
        if build.compare_assets(*paths):
            sys.exit("tamper test failed: identical generated assets did not match")

        font = paths[2] / build.GENERATED_FONT_FILES[0]
        font.write_bytes(font.read_bytes() + b"tampered")
        require_single_problem(build.compare_assets(*paths), font.name)

        paths = matching_assets(root / "favicon-case")
        paths[3].write_bytes(b"<svg>tampered</svg>\n")
        require_single_problem(build.compare_assets(*paths), paths[3].name)

    print("font tamper, glyph, feature, seed, and coverage tests OK")


if __name__ == "__main__":
    main()

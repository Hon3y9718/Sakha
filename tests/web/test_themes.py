"""Acceptance tests for the style sheets: themes, contrast, no remote files (WRD 3, 4)."""

import re
import tomllib
from pathlib import Path

import pytest

from agentos.web.shell import THEMES
from tests.server.harness import serving
from tests.web.test_app import OPTIONS, get

pytestmark = pytest.mark.anyio

STATIC = Path(__file__).parents[2] / "src/agentos/web/static"
THEMES_CSS = (STATIC / "themes.css").read_text(encoding="utf-8")
SHARED_CSS = (STATIC / "agentos.css").read_text(encoding="utf-8")
SHEETS = {"themes.css": THEMES_CSS, "agentos.css": SHARED_CSS}
COLOURS = (
    "bg", "surface", "side", "text", "muted", "rule", "strong", "accent", "on-accent", "ok",
    "warn", "danger", "code",
)  # fmt: skip
OTHER = (
    "font-ui", "font-display", "font-detail", "root", "fs", "lh", "measure", "tap", "h-weight",
    "h-size", "h-track", "radius", "radius-sm", "btn-radius", "border-w", "gap", "pad",
    "label-case", "label-track", "shadow", "motion", "wm-case", "wm-weight", "wm-track",
    "wm-suffix", "wm-b-style", "wm-b-color",
)  # fmt: skip
# foreground, background, the least ratio: text 4.5, control borders and focus rings 3
PAIRS = (
    ("text", "bg", 4.5), ("text", "surface", 4.5), ("text", "side", 4.5), ("text", "code", 4.5),
    ("muted", "bg", 4.5), ("muted", "surface", 4.5), ("muted", "side", 4.5), ("muted", "code", 4.5),
    ("accent", "bg", 4.5), ("accent", "side", 4.5), ("accent", "code", 4.5),
    ("on-accent", "accent", 4.5), ("bg", "warn", 4.5), ("ok", "surface", 4.5),
    ("warn", "surface", 4.5), ("danger", "surface", 4.5), ("danger", "bg", 4.5),
    ("warn", "side", 4.5), ("strong", "bg", 3.0), ("strong", "surface", 3.0),
    ("strong", "side", 3.0), ("accent", "bg", 3.0), ("accent", "surface", 3.0),
    ("accent", "side", 3.0),
)  # fmt: skip


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def blocks() -> dict[str, str]:
    found = re.findall(r'html\[data-theme="([^"]*)"\]\{(.*?)\n\}', THEMES_CSS, re.S)
    return dict(found)


def luminance(colour: str) -> float:
    parts = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_wrd_3_exactly_the_eight_themes_have_a_block() -> None:
    assert sorted(blocks()) == sorted(THEMES)
    assert len(THEMES) == 8
    assert ':root,html[data-theme="concierge"]{' in THEMES_CSS  # the default before any choice


@pytest.mark.parametrize("theme", THEMES)
def test_wrd_3_every_theme_defines_every_token(theme: str) -> None:
    body = blocks()[theme]
    defined = set(re.findall(r"--([a-z-]+):", body))
    assert [t for t in (*COLOURS, *OTHER) if t not in defined] == []


@pytest.mark.parametrize("theme", THEMES)
def test_wrd_3_colour_tokens_are_light_dark_pairs_of_hex_colours(theme: str) -> None:
    body = blocks()[theme]
    for token in COLOURS:
        assert re.search(rf"--{token}:light-dark\(#[0-9a-f]{{6}},#[0-9a-f]{{6}}\)", body), token


def test_wrd_3_the_mode_sets_the_colour_scheme_and_system_sets_nothing() -> None:
    assert 'html[data-mode="light"]{color-scheme:light}' in THEMES_CSS
    assert 'html[data-mode="dark"]{color-scheme:dark}' in THEMES_CSS
    assert 'data-mode="system"' not in THEMES_CSS + SHARED_CSS


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("mode", [0, 1], ids=["light", "dark"])
def test_wrd_3_every_contrast_pair_passes_in_all_sixteen_variants(theme: str, mode: int) -> None:
    body = blocks()[theme]
    colour = {
        name: pair[mode]
        for name, *pair in re.findall(
            r"--([a-z-]+):light-dark\((#[0-9a-f]{6}),(#[0-9a-f]{6})\)", body
        )
    }
    failing = [
        (fg, bg, ratio(colour[fg], colour[bg]))
        for fg, bg, need in PAIRS
        if ratio(colour[fg], colour[bg]) < need
    ]
    assert failing == []


def test_wrd_4_the_sheets_have_no_import_no_other_host_and_no_inter() -> None:
    for name, sheet in SHEETS.items():
        assert "@import" not in sheet, name
        assert not re.search(r"https?:|//", sheet), name
        assert not re.search(r"\binter\b", sheet, re.I), name


def test_wrd_4_every_font_and_character_file_is_listed_and_served() -> None:
    listed = {
        f["path"]
        for package in tomllib.loads((STATIC.parent / "vendored.toml").read_text())["package"]
        for f in package["file"]
    }
    for name, sheet in SHEETS.items():
        for address in re.findall(r'url\("?([^")]+)"?\)', sheet):
            assert address.startswith("/static/vendor/"), (name, address)
            relative = address.removeprefix("/static/vendor/")
            assert relative in listed, (name, address)
            assert (STATIC / "vendor" / relative).is_file(), (name, address)


async def test_wrd_4_the_sheets_and_each_file_in_them_are_served(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        for name, sheet in SHEETS.items():
            response = await get(server, f"/static/{name}")
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/css")
            for address in set(re.findall(r'url\("?([^")]+)"?\)', sheet)):
                assert (await get(server, address)).status_code == 200, address


def test_wrd_4_every_animation_is_scaled_by_motion_and_switched_off_for_reduced_motion() -> None:
    assert re.search(
        r"@media\(prefers-reduced-motion:reduce\)\{[^}]*animation:none!important", SHARED_CSS
    )
    for declaration in re.findall(r"(?:animation|transition):[^;}]*", SHARED_CSS):
        assert "var(--motion)" in declaration or "none" in declaration, declaration
    assert "--motion:0" in blocks()["clear"]

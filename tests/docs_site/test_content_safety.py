"""No secrets, personal paths or hidden characters in the site (docs/PLAN.md, DOC-5)."""

import re
import unicodedata

from tests.docs_site.site_files import site_files

SECRET_SHAPES = [
    r"sk-[A-Za-z0-9_-]{8,}",
    r"AIza[0-9A-Za-z_-]{10,}",
    r"gh[pousr]_[A-Za-z0-9]{10,}",
    r"\b[0-9a-fA-F]{40,}\b",
    r"\b[A-Za-z0-9+/_-]{40,}={0,2}(?![A-Za-z0-9+/_-])",
]
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
FAKE_DOMAINS = {"example.com", "example.org"}


def test_doc_5_the_site_files_exist_to_be_checked() -> None:
    assert len(site_files()) > 20


def test_doc_5_no_secret_shaped_strings_personal_paths_or_emails() -> None:
    problems: list[str] = []
    for path in site_files():
        text = path.read_text(encoding="utf-8")
        name = path.name
        for shape in SECRET_SHAPES:
            # Long URLs are not tokens.
            if re.search(shape, re.sub(r"https?://\S+", "", text)):
                problems.append(f"{name}: secret-shaped string {shape}")
        if "/Users/" in text:
            problems.append(f"{name}: /Users/")
        for email in EMAIL.findall(text):
            if email.split("@")[-1].lower() not in FAKE_DOMAINS and "@astrojs" not in email:
                problems.append(f"{name}: email {email}")
    assert problems == []


def test_doc_5_no_invisible_or_bidi_characters() -> None:
    bad: list[str] = []
    for path in site_files():
        for char in path.read_text(encoding="utf-8"):
            if unicodedata.category(char) in {"Cf", "Zl", "Zp"} or char == "\ufeff":
                bad.append(f"{path.name}: U+{ord(char):04X}")
    assert bad == []

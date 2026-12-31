"""Pages of the documentation site (docs/PLAN.md, DOC-2, DOC-7)."""

import re
from pathlib import Path

import pytest

from tests.docs_site.site_files import page_files, page_slug, sidebar_slugs, split_frontmatter

SLUGS = {page_slug(path) for path in page_files()}
LINK = re.compile(r"\]\((/[^)\s#]*)")


def test_doc_2_every_sidebar_entry_has_a_page_and_every_page_is_in_the_sidebar() -> None:
    sidebar = sidebar_slugs()
    assert len(sidebar) == len(set(sidebar))
    assert set(sidebar) == SLUGS - {"index"}


def test_doc_2_every_internal_link_resolves_to_a_page() -> None:
    broken: list[str] = []
    for path in page_files():
        for target in LINK.findall(path.read_text(encoding="utf-8")):
            slug = target.strip("/") or "index"
            if slug not in SLUGS:
                broken.append(f"{page_slug(path)} -> {target}")
    assert broken == []


@pytest.mark.parametrize("path", page_files(), ids=page_slug)
def test_doc_7_a_page_opens_with_a_summary_and_ends_with_next(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    body = split_frontmatter(text)
    blocks = [block.strip() for block in body.split("\n\n") if block.strip()]
    summary = [block for block in blocks if not block.startswith(("#", ":::", "import "))]
    assert summary, "no summary paragraph"
    assert re.search(r"^## Next\s*$", body, re.MULTILINE)
    assert body.split("## Next")[-1].strip() != ""
    assert "personal assistant" not in text.lower()

"""Shared readers for the documentation site tests: files only, the Astro build is not run."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "docs-site"
PAGES = SITE / "src" / "content" / "docs"
SKIPPED_DIRS = {"node_modules", "dist", ".astro"}


def site_files() -> list[Path]:
    """Every file of the site except dependencies, build output and the lock file."""
    return [
        path
        for path in sorted(SITE.rglob("*"))
        if path.is_file()
        and not SKIPPED_DIRS.intersection(path.relative_to(SITE).parts)
        and path.name != "package-lock.json"
    ]


def page_files() -> list[Path]:
    return sorted(PAGES.rglob("*.md"))


def sidebar_slugs() -> list[str]:
    config = (SITE / "astro.config.mjs").read_text(encoding="utf-8")
    return re.findall(r"slug:\s*'([^']+)'", config)


def page_slug(path: Path) -> str:
    return path.relative_to(PAGES).with_suffix("").as_posix()


def split_frontmatter(text: str) -> str:
    """The page body without its frontmatter block."""
    match = re.match(r"---\n.*?\n---\n", text, re.DOTALL)
    return text[match.end() :] if match else text

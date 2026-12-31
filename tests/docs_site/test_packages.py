"""The site depends on two packages only, with a lock file (docs/PLAN.md, DOC-8)."""

import json
import re
from typing import Any, cast

from tests.docs_site.site_files import SITE


def test_doc_8_only_astro_and_starlight_at_exact_versions() -> None:
    package = cast(dict[str, Any], json.loads((SITE / "package.json").read_text(encoding="utf-8")))
    assert package.get("devDependencies", {}) == {}
    dependencies = cast(dict[str, str], package["dependencies"])
    assert set(dependencies) == {"astro", "@astrojs/starlight"}
    for version in dependencies.values():
        assert re.fullmatch(r"\d+\.\d+\.\d+", version), version


def test_doc_8_the_lock_file_is_committed_and_has_no_sharp() -> None:
    lock = (SITE / "package-lock.json").read_text(encoding="utf-8")
    assert '"packages"' in lock
    assert "sharp" not in lock
    assert "@img/" not in lock

"""Hosting of the documentation site (docs/PLAN.md, DOC-1, DOC-10)."""

import json
import re
import tomllib
from typing import Any, cast

import yaml

from tests.docs_site.site_files import ROOT, SITE

WORKFLOW_PATH = ROOT / ".github" / "workflows" / "docs.yml"
WORKFLOW = cast(dict[str, Any], yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8")))
JOBS = cast(dict[str, dict[str, Any]], WORKFLOW["jobs"])
# PyYAML reads the key `on` as True.
TRIGGERS = cast(dict[str, Any], cast(dict[Any, Any], WORKFLOW)[True])


def test_doc_1_pull_requests_build_the_site_without_deploying() -> None:
    assert TRIGGERS["pull_request"]["paths"] == ["docs-site/**", ".github/workflows/docs.yml"]
    deploy = JOBS["deploy"]
    assert deploy["if"] == "github.event_name == 'push'"
    assert deploy["needs"] == "build"
    uses = [str(step.get("uses", "")) for step in JOBS["build"]["steps"]]
    assert not any("deploy-pages" in item for item in uses)


def test_doc_1_the_site_deploys_only_on_a_push_to_main_for_docs_site() -> None:
    assert TRIGGERS["push"] == {"branches": ["main"], "paths": ["docs-site/**"]}
    assert set(TRIGGERS) == {"pull_request", "push"}
    assert JOBS["deploy"]["environment"]["name"] == "github-pages"


def test_doc_1_only_the_deploy_job_can_write_pages() -> None:
    assert WORKFLOW["permissions"] == {"contents": "read"}
    assert "permissions" not in JOBS["build"]
    assert JOBS["deploy"]["permissions"] == {"pages": "write", "id-token": "write"}


def test_doc_1_every_action_is_pinned_by_full_sha_with_a_version_comment() -> None:
    lines = [
        line for line in WORKFLOW_PATH.read_text(encoding="utf-8").splitlines() if "uses:" in line
    ]
    assert len(lines) >= 5
    for line in lines:
        assert re.search(r"uses: [\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+$", line.strip()), line


def test_doc_1_the_custom_domain_and_site_url_are_set() -> None:
    assert (SITE / "public" / "CNAME").read_text(encoding="utf-8") == "docs.sakha.dev"
    config = (SITE / "astro.config.mjs").read_text(encoding="utf-8")
    assert "site: 'https://docs.sakha.dev'" in config
    assert "base: '/'" in config


def test_doc_10_the_python_wheel_and_the_npm_launcher_do_not_ship_the_site() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "docs-site" not in json.dumps(pyproject.get("tool", {}).get("uv", {}))
    assert "docs-site" not in json.dumps(pyproject.get("build-system", {}))
    launcher = json.loads((ROOT / "npm" / "package.json").read_text(encoding="utf-8"))
    assert not [item for item in launcher["files"] if "docs-site" in item or item in {".", "../"}]

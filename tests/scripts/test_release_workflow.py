"""Tests for the publishing jobs in the CI workflow (docs/PLAN.md, INS-6, INS-9)."""

import re
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
TEXT = (ROOT / ".github/workflows/ci.yml").read_text()
WORKFLOW = cast(dict[str, Any], yaml.safe_load(TEXT))
JOBS = cast(dict[str, dict[str, Any]], WORKFLOW["jobs"])
PUBLISH = ["pypi", "npm"]

INSTALL_URL = "https://github.com/Sakha-AI/Sakha/releases/download/v0.0.2/install.sh"
KNOWN_INSTALL_COMMANDS = {
    f"curl -fsSL {INSTALL_URL} | sh",
    f"curl -fsSL {INSTALL_URL} -o install.sh",
    "sh install.sh",
    "uv tool install sakha",
    "pipx install sakha",
    "brew install Sakha-AI/sakha/sakha",
    "npm i -g @sakha-ai/sakha",
    "uv tool upgrade sakha",
    "uv tool uninstall sakha",
    "pipx upgrade sakha",
    "pipx uninstall sakha",
    "brew upgrade sakha",
    "brew uninstall sakha",
    "npm update -g @sakha-ai/sakha",
    "npm uninstall -g @sakha-ai/sakha",
}


def steps_text(job: str) -> str:
    return "\n".join(str(step.get("run", "")) for step in JOBS[job]["steps"])


@pytest.mark.parametrize("job", PUBLISH)
def test_ins_6_publishing_runs_only_for_tags_after_the_build_and_the_owner(job: str) -> None:
    assert "github.ref_type == 'tag'" in JOBS[job]["if"]
    assert JOBS[job]["needs"] == ["build", "release"]
    assert JOBS[job]["environment"] == "release"


def test_ins_6_the_release_job_runs_only_for_tags_and_after_the_owner_approves() -> None:
    assert "github.ref_type == 'tag'" in JOBS["release"]["if"]
    assert JOBS["release"]["environment"] == "release"


def test_ins_6_a_tag_that_differs_from_the_version_is_stopped_before_publishing() -> None:
    assert "--tag" in steps_text("build")
    assert "check_dist.py" in steps_text("build")
    assert "check_versions.py --tag" in steps_text("npm")


def test_ins_6_no_secret_or_token_is_used_anywhere() -> None:
    assert not re.search(r"secrets\.|NODE_AUTH_TOKEN|UV_PUBLISH_TOKEN|--token|--password", TEXT)


def test_ins_6_only_the_publishing_and_release_jobs_get_an_identity_token() -> None:
    assert WORKFLOW["permissions"] == {"contents": "read"}
    for name, job in JOBS.items():
        granted = job.get("permissions", {})
        assert ("id-token" in granted) == (name in [*PUBLISH, "release"]), name
    for job in PUBLISH:
        assert JOBS[job]["permissions"] == {"contents": "read", "id-token": "write"}


def test_ins_6_pypi_uses_trusted_publishing_and_npm_publishes_with_provenance() -> None:
    assert "uv publish --trusted-publishing always" in steps_text("pypi")
    assert "npm publish --provenance --access public" in steps_text("npm")


def test_ins_6_every_action_is_pinned_to_a_full_hash() -> None:
    uses = [s["uses"] for job in JOBS.values() for s in job["steps"] if "uses" in s]
    assert uses
    for ref in uses:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", ref), ref


def test_ins_9_the_readme_install_commands_are_the_known_ones() -> None:
    readme = (ROOT / "Readme.md").read_text()
    section = readme.split("\n## Install\n", 1)[1].split("\n## ", 1)[0]
    blocks = re.findall(r"```\n(.*?)```", section, re.S)
    commands = {line for block in blocks for line in block.splitlines() if line}
    assert commands == KNOWN_INSTALL_COMMANDS


@pytest.mark.parametrize("job", ["release", *PUBLISH])
def test_ins_6_a_tag_not_on_main_is_stopped_before_anything_is_published(job: str) -> None:
    steps = JOBS[job]["steps"]
    checkout = next(s for s in steps if str(s.get("uses", "")).startswith("actions/checkout@"))
    assert checkout["with"]["fetch-depth"] == 0
    assert checkout["with"]["persist-credentials"] is False
    guard = next(i for i, s in enumerate(steps) if "check_tag_on_main.sh" in str(s.get("run", "")))
    assert steps.index(checkout) < guard
    publishing = [
        i
        for i, s in enumerate(steps)
        if re.search(r"attest-build|publish|gh release", f"{s.get('uses', '')} {s.get('run', '')}")
    ]
    assert publishing
    assert guard < min(publishing)


def test_rel_4_pypi_signs_each_file_before_uploading_with_a_pinned_tool_and_no_secret() -> None:
    steps = JOBS["pypi"]["steps"]
    sign = [i for i, s in enumerate(steps) if "pypi-attestations" in str(s.get("run", ""))]
    upload = [i for i, s in enumerate(steps) if "uv publish" in str(s.get("run", ""))]
    assert len(sign) == 1
    assert len(upload) == 1
    assert sign[0] < upload[0]
    command = str(steps[sign[0]]["run"])
    assert re.search(r"pypi-attestations==\d+\.\d+\.\d+\b", command)
    assert "dist/*.whl" in command
    assert "dist/*.tar.gz" in command
    assert "sign" in command
    assert JOBS["pypi"]["permissions"] == {"contents": "read", "id-token": "write"}

"""Light tests for the release guard script (docs/PLAN.md, INS-6)."""

import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_tag_on_main.sh"
GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
    "PATH": os.environ["PATH"],
}


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True, env=GIT_ENV
    )
    return done.stdout.strip()


def make_clone(tmp_path: Path) -> Path:
    """A clone whose origin/main has one commit; returns the clone."""
    origin = tmp_path / "origin.git"
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(origin)],
        check=True,
        env=GIT_ENV,
        capture_output=True,
    )
    clone = tmp_path / "clone"
    subprocess.run(
        ["git", "clone", str(origin), str(clone)], check=True, env=GIT_ENV, capture_output=True
    )
    git(clone, "checkout", "-b", "main")
    git(clone, "commit", "--allow-empty", "-m", "one")
    git(clone, "push", "origin", "main")
    return clone


def check(clone: Path, sha: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["sh", str(SCRIPT)],
        capture_output=True,
        text=True,
        cwd=clone,
        check=False,
        env={**GIT_ENV, "GITHUB_SHA": sha},
    )


def test_ins_6_a_tagged_commit_on_main_passes(tmp_path: Path) -> None:
    clone = make_clone(tmp_path)
    assert check(clone, git(clone, "rev-parse", "HEAD")).returncode == 0


def test_ins_6_a_tagged_commit_not_on_main_is_refused(tmp_path: Path) -> None:
    clone = make_clone(tmp_path)
    git(clone, "checkout", "-b", "side")
    git(clone, "commit", "--allow-empty", "-m", "side only")
    result = check(clone, git(clone, "rev-parse", "HEAD"))
    assert result.returncode != 0
    assert "main" in result.stderr

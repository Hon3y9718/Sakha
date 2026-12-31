"""Light tests for the git and gh guard hook (.claude/hooks/guard.py): main stays the user's."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[2] / ".claude" / "hooks" / "guard.py"
spec = importlib.util.spec_from_file_location("guard", HOOK)
assert spec is not None
assert spec.loader is not None
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


def refused(command: str, branch: str = "cli", base: str | None = "cli") -> bool:
    def pr_base(_args: list[str]) -> str | None:
        return base

    return guard.check(command, branch, pr_base) is not None


@pytest.mark.parametrize(
    "command",
    [
        "git commit -m x",
        "git merge cli",
        "git add . && git commit -m x",
        "git pull",
        "git push",
        "git push origin",
    ],
)
def test_guard_nothing_changes_main_while_it_is_checked_out(command: str) -> None:
    assert refused(command, branch="main")


@pytest.mark.parametrize(
    "command",
    [
        "git push origin main",
        "git push origin HEAD:main",
        "git push origin cli:refs/heads/main",
        "git push -u origin main",
        "git push --force origin cli",
        "git push -f origin cli",
        "git push origin +cli",
        "git push origin :cli",
        "git push --delete origin cli",
        "git push --mirror origin",
        "git push upstream cli",
        "git -C /tmp/x push origin main",
        "git add . && git push origin main",
        "git add .\ngit push origin main",
        "git push origin main > /dev/null 2>&1",
        "git push origin ci:heads/main",
        "git push origin ci:refs/heads/main",
        "git push origin 'refs/heads/*:refs/heads/*'",
        "git push origin '*:*'",
        "git push origin ci:refs/tags/v1",
        "env git push origin main",
        "nohup git push origin main",
        "bash -lc 'git push origin main'",
        "git -c alias.p=push p origin HEAD:main",
        "sh -c 'git push origin main'",
        "FOO=1 git push origin main",
        "git checkout main",
        "git switch main",
        "git branch -f main cli",
        "git update-ref refs/heads/main HEAD",
    ],
)
def test_guard_main_cannot_be_reached_by_a_push_a_force_or_a_checkout(command: str) -> None:
    assert refused(command)


@pytest.mark.parametrize(
    "command",
    [
        "git commit -m 'Say git push origin main in words; and && more'",
        "git status",
        "git log --oneline origin/main",
        "git push",
        "git push -u origin cli-29-read-ranges",
        "git push origin HEAD",
        "git push origin cli:cli",
        "git merge cli-29-read-ranges",
        "git checkout -b cli-29-read-ranges cli",
        "git checkout cli",
        "git worktree add ../w -b cli-30-notes cli",
        "gh pr create --base main --title x --body y",
        "gh pr create --base cli",
        "gh pr view 3",
        "gh pr merge 5 --squash",
        "gh pr merge 5 --squash --delete-branch 2>&1 | tail -3",
        "git status > out.txt",
        "gh auth status",
        "gh run view 5 --log-failed",
        "gh run list --limit 3",
    ],
)
def test_guard_ordinary_work_on_other_branches_is_allowed(command: str) -> None:
    assert not refused(command)


@pytest.mark.parametrize(
    "command",
    [
        "gh api -X PUT repos/Hon3y9718/Sakha/pulls/1/merge",
        "gh api repos/Hon3y9718/Sakha",
        "gh auth token",
        "gh auth status --show-token",
        "gh repo delete Hon3y9718/Sakha",
        "gh secret set X",
        "gh workflow run x",
    ],
)
def test_guard_gh_is_limited_to_pull_requests_and_looking(command: str) -> None:
    assert refused(command)


@pytest.mark.parametrize("base", ["main", "master", None])
def test_guard_a_pull_request_into_main_or_of_unknown_target_is_not_merged_here(
    base: str | None,
) -> None:
    assert refused("gh pr merge 5 --squash", base=base)


def test_guard_a_commit_aimed_at_a_checkout_that_is_on_main_is_refused() -> None:
    def branch_of(path: str) -> str:
        return "main" if path == "/the/main/checkout" else "cli"

    def blocked(command: str) -> bool:
        return guard.check(command, "cli", branch_of=branch_of) is not None

    assert blocked("cd /the/main/checkout && git commit -m x")
    assert blocked("git -C /the/main/checkout merge cli")
    assert not blocked("cd /somewhere/else && git commit -m x")
    assert not blocked("git -C /somewhere/else commit -m x")


@pytest.mark.parametrize(
    "key",
    [
        "sk-proj-" + "a1" * 20,
        "sk-ant-api03-" + "b2" * 20,
        "gsk_" + "c3" * 25,
        "tgp_v1_" + "d4" * 20,
    ],
)
def test_guard_the_key_formats_this_project_uses_are_found(key: str) -> None:
    assert guard.KEY_TEXT.search(f"KEY = '{key}'")


def test_guard_a_push_that_would_add_a_secret_is_refused() -> None:
    assert guard.check("git push origin cli", "cli", pushed=lambda: "adds a key") == "adds a key"
    assert guard.check("git status", "cli", pushed=lambda: "adds a key") is None


def run_hook(payload: dict[str, object]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )


def git(folder: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True)


def test_guard_the_hook_exits_2_with_a_reason_and_0_when_allowed(tmp_path: Path) -> None:
    git(tmp_path, "init", "-b", "main")
    git(tmp_path, "checkout", "-b", "cli")
    ask = {"tool_name": "Bash", "cwd": str(tmp_path)}
    blocked = run_hook({**ask, "tool_input": {"command": "git push origin main"}})
    assert blocked.returncode == 2
    assert "Blocked by AgentOS guard" in blocked.stderr
    assert run_hook({**ask, "tool_input": {"command": "git status"}}).returncode == 0
    assert run_hook({"tool_name": "Read", "tool_input": {}}).returncode == 0


def commit_all(folder: Path) -> None:
    git(folder, "add", "-f", ".")
    git(folder, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", "x")


def test_guard_a_secret_file_in_a_commit_stops_the_push(tmp_path: Path) -> None:
    git(tmp_path, "init", "-b", "cli")
    (tmp_path / ".env").write_text("X=1")
    commit_all(tmp_path)
    assert "secret file" in str(guard.pushed_secrets(str(tmp_path)))


def test_guard_key_like_text_in_a_commit_stops_the_push_except_in_tests(tmp_path: Path) -> None:
    git(tmp_path, "init", "-b", "cli")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "fake.py").write_text("KEY = 'sk-" + "a" * 30 + "'\n")
    (tmp_path / ".env.example").write_text("KEY=\n")
    commit_all(tmp_path)
    assert guard.pushed_secrets(str(tmp_path)) is None
    (tmp_path / "bad.py").write_text("KEY = 'sk-" + "a" * 30 + "'\n")
    commit_all(tmp_path)
    assert "looks like a key" in str(guard.pushed_secrets(str(tmp_path)))


def mutation_refused(command: str, live: int | None = 0) -> bool:
    return guard.check(command, "cli", live_runs=lambda: live) is not None


@pytest.mark.parametrize(
    "command",
    [
        "gh workflow run mutation.yml",
        "gh workflow run mutation.yml -f ref=cli -f max_children=4",
        "gh workflow run mutation.yml -f ref=cli -f 'targets=[\"agentos.core.gate.x*\"]'",
        "gh workflow run mutation.yml --raw-field os=ubuntu-latest",
    ],
)
def test_guard_mutation_runs_may_be_started_with_the_known_inputs(command: str) -> None:
    assert not mutation_refused(command)


@pytest.mark.parametrize(
    "command",
    [
        "gh workflow run ci.yml",
        "gh workflow run mutation.yml --ref evil",
        "gh workflow run mutation.yml -f token=x",
        "gh workflow run mutation.yml -F targets=@list.json",
        "gh workflow run mutation.yml -f ref=cli -f",
        "gh -R someone/else workflow run mutation.yml",
        "gh workflow run mutation.yml --json",
    ],
)
def test_guard_other_workflows_and_other_inputs_are_refused(command: str) -> None:
    assert mutation_refused(command)


@pytest.mark.parametrize(
    ("live", "blocked"), [(0, False), (2, False), (3, True), (7, True), (None, True)]
)
def test_guard_at_most_three_mutation_runs_are_alive_at_once(
    live: int | None, blocked: bool
) -> None:
    assert mutation_refused("gh workflow run mutation.yml -f ref=cli", live) is blocked

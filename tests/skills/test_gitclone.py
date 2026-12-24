"""Acceptance tests for the sandboxed clone of a skill (docs/PLAN.md, CHAT 23).

Only the runner is faked: it answers each git command the way the real sandbox would and
writes the files a real clone would leave in the folder it was given.
"""

import asyncio
import json
import logging
import shlex
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import cast

import pytest

from agentos.core.ids import UserId
from agentos.core.time import Timestamp
from agentos.skills.checks import MAX_BYTES, MAX_FILES
from agentos.skills.fetch import FetchedSkill, FetchError, HostNotApproved
from agentos.skills.gitclone import clone_skill
from agentos.skills.sources import CloneSource, parse_clone_source
from agentos.tools.runner import DomainAnswerer, RunnerClient, RunnerError, RunReport, RunRequest
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock

COMMIT = "6dcb09b5b57875f334f61aebed695e2e4193db5e"
SKILL_MD = b"---\nname: report\ndescription: Write the weekly report.\n---\nDo the thing.\n"
HOST = "git.example.org"
ADDRESS = f"https://{HOST}/acme/report.git"
FILES: dict[str, bytes] = {"SKILL.md": SKILL_MD}


def report(
    stdout: str = "",
    *,
    code: int | None = 0,
    stderr: str = "",
    timed_out: bool = False,
    blocked: tuple[str, ...] = (),
    dropped: int = 0,
    signal: str | None = None,
) -> RunReport:
    return RunReport(
        code=None if timed_out or signal else code,
        signal=signal,
        stdout=stdout,
        stderr=stderr,
        dropped=dropped,
        violations=(),
        blocked=blocked,
        timed_out=timed_out,
    )


def tree(files: Mapping[str, int]) -> str:
    return "".join(f"100644 blob {COMMIT} {size:>7}\t{name}\0" for name, size in files.items())


class FakeRunner(RunnerClient):
    """Answers the four git commands of a clone; `answers` replaces any one of them."""

    def __init__(
        self,
        files: Mapping[str, bytes] = FILES,
        answers: Mapping[str, Callable[[], RunReport]] | None = None,
    ) -> None:
        super().__init__(["unused"], {})
        self.files = files
        self.answers = answers or {}
        self.requests: list[RunRequest] = []
        self.timeouts: list[float] = []
        self.dest: Path | None = None
        self.askers: list[DomainAnswerer] = []
        self.modes: dict[str, int] = {}

    async def run(
        self,
        request: RunRequest,
        *,
        timeout: float,
        on_domain: DomainAnswerer,
        capture_limit: int = 0,
    ) -> RunReport:
        self.requests.append(request)
        self.timeouts.append(timeout)
        self.askers.append(on_domain)
        step = next(
            word for word in ("clone", "rev-parse", "ls-tree", "restore") if word in request.command
        )
        if step in self.answers:
            return self.answers[step]()
        match step:
            case "clone":
                for folder in ("home", "tmp"):
                    self.modes[folder] = Path(request.cwd, folder).stat().st_mode & 0o777
                self.dest = Path(request.cwd, "report")
                (self.dest / ".git").mkdir(parents=True)
                (self.dest / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
                return report()
            case "rev-parse":
                return report(COMMIT + "\n")
            case "ls-tree":
                return report(tree({name: len(data) for name, data in self.files.items()}))
            case _:
                for name, data in self.files.items():
                    Path(request.cwd, name).write_bytes(data)
                return report()


class Run:
    """One clone with its audit log; `go` runs it."""

    def __init__(self, runner: FakeRunner, tmp_path: Path) -> None:
        self.runner = runner
        self.audit = ListAuditLog()
        self.bin = tmp_path / "bin"
        self.bin.mkdir(parents=True)
        (self.bin / "git").write_text("#!/bin/sh\n")
        (self.bin / "git").chmod(0o755)
        self.home = tmp_path / "home"
        self.path = str(self.bin)

    def go(
        self,
        address: str = ADDRESS,
        *,
        approved: str = HOST,
        timeout: float = 60.0,
        source: CloneSource | None = None,
    ) -> FetchedSkill:
        return asyncio.run(
            clone_skill(
                source or parse_clone_source(address),
                approved_host=approved,
                runner=self.runner,
                path=self.path,
                home=str(self.home),
                agentos_home=str(self.home / ".agentos"),
                audit=self.audit,
                clock=FixedClock(Timestamp(1_766_000_000_000)),
                user=UserId.local(),
                timeout=timeout,
            )
        )


def commands(runner: FakeRunner) -> list[list[str]]:
    return [shlex.split(request.command) for request in runner.requests]


def network(request: RunRequest) -> list[str]:
    config = cast(dict[str, dict[str, list[str]]], request.config)
    return config["network"]["allowedDomains"]


def test_chat_23_a_clone_gives_the_skill_the_commit_and_the_size(tmp_path: Path) -> None:
    run = Run(FakeRunner(), tmp_path)
    result = run.go()
    assert result.commit == COMMIT
    assert result.size == len(SKILL_MD)
    assert result.checked.skill.name == "report"
    assert [file.path for file in result.checked.files] == ["SKILL.md"]


def test_chat_23_the_clone_runs_with_every_code_running_feature_off(tmp_path: Path) -> None:
    runner = FakeRunner()
    Run(runner, tmp_path).go()
    clone = commands(runner)[0]
    assert clone[0] == "ulimit"  # the size cap on what the clone may write
    git = clone[clone.index("git") :]
    assert git[0] == "git"
    pairs = [git[i + 1] for i, word in enumerate(git) if word == "-c"]
    assert set(pairs) >= {
        "protocol.allow=never",
        "protocol.https.allow=always",
        "core.hooksPath=/dev/null",
        "credential.helper=",
        "filter.lfs.process=",
        "filter.lfs.smudge=",
        "filter.lfs.required=false",
    }
    after = git[git.index("clone") :]
    assert after == [
        "clone",
        "--depth",
        "1",
        "--no-checkout",
        "--no-recurse-submodules",
        "--single-branch",
        "--no-tags",
        "--",
        ADDRESS,
        "report",
    ]


def test_chat_23_a_ref_clones_that_branch_or_tag_and_is_never_read_as_an_option(
    tmp_path: Path,
) -> None:
    runner = FakeRunner()
    Run(runner, tmp_path).go(ADDRESS + "#v1.2")
    clone = commands(runner)[0]
    assert clone[clone.index("--branch") + 1] == "v1.2"
    assert clone.index("--branch") < clone.index("--")
    assert clone[clone.index("--") + 1 :] == [ADDRESS, "report"]


def test_chat_23_only_the_approved_host_is_reachable_and_only_while_cloning(
    tmp_path: Path,
) -> None:
    runner = FakeRunner()
    Run(runner, tmp_path).go()
    assert [network(request) for request in runner.requests] == [[HOST], [], [], []]


def test_chat_23_the_sandbox_can_write_only_its_own_scratch_folder(tmp_path: Path) -> None:
    runner = FakeRunner()
    run = Run(runner, tmp_path)
    run.go()
    clone = runner.requests[0]
    config = cast(dict[str, dict[str, list[str]]], clone.config)
    assert config["filesystem"]["allowWrite"] == [clone.cwd]
    assert str(run.home) in config["filesystem"]["denyRead"]
    assert str(run.home / ".agentos") in config["filesystem"]["denyRead"]


def test_chat_23_git_is_found_on_the_given_path_only(tmp_path: Path) -> None:
    runner = FakeRunner()
    run = Run(runner, tmp_path)
    run.go()
    assert {request.env["PATH"] for request in runner.requests} == {run.path}


def test_chat_23_git_gets_no_prompt_no_user_config_and_no_secrets(tmp_path: Path) -> None:
    runner = FakeRunner()
    Run(runner, tmp_path).go()
    for request in runner.requests:
        env = request.env
        assert env["GIT_TERMINAL_PROMPT"] == "0"
        assert env["GIT_CONFIG_NOSYSTEM"] == "1"
        assert env["GIT_CONFIG_GLOBAL"] == "/dev/null"
        assert env["GIT_ALLOW_PROTOCOL"] == "https"
        assert env["HOME"].startswith(request.cwd.split("/report")[0])
        assert set(env) <= {
            "PATH",
            "HOME",
            "LANG",
            "TMPDIR",
            "GIT_TERMINAL_PROMPT",
            "GIT_CONFIG_NOSYSTEM",
            "GIT_CONFIG_GLOBAL",
            "GIT_ALLOW_PROTOCOL",
            "GIT_LFS_SKIP_SMUDGE",
        }


def test_chat_23_the_later_steps_read_the_commit_and_list_the_files_before_unpacking(
    tmp_path: Path,
) -> None:
    runner = FakeRunner()
    Run(runner, tmp_path).go()
    _, *later = commands(runner)
    assert [command[0] for command in later] == ["git"] * 3
    assert later[0][-2:] == ["rev-parse", "HEAD"]
    assert later[1][-5:] == ["ls-tree", "-r", "-l", "-z", "HEAD"]
    assert later[2][-6:] == ["restore", "--source=HEAD", "--staged", "--worktree", "--", "."]
    assert all(request.cwd.endswith("/report") for request in runner.requests[1:])
    assert len({request.cwd for request in runner.requests[1:]}) == 1


def test_chat_23_every_question_to_reach_another_address_is_refused(tmp_path: Path) -> None:
    runner = FakeRunner()
    Run(runner, tmp_path).go()
    assert asyncio.run(runner.askers[0]("evil.example.net", 443)) is False


def test_chat_23_the_time_limit_is_given_to_every_step_and_a_timeout_is_reported(
    tmp_path: Path,
) -> None:
    runner = FakeRunner()
    Run(runner, tmp_path).go(timeout=12.0)
    assert runner.timeouts == [12.0] * 4
    slow = FakeRunner(answers={"clone": lambda: report(timed_out=True)})
    run = Run(slow, tmp_path / "second")
    with pytest.raises(FetchError, match="12 seconds"):
        run.go(timeout=12.0)
    assert run.audit.events[0].outcome == "error"
    assert run.audit.events[0].detail["size"] == 0


def test_chat_23_without_git_it_says_so_and_runs_nothing(tmp_path: Path) -> None:
    runner = FakeRunner()
    run = Run(runner, tmp_path)
    (run.bin / "git").unlink()
    with pytest.raises(FetchError, match="git is not installed"):
        run.go()
    assert runner.requests == []
    assert run.audit.events[0].outcome == "error"


def test_chat_23_a_host_that_was_not_approved_is_refused_before_anything_runs(
    tmp_path: Path,
) -> None:
    runner = FakeRunner()
    run = Run(runner, tmp_path)
    with pytest.raises(HostNotApproved) as caught:
        run.go(approved="other.example.net")
    assert caught.value.host == HOST
    assert runner.requests == []
    assert run.audit.events[0].outcome == "denied"


def test_chat_23_a_failed_clone_says_why_without_control_characters(tmp_path: Path) -> None:
    runner = FakeRunner(
        answers={"clone": lambda: report(code=128, stderr="fatal: no\x1b[31m repo")}
    )
    run = Run(runner, tmp_path)
    with pytest.raises(FetchError, match="fatal: no") as caught:
        run.go()
    assert "\x1b" not in str(caught.value)
    assert "128" in str(caught.value)
    assert len(runner.requests) == 1
    assert run.audit.events[0].detail["commit"] is None


def test_chat_23_a_redirect_to_another_host_is_refused_and_named(tmp_path: Path) -> None:
    runner = FakeRunner(answers={"clone": lambda: report(code=128, blocked=("evil.example.net",))})
    with pytest.raises(FetchError, match=r"evil\.example\.net"):
        Run(runner, tmp_path).go()


def test_chat_23_a_broken_runner_is_a_fetch_error(tmp_path: Path) -> None:
    def broken() -> RunReport:
        raise RunnerError("the runner ended without finishing")

    run = Run(FakeRunner(answers={"clone": broken}), tmp_path)
    with pytest.raises(FetchError, match="sandbox"):
        run.go()
    assert run.audit.events[0].outcome == "error"


def test_chat_23_a_repository_over_the_size_cap_is_refused_before_any_file_is_written(
    tmp_path: Path,
) -> None:
    runner = FakeRunner({"SKILL.md": SKILL_MD, "big.bin": b"x" * (MAX_BYTES + 1)})
    run = Run(runner, tmp_path)
    with pytest.raises(FetchError, match="too big"):
        run.go()
    assert len(runner.requests) == 3  # clone, rev-parse and ls-tree, but no checkout


def test_chat_23_too_many_files_are_refused_before_any_file_is_written(tmp_path: Path) -> None:
    runner = FakeRunner({f"f{i}.md": b"x" for i in range(MAX_FILES + 1)})
    with pytest.raises(FetchError, match="too big"):
        Run(runner, tmp_path).go()
    assert len(runner.requests) == 3


def test_chat_23_a_file_list_cut_short_by_the_capture_limit_is_refused(tmp_path: Path) -> None:
    runner = FakeRunner(answers={"ls-tree": lambda: report(tree({"SKILL.md": 5}), dropped=10)})
    with pytest.raises(FetchError, match="too big"):
        Run(runner, tmp_path).go()


@pytest.mark.parametrize("answer", ["not a commit\n", "", "6DCB09\n"])
def test_chat_23_an_answer_that_is_not_a_full_commit_id_is_refused(
    tmp_path: Path, answer: str
) -> None:
    runner = FakeRunner(answers={"rev-parse": lambda: report(answer)})
    with pytest.raises(FetchError, match="commit"):
        Run(runner, tmp_path).go()


def test_chat_23_a_file_list_git_did_not_write_in_its_format_is_refused(tmp_path: Path) -> None:
    runner = FakeRunner(answers={"ls-tree": lambda: report("garbage")})
    with pytest.raises(FetchError, match="list of files"):
        Run(runner, tmp_path).go()


def test_chat_23_what_was_cloned_goes_through_the_install_check(tmp_path: Path) -> None:
    runner = FakeRunner({"README.md": b"no skill file here"})
    run = Run(runner, tmp_path)
    with pytest.raises(FetchError, match=r"SKILL\.md"):
        run.go()
    assert run.audit.events[0].outcome == "error"
    assert run.audit.events[0].detail["commit"] == COMMIT


def test_chat_23_the_scratch_folder_is_removed_whatever_happens(tmp_path: Path) -> None:
    runner = FakeRunner()
    Run(runner, tmp_path).go()
    assert runner.dest is not None
    assert not runner.dest.parent.exists()
    failing = FakeRunner(answers={"clone": lambda: report(code=1)})
    with pytest.raises(FetchError):
        Run(failing, tmp_path / "second").go()
    assert not Path(failing.requests[0].cwd).exists()


def test_chat_23_a_clone_is_audited_without_its_content(tmp_path: Path) -> None:
    run = Run(FakeRunner(), tmp_path)
    run.go()
    (event,) = run.audit.events
    assert (event.kind, event.outcome) == ("skill_fetched", "ok")
    assert isinstance(event.id, uuid.UUID)
    assert event.detail == {"host": HOST, "commit": COMMIT, "size": len(SKILL_MD)}
    assert (event.actor.kind, event.actor.name) == ("user", "cli")
    assert event.user == UserId.local()
    assert event.at == Timestamp(1_766_000_000_000)
    assert "Do the thing" not in json.dumps(event.detail)


def test_chat_23_the_private_folders_of_a_clone_are_closed_to_other_users(tmp_path: Path) -> None:
    runner = FakeRunner()
    Run(runner, tmp_path).go()
    assert runner.modes == {"home": 0o700, "tmp": 0o700}


def test_chat_23_the_sandbox_rules_name_exactly_what_may_be_read_and_written(
    tmp_path: Path,
) -> None:
    runner = FakeRunner()
    run = Run(runner, tmp_path)
    run.go()
    request = runner.requests[0]
    assert request.config["filesystem"] == {
        "denyRead": [str(run.home), str(run.home / ".agentos")],
        "allowRead": [request.cwd],
        "allowWrite": [request.cwd],
        "denyWrite": [],
    }
    assert request.env["GIT_LFS_SKIP_SMUDGE"] == "1"
    assert len({r.id for r in runner.requests}) == 4


def test_chat_23_a_clone_is_logged_with_its_outcome_and_never_its_content(
    caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    with caplog.at_level(logging.INFO, logger="agentos.events"):
        Run(FakeRunner(), tmp_path).go()
        with pytest.raises(FetchError):
            Run(FakeRunner(answers={"clone": lambda: report(code=1)}), tmp_path / "x").go()
    ok, failed = [r for r in caplog.records if getattr(r, "event", "") == "skill_fetched"]
    assert (ok.levelno, vars(ok)["data"]["outcome"]) == (logging.INFO, "ok")
    assert vars(ok)["data"]["commit"] == COMMIT
    assert (failed.levelno, vars(failed)["data"]["outcome"]) == (logging.WARNING, "error")
    assert "Do the thing" not in str(vars(ok)["data"])


def test_chat_23_a_clone_stopped_by_a_signal_says_which(tmp_path: Path) -> None:
    runner = FakeRunner(answers={"clone": lambda: report(signal="SIGXFSZ")})
    with pytest.raises(FetchError, match="SIGXFSZ"):
        Run(runner, tmp_path).go()


def test_chat_23_a_clone_that_cannot_be_read_back_is_a_fetch_error(tmp_path: Path) -> None:
    runner = FakeRunner(answers={"clone": lambda: report()})  # leaves no repository behind
    with pytest.raises(FetchError, match=r"cannot read the clone \(FileNotFoundError"):
        Run(runner, tmp_path).go()


def listing(*entries: str) -> str:
    return "".join(entry + "\0" for entry in entries)


def test_chat_23_a_folder_link_to_another_repository_counts_as_no_bytes(tmp_path: Path) -> None:
    submodule = f"160000 commit {COMMIT}      -\tvendor"
    runner = FakeRunner(
        answers={"ls-tree": lambda: report(listing(submodule, f"100644 blob {COMMIT} 5\ta\tb"))}
    )
    assert Run(runner, tmp_path).go().size == 5


@pytest.mark.parametrize(
    "entries",
    [
        [f"100644 blob {COMMIT}\ta"],
        [f"100644 blob {COMMIT} 5"],
        [f"100644 blob {COMMIT} 5\t"],
        [f"100644 blob {COMMIT} five\ta"],
        [f"100644 blob {COMMIT} 5 6\ta"],
    ],
)
def test_chat_23_a_file_list_in_any_other_shape_is_refused(
    tmp_path: Path, entries: list[str]
) -> None:
    runner = FakeRunner(answers={"ls-tree": lambda: report(listing(*entries))})
    with pytest.raises(FetchError, match="list of files"):
        Run(runner, tmp_path).go()


def test_chat_23_exactly_the_most_files_and_bytes_are_allowed(tmp_path: Path) -> None:
    entries = [f"100644 blob {COMMIT} 1\tf{i}" for i in range(MAX_FILES - 1)]
    entries.append(f"100644 blob {COMMIT} {MAX_BYTES - (MAX_FILES - 1)}\tbig")
    files = {"SKILL.md": SKILL_MD}
    runner = FakeRunner(files, answers={"ls-tree": lambda: report(listing(*entries))})
    assert Run(runner, tmp_path).go().size == MAX_BYTES

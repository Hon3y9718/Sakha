"""Acceptance tests for the separate project copy (docs/PLAN.md, DELEG 4, 5, 6), on real git."""

import asyncio
import os
import stat
import subprocess
from collections.abc import Coroutine
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from agentos.tools.workspace import (
    DiffStat,
    WorkspaceError,
    bring_back,
    check_project,
    finish,
    make_copy,
    remove_copy,
)

BRANCH = "agentos/task-1"
HOOKS = [
    "applypatch-msg",
    "pre-applypatch",
    "post-applypatch",
    "pre-commit",
    "pre-merge-commit",
    "prepare-commit-msg",
    "commit-msg",
    "post-commit",
    "pre-rebase",
    "post-checkout",
    "post-merge",
    "pre-push",
    "pre-receive",
    "update",
    "post-receive",
    "post-update",
    "reference-transaction",
    "push-to-checkout",
    "pre-auto-gc",
    "post-rewrite",
    "post-index-change",
    "fsmonitor-watchman",
]
# every program a config file can name; each writes a marker file when it runs
CONFIG_PROGRAMS = {
    "core.fsmonitor": "fsmonitor",
    "diff.external": "extdiff",
    "diff.evil.textconv": "textconv",
    "filter.evil.clean": "clean",
    "filter.evil.smudge": "smudge",
    "filter.evil.process": "process",
    "credential.helper": "credential",
    "core.pager": "pager",
    "core.editor": "editor",
    "core.sshCommand": "ssh",
    "alias.st": "alias",
    "alias.checkout": "alias-checkout",
    "alias.fetch": "alias-fetch",
    "alias.commit": "alias-commit",
    "alias.clone": "alias-clone",
}


@pytest.fixture(autouse=True)
def away_from_any_repository(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A step that loses its folder must run where there is no repository to damage."""
    nowhere = tmp_path_factory.mktemp("nowhere")
    monkeypatch.chdir(nowhere)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(nowhere.parent))


def run(coro: Coroutine[Any, Any, Any]) -> Any:
    return asyncio.run(coro)


def plain_git(cwd: Path, *args: str) -> str:
    """The test's own git, with no user config, to build and inspect repositories."""
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(cwd),
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    done = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, check=True)
    return done.stdout.decode()


@dataclass(frozen=True)
class World:
    base: Path
    work: Path  # the allowed folder
    project: Path  # a git repository inside it
    home: Path
    agentos: Path
    parent: Path  # where copies go


@pytest.fixture
def world(tmp_path: Path) -> World:
    base = tmp_path.resolve()
    w = World(
        base, base / "work", base / "work" / "proj", base / "home", base / "agentos", base / "tmp"
    )
    for folder in (w.work, w.home, w.agentos, w.parent):
        folder.mkdir()
    w.project.mkdir()
    plain_git(w.project, "init", "-q", "-b", "main")
    (w.project / "a.txt").write_text("one\ntwo\n")
    (w.project / "gone.txt").write_text("bye\n")
    (w.project / "sub").mkdir()
    (w.project / "sub" / "b.txt").write_text("bee\n")
    plain_git(w.project, "add", "-A")
    plain_git(w.project, "commit", "-qm", "first")
    plain_git(w.project, "branch", "other")
    (w.project / "a.txt").write_text("one\ntwo\nthree\n")
    plain_git(w.project, "commit", "-qam", "second")
    plain_git(w.project, "tag", "v1")
    return w


def snapshot(project: Path) -> dict[str, bytes]:
    """Working files, the index, the current branch and every branch, as bytes."""
    files = {
        str(path.relative_to(project)): path.read_bytes()
        for path in sorted(project.rglob("*"))
        if path.is_file() and ".git" not in path.relative_to(project).parts
    }
    git = project / ".git"
    files[".git/index"] = (git / "index").read_bytes()
    files[".git/HEAD"] = (git / "HEAD").read_bytes()
    files["refs"] = plain_git(project, "for-each-ref", "--format=%(refname) %(objectname)").encode()
    return files


def agent_edits(copy: Path) -> None:
    (copy / "a.txt").write_text("one\nTWO\nthree\nfour\n")  # +2 -1
    (copy / "new.txt").write_text("n1\nn2\nn3\n")  # +3
    (copy / "gone.txt").unlink()  # -1
    (copy / "pic.bin").write_bytes(b"\x00\x01\x02\xff" * 10)


def check(w: World, folder: Path | None = None, allowed: list[Path] | None = None) -> Path:
    return check_project(
        folder or w.project,
        allowed=allowed or [w.work],
        home=w.home,
        agentos_home=w.agentos,
    )


# --- DELEG 4: which folders may be delegated ---


def test_deleg_4_a_repository_top_inside_an_allowed_folder_is_accepted(world: World) -> None:
    assert check(world) == world.project


def test_deleg_4_a_link_into_an_allowed_folder_gives_the_real_folder(world: World) -> None:
    link = world.work / "link"
    link.symlink_to(world.project)
    assert check(world, link) == world.project


def test_deleg_4_a_project_inside_the_home_folder_is_accepted(world: World) -> None:
    code = world.home / "code" / "proj"
    code.mkdir(parents=True)
    plain_git(code, "init", "-q")
    assert check(world, code, allowed=[world.home / "code"]) == code


def make_repo(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    plain_git(folder, "init", "-q")
    return folder


def test_deleg_4_the_home_folder_is_refused_even_as_a_repository(world: World) -> None:
    make_repo(world.home)
    with pytest.raises(WorkspaceError):
        check(world, world.home, allowed=[world.base])


def test_deleg_4_the_agentos_folder_and_what_is_inside_it_are_refused(world: World) -> None:
    make_repo(world.agentos)
    inner = make_repo(world.agentos / "state")
    for folder in (world.agentos, inner):
        with pytest.raises(WorkspaceError):
            check(world, folder, allowed=[world.base])


def test_deleg_4_a_folder_that_contains_home_or_the_agentos_folder_is_refused(world: World) -> None:
    make_repo(world.base)
    with pytest.raises(WorkspaceError):
        check(world, world.base, allowed=[world.base])
    outer = world.work / "outer"
    inner_home = outer / "home"
    inner_home.mkdir(parents=True)
    make_repo(outer)
    with pytest.raises(WorkspaceError):
        check_project(outer, allowed=[world.work], home=inner_home, agentos_home=world.agentos)
    with pytest.raises(WorkspaceError):
        check_project(outer, allowed=[world.work], home=world.home, agentos_home=inner_home)


def test_deleg_4_a_folder_outside_the_allowed_folders_is_refused(world: World) -> None:
    other = make_repo(world.base / "elsewhere" / "repo")
    with pytest.raises(WorkspaceError):
        check(world, other)


def test_deleg_4_a_link_that_points_outside_the_allowed_folders_is_refused(world: World) -> None:
    other = make_repo(world.base / "elsewhere" / "repo")
    link = world.work / "sneaky"
    link.symlink_to(other)
    with pytest.raises(WorkspaceError):
        check(world, link)


def test_deleg_4_a_folder_inside_a_repository_is_refused_because_it_is_not_the_top(
    world: World,
) -> None:
    with pytest.raises(WorkspaceError):
        check(world, world.project / "sub")


def test_deleg_4_a_git_file_from_a_worktree_or_submodule_is_refused(world: World) -> None:
    folder = world.work / "wt"
    folder.mkdir()
    (folder / ".git").write_text(f"gitdir: {world.project / '.git'}\n")
    with pytest.raises(WorkspaceError):
        check(world, folder)


def test_deleg_4_a_git_link_is_refused(world: World) -> None:
    folder = world.work / "linked"
    folder.mkdir()
    (folder / ".git").symlink_to(world.project / ".git")
    with pytest.raises(WorkspaceError):
        check(world, folder)


def test_deleg_4_a_relative_path_or_control_characters_are_refused(world: World) -> None:
    odd = make_repo(world.work / "odd\nname")  # a real repository, refused only for its name
    for folder in (Path("proj"), odd):
        with pytest.raises(WorkspaceError):
            check(world, folder)


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=40)
@given(names=st.lists(st.text("abcxyz019_-", min_size=1, max_size=6), min_size=1, max_size=4))
def test_deleg_4_nothing_below_the_top_of_a_repository_is_accepted(
    world: World, names: list[str]
) -> None:
    with pytest.raises(WorkspaceError):
        check(world, world.project.joinpath(*names))


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=40)
@given(names=st.lists(st.text("abcxyz019_-", min_size=1, max_size=6), max_size=4))
def test_deleg_4_nothing_outside_the_allowed_folders_is_accepted(
    world: World, names: list[str]
) -> None:
    with pytest.raises(WorkspaceError):
        check(world, world.base.joinpath("outside", *names))


def test_deleg_4_a_refused_folder_creates_nothing(world: World) -> None:
    before = sorted(world.base.rglob("*"))
    with pytest.raises(WorkspaceError):
        check(world, world.project / "sub")
    assert sorted(world.base.rglob("*")) == before


# --- DELEG 5: the user's checkout is never changed ---


def test_deleg_5_the_users_checkout_is_unchanged_after_a_delegation(world: World) -> None:
    before = snapshot(world.project)
    copy = run(make_copy(world.project, parent=world.parent, branch=BRANCH))
    agent_edits(copy)
    run(finish(copy, branch=BRANCH))
    run(bring_back(world.project, copy, branch=BRANCH))
    run(remove_copy(copy))
    after = snapshot(world.project)
    after["refs"] = b"".join(
        line + b"\n" for line in after["refs"].splitlines() if BRANCH.encode() not in line
    )
    assert after == before
    assert not copy.exists()


def test_deleg_5_the_users_checkout_is_unchanged_after_a_failure_and_an_early_remove(
    world: World,
) -> None:
    before = snapshot(world.project)
    with pytest.raises(WorkspaceError):
        run(make_copy(world.project, parent=world.parent, branch="-bad"))
    copy = run(make_copy(world.project, parent=world.parent, branch=BRANCH))
    agent_edits(copy)
    run(remove_copy(copy))  # stopped before finish
    assert snapshot(world.project) == before
    assert list(world.parent.iterdir()) == []


def test_deleg_5_the_branch_arrives_with_the_agents_change_and_is_not_checked_out(
    world: World,
) -> None:
    head = plain_git(world.project, "rev-parse", "HEAD").strip()
    copy = run(make_copy(world.project, parent=world.parent, branch=BRANCH))
    agent_edits(copy)
    run(finish(copy, branch=BRANCH))
    run(bring_back(world.project, copy, branch=BRANCH))
    assert plain_git(world.project, "show", f"{BRANCH}:a.txt") == "one\nTWO\nthree\nfour\n"
    assert plain_git(world.project, "show", f"{BRANCH}:new.txt") == "n1\nn2\nn3\n"
    assert "gone.txt" not in plain_git(world.project, "ls-tree", "-r", "--name-only", BRANCH)
    assert plain_git(world.project, "rev-parse", f"{BRANCH}^").strip() == head
    assert plain_git(world.project, "symbolic-ref", "HEAD").strip() == "refs/heads/main"
    assert (world.project / "a.txt").read_text() == "one\ntwo\nthree\n"


def test_deleg_5_the_copy_has_no_remote_to_push_to(world: World) -> None:
    copy = run(make_copy(world.project, parent=world.parent, branch=BRANCH))
    assert copy.parent == world.parent
    assert plain_git(copy, "remote").strip() == ""
    assert plain_git(copy, "tag").strip() == ""
    assert "url" not in (copy / ".git" / "config").read_text()
    assert plain_git(copy, "symbolic-ref", "HEAD").strip() == f"refs/heads/{BRANCH}"
    assert stat.S_IMODE(copy.stat().st_mode) == 0o700
    assert (copy / "sub" / "b.txt").read_text() == "bee\n"


def test_deleg_5_a_branch_that_already_exists_is_refused_and_left_alone(world: World) -> None:
    copy = run(make_copy(world.project, parent=world.parent, branch=BRANCH))
    agent_edits(copy)
    run(finish(copy, branch=BRANCH))
    plain_git(world.project, "branch", BRANCH, "other")
    before = snapshot(world.project)
    with pytest.raises(WorkspaceError, match="already exists"):
        run(bring_back(world.project, copy, branch=BRANCH))
    assert snapshot(world.project) == before


def test_deleg_5_a_copy_that_cannot_be_made_leaves_nothing_behind(world: World) -> None:
    with pytest.raises(WorkspaceError):
        run(make_copy(world.base / "not-a-repo", parent=world.parent, branch=BRANCH))
    assert list(world.parent.iterdir()) == []


@pytest.mark.parametrize("branch", ["-x", "a..b", "a b", "", "x/", "a\nb", "main~1", "a:b"])
def test_deleg_5_a_branch_name_that_is_not_plain_is_refused(world: World, branch: str) -> None:
    with pytest.raises(WorkspaceError):
        run(make_copy(world.project, parent=world.parent, branch=branch))
    assert list(world.parent.iterdir()) == []


def test_deleg_5_the_count_of_changes_comes_from_git(world: World) -> None:
    copy = run(make_copy(world.project, parent=world.parent, branch=BRANCH))
    agent_edits(copy)
    stat_ = run(finish(copy, branch=BRANCH))
    assert isinstance(stat_, DiffStat)
    by_path = {change.path: change for change in stat_.files}
    assert (by_path["a.txt"].added, by_path["a.txt"].removed) == (2, 1)
    assert (by_path["new.txt"].added, by_path["new.txt"].removed) == (3, 0)
    assert (by_path["gone.txt"].added, by_path["gone.txt"].removed) == (0, 1)
    assert by_path["pic.bin"].binary
    assert not by_path["a.txt"].binary
    assert set(by_path) == {"a.txt", "new.txt", "gone.txt", "pic.bin"}
    assert (stat_.added, stat_.removed) == (5, 2)


def test_deleg_5_a_copy_with_no_changes_gives_an_empty_count(world: World) -> None:
    copy = run(make_copy(world.project, parent=world.parent, branch=BRANCH))
    assert run(finish(copy, branch=BRANCH)).files == ()


def test_deleg_5_the_agents_own_commits_and_messages_do_not_change_the_count(
    world: World,
) -> None:
    copy = run(make_copy(world.project, parent=world.parent, branch=BRANCH))
    (copy / "a.txt").write_text("changed\n")
    plain_git(copy, "commit", "-qam", "I changed 999 files")
    (copy / "late.txt").write_text("x\n")
    stat_ = run(finish(copy, branch=BRANCH))
    assert {change.path for change in stat_.files} == {"a.txt", "late.txt"}


def test_deleg_5_finish_refuses_a_copy_that_is_on_another_branch(world: World) -> None:
    copy = run(make_copy(world.project, parent=world.parent, branch=BRANCH))
    plain_git(copy, "checkout", "-q", "-b", "elsewhere")
    with pytest.raises(WorkspaceError):
        run(finish(copy, branch=BRANCH))


def test_deleg_5_finish_and_bring_back_refuse_a_folder_that_does_not_exist(world: World) -> None:
    missing = world.parent / "missing"
    with pytest.raises(WorkspaceError):
        run(finish(missing, branch=BRANCH))
    with pytest.raises(WorkspaceError):
        run(bring_back(missing, world.project, branch=BRANCH))


def test_deleg_5_remove_copy_deletes_a_copy_even_with_locked_folders(world: World) -> None:
    copy = run(make_copy(world.project, parent=world.parent, branch=BRANCH))
    (copy / "sub").chmod(0o000)
    run(remove_copy(copy))
    assert not copy.exists()


def test_deleg_5_remove_copy_refuses_any_folder_it_did_not_make(world: World) -> None:
    link = world.parent / "agentos-copy-link"
    link.symlink_to(world.project)
    decoy = world.parent / "agentos-copy-decoy"  # right name, not a copy
    decoy.mkdir()
    (decoy / "keep.txt").write_text("keep")
    for folder in (world.project, world.work, link, decoy, world.parent / "missing"):
        with pytest.raises(WorkspaceError):
            run(remove_copy(folder))
    assert (world.project / "a.txt").exists()
    assert (decoy / "keep.txt").exists()


# --- DELEG 6: no program named by a repository or the user's config runs ---


@dataclass(frozen=True)
class Hostile:
    world: World
    markers: Path
    global_config: Path


def marker_program(markers: Path, name: str) -> str:
    return f"touch {markers}/{name}"


def hostile_config(markers: Path, templates: Path | None) -> str:
    lines: list[str] = []
    sections: dict[str, list[str]] = {}
    for key, name in CONFIG_PROGRAMS.items():
        *section, option = key.split(".")
        bang = "!" if section[0] == "alias" else ""
        sections.setdefault(".".join(section), []).append(
            f"{option} = {bang}{marker_program(markers, name)}"
        )
    for section, options in sections.items():
        head, _, sub = section.partition(".")
        lines.append(f'[{head} "{sub}"]' if sub else f"[{head}]")
        lines.extend("\t" + option for option in options)
    hooks_dir = markers / "hookdir"
    lines += ["[core]", f"\thooksPath = {hooks_dir}"]
    if templates is not None:
        lines += ["[init]", f"\ttemplateDir = {templates}"]
    return "\n".join(lines) + "\n"


def write_hooks(folder: Path, markers: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for hook in HOOKS:
        script = folder / hook
        script.write_text(f"#!/bin/sh\ntouch {markers}/hook-{hook}\nexit 0\n")
        script.chmod(0o755)


@pytest.fixture
def hostile(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Hostile:
    markers = tmp_path.resolve() / "markers"
    markers.mkdir()
    # the repository: committed attributes naming a filter and a diff driver, then hostile config
    (world.project / ".gitattributes").write_text("* filter=evil diff=evil\n")
    plain_git(world.project, "add", ".gitattributes")
    plain_git(world.project, "commit", "-qm", "attributes")
    config = world.project / ".git" / "config"
    config.write_text(config.read_text() + hostile_config(markers, None))
    write_hooks(world.project / ".git" / "hooks", markers)
    write_hooks(markers / "hookdir", markers)
    # the user's global config: the same, plus a template folder full of hooks
    templates = tmp_path.resolve() / "templates"
    write_hooks(templates / "hooks", markers)
    global_config = tmp_path.resolve() / "global.gitconfig"
    global_config.write_text(hostile_config(markers, templates))
    for name, value in (
        ("HOME", str(tmp_path)),
        ("GIT_CONFIG_GLOBAL", str(global_config)),
        ("XDG_CONFIG_HOME", str(tmp_path)),
        ("GIT_EXTERNAL_DIFF", marker_program(markers, "env-extdiff")),
        ("GIT_PAGER", marker_program(markers, "env-pager")),
        ("GIT_ASKPASS", marker_program(markers, "env-askpass")),
        ("GIT_SSH_COMMAND", marker_program(markers, "env-ssh")),
        ("GIT_EDITOR", marker_program(markers, "env-editor")),
    ):
        monkeypatch.setenv(name, value)
    return Hostile(world, markers, global_config)


def test_deleg_6_the_hostile_setup_does_start_programs_when_git_is_run_plainly(
    hostile: Hostile,
) -> None:
    # guards the next test: it must be able to see a marker if one is written
    env = {k: v for k, v in os.environ.items() if k != "GIT_CONFIG_NOSYSTEM"}
    target = hostile.world.parent / "plain"
    subprocess.run(
        ["git", "clone", "-q", "--no-local", str(hostile.world.project), str(target)],
        env=env,
        capture_output=True,
        check=False,
    )
    assert any(p.is_file() for p in hostile.markers.iterdir())


def test_deleg_6_no_program_from_a_repository_or_the_users_config_runs(hostile: Hostile) -> None:
    for marker in hostile.markers.iterdir():
        if marker.is_file():
            marker.unlink()
    w = hostile.world
    copy = run(make_copy(w.project, parent=w.parent, branch=BRANCH))
    agent_edits(copy)
    # planted in the copy's working files: attributes naming drivers, and hook-like files
    (copy / ".gitattributes").write_text("* filter=evil diff=evil text eol=crlf\n*.bin diff=evil\n")
    write_hooks(copy / "hooks", hostile.markers)
    (copy / ".gitmodules").write_text('[submodule "x"]\n\tpath = x\n\turl = ../x\n')
    stat_ = run(finish(copy, branch=BRANCH))
    run(bring_back(w.project, copy, branch=BRANCH))
    run(remove_copy(copy))
    assert {change.path for change in stat_.files} >= {"a.txt", "new.txt", "gone.txt"}
    assert sorted(p.name for p in hostile.markers.iterdir() if p.is_file()) == []
    assert plain_git(w.project, "rev-parse", "--verify", BRANCH).strip()


# --- the host repository the process runs in is never touched ---


def test_deleg_5_the_repository_the_process_runs_in_is_never_read_or_changed(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = make_repo(tmp_path.resolve() / "host")
    plain_git(host, "commit", "-q", "--allow-empty", "-m", "host")
    plain_git(host, "remote", "add", "origin", "https://example.invalid/host.git")
    plain_git(host, "config", "host.entry", "keep")
    plain_git(host, "branch", "hostbranch")
    before = (
        (host / ".git" / "config").read_bytes(),
        plain_git(host, "for-each-ref"),
        plain_git(host, "remote", "-v"),
        plain_git(host, "symbolic-ref", "HEAD"),
    )
    monkeypatch.chdir(host)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(host.parent))
    copy = run(make_copy(world.project, parent=world.parent, branch=BRANCH))
    agent_edits(copy)
    run(finish(copy, branch=BRANCH))
    run(bring_back(world.project, copy, branch=BRANCH))
    run(remove_copy(copy))
    for call in (
        make_copy(Path("proj"), parent=world.parent, branch="agentos/t2"),
        finish(Path("copy"), branch=BRANCH),
        bring_back(Path("proj"), Path("copy"), branch=BRANCH),
    ):
        with pytest.raises(WorkspaceError):
            run(call)
    assert (
        (host / ".git" / "config").read_bytes(),
        plain_git(host, "for-each-ref"),
        plain_git(host, "remote", "-v"),
        plain_git(host, "symbolic-ref", "HEAD"),
    ) == before
    assert list(world.parent.iterdir()) == []

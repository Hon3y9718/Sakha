"""Acceptance tests for the workspace folder (docs/PLAN.md, ACD 1 to 3)."""

import asyncio
import json
import os
import stat
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.cli.home import DATABASE_NAME
from agentos.core.grants import Grant
from agentos.core.secrets import Redactor
from agentos.core.time import Timestamp
from agentos.core.tools import ToolError
from agentos.store.audit import SqliteAuditLog
from agentos.tools.files import ListDirTool, ReadFileTool
from agentos.tools.folders import AllowedFolders
from agentos.tools.search import GlobTool, SearchTool
from agentos.tools.writes import WriteFileTool
from tests.cli.test_runtime import config_for
from tests.cli.test_runtime import start as start_runtime
from tests.support.replies import InOrder, text_reply, tool_call_reply
from tests.support.terminal import Terminal, configured

CONFIG = 'model = "openai:gpt-test"\n'


def terminal(tmp_path: Path, *replies: str) -> Terminal:
    term = configured(tmp_path, CONFIG)
    term.transport = InOrder(*replies, text_reply("Done."))
    return term


def start(term: Terminal) -> None:
    assert term.run("run", "hello") == 0


def workspace_grants(term: Terminal) -> list[dict[str, object]]:
    data = tomllib.loads((term.agentos / "config.toml").read_text())
    return data.get("grants", {}).get("folder", [])


def seen_by_model(term: Terminal) -> str:
    return json.dumps(term.transport.sent[-1].body)  # type: ignore[attr-defined]


def test_acd_1_the_first_start_creates_a_private_workspace_and_grants_it_without_a_question(
    tmp_path: Path,
) -> None:
    term = terminal(tmp_path)
    start(term)
    workspace = tmp_path / "AgentOS"
    assert workspace.is_dir()
    assert not workspace.is_symlink()
    assert stat.S_IMODE(workspace.stat().st_mode) == 0o700
    (grant,) = workspace_grants(term)
    assert grant["path"] == str(workspace.resolve())
    assert grant["mode"] == "write"
    assert grant["channel"] == "workspace"
    assert term.answers == []


def test_acd_1_the_workspace_grant_is_audited_like_any_grant(tmp_path: Path) -> None:
    term = terminal(tmp_path)
    start(term)
    log = SqliteAuditLog(term.agentos / DATABASE_NAME, Redactor([]))
    try:
        (event,) = [e for e in log.without_task() if e.kind == "grant_added"]
    finally:
        log.close()
    assert event.detail["path"] == str((tmp_path / "AgentOS").resolve())
    assert event.detail["mode"] == "write"
    assert event.detail["channel"] == "workspace"
    assert event.actor.kind == "user"


def test_acd_1_starting_again_changes_nothing(tmp_path: Path) -> None:
    term = terminal(tmp_path)
    start(term)
    before = (term.agentos / "config.toml").read_text()
    start(term)
    assert (term.agentos / "config.toml").read_text() == before


def test_acd_1_a_workspace_the_user_removed_stays_removed(tmp_path: Path) -> None:
    term = terminal(tmp_path)
    start(term)
    assert term.run("folders", "remove", str(tmp_path / "AgentOS")) == 0
    start(term)
    assert workspace_grants(term) == []
    assert (tmp_path / "AgentOS").is_dir()


def test_acd_1_the_first_start_on_a_home_with_no_config_keeps_the_config_valid(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path)
    term.environ = {"OPENAI_API_KEY": "sk-test-0123456789abcdef0123456789"}
    term.transport = InOrder(text_reply("Done."))
    start(term)
    assert len(workspace_grants(term)) == 1
    start(term)


def test_acd_2_in_the_workspace_a_file_is_created_with_no_folder_question(tmp_path: Path) -> None:
    target = tmp_path / "AgentOS" / "notes.txt"
    term = terminal(tmp_path, tool_call_reply("write_file", path=str(target), content="hello"))
    start(term)
    assert target.read_text() == "hello"


def test_acd_2_a_relative_path_lands_in_the_workspace(tmp_path: Path) -> None:
    term = terminal(tmp_path, tool_call_reply("write_file", path="rel.txt", content="hi"))
    start(term)
    assert (tmp_path / "AgentOS" / "rel.txt").read_text() == "hi"


def test_acd_2_the_shell_starts_in_the_workspace_when_no_project_folder_is_given(
    tmp_path: Path,
) -> None:
    async def go() -> str:
        runtime = await start_runtime(config_for("openai:gpt-test"), tmp_path)
        try:
            with runtime.folders.resolve(".") as target:
                return target.path
        finally:
            runtime.close()

    assert asyncio.run(go()) == str((tmp_path / "AgentOS").resolve())


def test_acd_2_in_the_workspace_files_are_listed_read_and_searched(tmp_path: Path) -> None:
    workspace = tmp_path / "AgentOS"
    workspace.mkdir(mode=0o700)
    (workspace / "plan.txt").write_text("needle in here")
    term = terminal(
        tmp_path,
        tool_call_reply("list_dir", path=str(workspace)),
        tool_call_reply("read_file", path=str(workspace / "plan.txt")),
        tool_call_reply("search", pattern="needle", path=str(workspace)),
    )
    start(term)
    bodies = [json.dumps(sent.body) for sent in term.transport.sent]  # type: ignore[attr-defined]
    assert "plan.txt" in bodies[1]
    assert "needle in here" in bodies[2]
    assert "needle" in bodies[3]
    assert "outside the allowed folders" not in " ".join(bodies[1:])


def test_acd_2_overwriting_a_workspace_file_still_needs_the_user(tmp_path: Path) -> None:
    workspace = tmp_path / "AgentOS"
    workspace.mkdir(mode=0o700)
    (workspace / "notes.txt").write_text("old")
    term = terminal(
        tmp_path,
        tool_call_reply(
            "write_file", path=str(workspace / "notes.txt"), content="new", overwrite="true"
        ),
    )
    start(term)
    assert (workspace / "notes.txt").read_text() == "old"


def test_acd_2_deleting_a_workspace_file_still_needs_the_user(tmp_path: Path) -> None:
    workspace = tmp_path / "AgentOS"
    workspace.mkdir(mode=0o700)
    (workspace / "notes.txt").write_text("keep")
    term = terminal(tmp_path, tool_call_reply("delete_file", path=str(workspace / "notes.txt")))
    start(term)
    assert (workspace / "notes.txt").read_text() == "keep"


KINDS = [
    "link",
    "link to the AgentOS home",
    "file",
    "is the AgentOS home",
    "above the AgentOS home",
]


def bad_workspace(tmp_path: Path, kind: str) -> Terminal:
    """A terminal whose ~/AgentOS cannot be used, in one of the ways in KINDS."""
    home = tmp_path / "user"
    home.mkdir()
    term = terminal(home)
    workspace = home / "AgentOS"
    match kind:
        case "link":
            (home / "elsewhere").mkdir()
            workspace.symlink_to(home / "elsewhere")
        case "link to the AgentOS home":
            workspace.symlink_to(term.agentos)
        case "file":
            workspace.write_text("not a folder")
        case "is the AgentOS home":
            term.environ["AGENTOS_HOME"] = str(workspace)
        case _:
            term.environ["AGENTOS_HOME"] = str(workspace / "state")
    agentos = Path(term.environ.get("AGENTOS_HOME", str(term.agentos)))
    agentos.mkdir(parents=True, exist_ok=True, mode=0o700)
    (agentos / "config.toml").write_text(CONFIG)
    (agentos / "config.toml").chmod(0o600)
    return term


@pytest.mark.parametrize("kind", KINDS)
def test_acd_3_a_workspace_that_is_a_link_a_file_or_overlaps_the_agentos_home_is_not_granted(
    tmp_path: Path, kind: str
) -> None:
    term = bad_workspace(tmp_path, kind)
    config = Path(term.environ.get("AGENTOS_HOME", str(term.agentos))) / "config.toml"
    start(term)
    assert config.read_text() == CONFIG


@pytest.mark.parametrize("kind", KINDS)
def test_acd_3_doctor_says_in_one_line_why_the_workspace_is_not_used(
    tmp_path: Path, kind: str
) -> None:
    term = bad_workspace(tmp_path, kind)
    term.run("doctor")
    (line,) = [line for line in term.out if "workspace" in line.lower()]
    assert "AgentOS" in line


def test_acd_3_doctor_has_no_workspace_complaint_for_a_normal_workspace(tmp_path: Path) -> None:
    term = terminal(tmp_path)
    start(term)
    term.out.clear()
    term.run("doctor")
    assert not [line for line in term.out if "workspace" in line.lower()]


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Path, Path, AllowedFolders]]:
    base = tmp_path_factory.mktemp("world").resolve()
    home, agentos, workspace = base / "home", base / "home" / ".agentos", base / "home" / "AgentOS"
    agentos.mkdir(parents=True)
    workspace.mkdir()
    (agentos / "secret.txt").write_text("TOPSECRET")
    (workspace / "inner").symlink_to(agentos)
    (workspace / "up").symlink_to(home)
    (home / "back").symlink_to(agentos)
    grant = Grant(str(workspace), "write", Timestamp(1), "workspace")
    folders = AllowedFolders([], home, agentos, [grant])
    yield home, agentos, folders
    folders.close()


_STEPS = st.sampled_from(
    [
        "..",
        ".",
        "inner",
        "up",
        "back",
        ".agentos",
        ".AGENTOS",
        ".Agentos",
        "AgentOS",
        "agentos",
        "secret.txt",
        "SECRET.TXT",
        "~",
    ]
)


@settings(max_examples=300, deadline=None)
@given(
    start=st.sampled_from(["", "/", "~/", "{home}/", "{workspace}/", "./"]),
    steps=st.lists(_STEPS, min_size=1, max_size=6),
)
def test_acd_3_no_spelling_of_a_path_reaches_the_agentos_home(
    world: tuple[Path, Path, AllowedFolders], start: str, steps: list[str]
) -> None:
    import asyncio

    home, agentos, folders = world
    raw = start.format(home=home, workspace=home / "AgentOS") + "/".join(steps)
    for run in (
        lambda: ReadFileTool(folders, 10000).run({"path": raw}),
        lambda: ListDirTool(folders).run({"path": raw}),
        lambda: GlobTool(folders).run({"pattern": "*", "path": raw}),
        lambda: SearchTool(folders, 10000).run({"pattern": "TOPSECRET", "path": raw}),
        lambda: WriteFileTool(folders).run({"path": raw, "content": "x"}),
    ):
        try:
            result = asyncio.run(run())
        except ToolError:
            continue
        assert "TOPSECRET" not in str(result)
    assert (agentos / "secret.txt").read_text() == "TOPSECRET"
    assert sorted(os.listdir(agentos)) == ["secret.txt"]

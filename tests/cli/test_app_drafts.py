"""Acceptance tests for skill drafts and git installs in the chat (docs/PLAN.md, CHAT 23, 24, 25).

Only the sandbox runner is faked (it answers git the way the real one would).
"""

import json
import uuid
from pathlib import Path

from agentos.cli.confirm import ConfirmScreen
from agentos.cli.drafted import drafted_names
from agentos.cli.runtime import GitSandbox
from agentos.cli.skillscreen import SkillReviewScreen
from agentos.core.audit import Actor, AuditEvent, Outcome
from agentos.core.ids import TaskId, UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.time import Timestamp
from agentos.skills.drafts import drafts_dir, list_drafts, save_draft
from agentos.skills.lock import read_lock
from tests.cli.test_app_skills import CONFIG, answer, command, on_screen
from tests.skills.test_gitclone import COMMIT, HOST, FakeRunner, report
from tests.support.chat import Chat, drive, until
from tests.support.replies import InOrder, text_reply, tool_call_reply

NEW = "2" * 40
ADDRESS = f"https://{HOST}/acme/report.git"
SECOND = "Do the thing better.\n"
SKILL_2 = b"---\nname: report\ndescription: Write the weekly report.\n---\n" + SECOND.encode()


def noticed(chat: Chat, text: str) -> bool:
    return any(text in t for t in chat.texts("notice"))


def draft(chat: Chat, name: str = "weekly", body: str = "Write it up.\n") -> None:
    save_draft(chat.home, name, "Does a job.", body)


def with_git(chat: Chat, tmp_path: Path, runner: FakeRunner | None = None) -> FakeRunner:
    """Gives the chat a fake sandbox runner and a shell path where git exists."""
    found = runner or FakeRunner()
    git = tmp_path / "gitbin"
    git.mkdir(exist_ok=True)
    (git / "git").write_text("#!/bin/sh\n")
    (git / "git").chmod(0o755)
    chat.runtime.git = GitSandbox(found, str(git), tmp_path)
    return found


# CHAT 24: the agent's tools


def test_chat_24_the_agent_can_propose_a_skill_but_has_no_tool_to_change_one(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        assert [n for n in chat.runtime.tool_names if "skill" in n] == [
            "propose_skill",
            "use_skill",
        ]

    drive(tmp_path, scenario, config=CONFIG)


# CHAT 25: drafts


def propose(name: str) -> str:
    reply = json.loads(tool_call_reply("propose_skill"))
    args = {"name": name, "description": "Does a job.", "body": "Do it.\n"}
    reply["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = json.dumps(args)
    return json.dumps(reply)


def test_chat_25_after_a_task_that_drafted_a_skill_the_chat_says_so(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("make me a skill")
        await until(lambda: noticed(chat, "The agent drafted a skill: weekly"), chat)
        assert "/skills drafts to review it." in chat.texts("notice")[-1]
        assert list_drafts(chat.home) == ("weekly",)
        assert read_lock(chat.home) == ()

    drive(tmp_path, scenario, InOrder(propose("weekly"), text_reply("Drafted.")), config=CONFIG)


def test_chat_25_a_draft_that_was_refused_is_not_announced(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("make me a skill")
        await chat.pilot.pause(0.3)
        assert not noticed(chat, "drafted")
        assert list_drafts(chat.home) == ()

    drive(tmp_path, scenario, InOrder(propose("Bad Name"), text_reply("No.")), config=CONFIG)


def test_chat_25_drafts_lists_the_drafts_and_says_when_there_are_none(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await command(chat, "/skills drafts")
        await until(lambda: noticed(chat, "No drafts"), chat)
        draft(chat, "weekly")
        draft(chat, "daily")
        await command(chat, "/skills drafts")
        await until(lambda: noticed(chat, "weekly"), chat)
        listing = chat.texts("notice")[-1]
        assert listing.index("daily") < listing.index("weekly")
        assert "/skills drafts <name>" in listing

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_25_the_review_reads_the_draft_again_and_yes_installs_and_enables_it(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        draft(chat)
        (drafts_dir(chat.home) / "weekly" / "SKILL.md").write_text(
            "---\nname: weekly\ndescription: Does a job.\n---\nEdited by the user.\n"
        )
        await command(chat, "/skills drafts weekly")
        review = await answer(chat, SkillReviewScreen, "1")
        assert "Edited by the user." in review
        assert "draft" in review
        await until(lambda: bool(read_lock(chat.home)), chat)
        (entry,) = read_lock(chat.home)
        assert (entry.name, entry.source, entry.commit, entry.enabled) == (
            "weekly",
            "draft",
            None,
            True,
        )
        assert (chat.home / "skills" / "weekly" / "SKILL.md").is_file()
        (event,) = [e for e in chat.runtime.audit.without_task() if e.kind == "skill_installed"]
        assert event.detail["source"] == "draft"

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_25_no_keeps_the_draft_and_installs_nothing(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        draft(chat)
        await command(chat, "/skills drafts weekly")
        await answer(chat, SkillReviewScreen, "2")
        await chat.pilot.pause(0.3)
        assert read_lock(chat.home) == ()
        assert list_drafts(chat.home) == ("weekly",)

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_25_a_draft_that_is_not_there_says_so(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await command(chat, "/skills drafts ghost")
        await until(lambda: noticed(chat, "no draft named ghost"), chat)
        assert not on_screen(chat, SkillReviewScreen)

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_25_remove_asks_first_and_yes_moves_the_draft_to_the_trash(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        draft(chat)
        await command(chat, "/skills drafts remove weekly")
        await answer(chat, ConfirmScreen, "2")
        await chat.pilot.pause(0.3)
        assert list_drafts(chat.home) == ("weekly",)
        assert chat.trashed == []
        await command(chat, "/skills drafts remove weekly")
        await answer(chat, ConfirmScreen, "1")
        await until(lambda: bool(chat.trashed), chat)
        assert chat.trashed == [str(drafts_dir(chat.home) / "weekly")]

    drive(tmp_path, scenario, config=CONFIG)


# CHAT 23: git addresses


async def install_git(chat: Chat) -> None:
    await command(chat, f"/skills install {ADDRESS}")
    await answer(chat, ConfirmScreen, "1")
    await answer(chat, SkillReviewScreen, "1")
    await until(lambda: bool(read_lock(chat.home)), chat)


def test_chat_23_a_git_address_asks_about_its_one_host_shows_the_commit_and_records_both(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        with_git(chat, tmp_path)
        await command(chat, f"/skills install {ADDRESS}#v1")
        assert HOST in await answer(chat, ConfirmScreen, "1")
        assert COMMIT in await answer(chat, SkillReviewScreen, "1")
        await until(lambda: bool(read_lock(chat.home)), chat)
        (entry,) = read_lock(chat.home)
        assert (entry.source, entry.commit) == (f"{ADDRESS}#v1", COMMIT)
        assert (chat.home / "skills" / "report" / "SKILL.md").is_file()

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_23_refusing_the_host_or_the_review_installs_nothing(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        runner = with_git(chat, tmp_path)
        await command(chat, f"/skills install {ADDRESS}")
        await answer(chat, ConfirmScreen, "2")
        await chat.pilot.pause(0.3)
        assert runner.requests == []
        await command(chat, f"/skills install {ADDRESS}")
        await answer(chat, ConfirmScreen, "1")
        await answer(chat, SkillReviewScreen, "2")
        await chat.pilot.pause(0.3)
        assert read_lock(chat.home) == ()

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_23_with_the_shell_off_a_git_address_says_so_and_asks_nothing(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await command(chat, f"/skills install {ADDRESS}")
        await until(lambda: noticed(chat, "shell"), chat)
        assert not on_screen(chat, ConfirmScreen)

    drive(tmp_path, scenario, config=CONFIG + "[shell]\nenabled = false\n")


def test_chat_23_without_git_it_says_git_is_missing_and_keeps_nothing(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        with_git(chat, tmp_path)
        chat.runtime.git = GitSandbox(FakeRunner(), str(tmp_path / "nowhere"), tmp_path)
        await command(chat, f"/skills install {ADDRESS}")
        await answer(chat, ConfirmScreen, "1")
        await until(lambda: noticed(chat, "git is not installed"), chat)
        assert read_lock(chat.home) == ()

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_23_update_says_up_to_date_for_the_same_commit_and_reviews_a_new_one(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        with_git(chat, tmp_path)
        await install_git(chat)
        await command(chat, "/skills update report")
        await answer(chat, ConfirmScreen, "1")
        await until(lambda: noticed(chat, "up to date"), chat)
        assert not on_screen(chat, SkillReviewScreen)
        newer = FakeRunner({"SKILL.md": SKILL_2}, {"rev-parse": lambda: report(NEW + "\n")})
        with_git(chat, tmp_path, newer)
        await command(chat, "/skills update report")
        await answer(chat, ConfirmScreen, "1")
        review = await answer(chat, SkillReviewScreen, "1")
        assert COMMIT in review
        assert NEW in review
        await until(lambda: read_lock(chat.home)[0].commit == NEW, chat)
        assert SECOND in (chat.home / "skills" / "report" / "SKILL.md").read_text()

    drive(tmp_path, scenario, config=CONFIG)


# Finding the drafted names in a task's audit records

TASK = TaskId.new()


def event(kind: str, detail: JsonObject, outcome: Outcome = "ok") -> AuditEvent:
    return AuditEvent(
        uuid.uuid7(),
        Timestamp(1),
        UserId.local(),
        TASK,
        Actor("agent", "tool-loop"),
        kind,
        outcome,
        detail,
    )


def called(tool: str, name: str) -> AuditEvent:
    return event("tool_called", {"tool": tool, "args": {"name": name}})


def returned(tool: str, outcome: Outcome = "ok") -> AuditEvent:
    return event("tool_returned", {"tool": tool}, outcome)


def test_chat_25_only_proposals_that_returned_ok_count_each_name_once_in_order() -> None:
    events = [
        called("propose_skill", "b-one"),
        returned("propose_skill"),
        called("propose_skill", "refused"),
        returned("propose_skill", "error"),
        called("use_skill", "loaded"),
        returned("use_skill"),
        called("propose_skill", "a-two"),
        returned("propose_skill"),
        called("propose_skill", "b-one"),
        returned("propose_skill"),
    ]
    assert drafted_names(events) == ["b-one", "a-two"]


def test_chat_25_a_call_with_no_usable_name_gives_nothing() -> None:
    events = [
        event("tool_called", {"tool": "propose_skill", "args": {"name": 5}}),
        returned("propose_skill"),
        event("tool_called", {"tool": "propose_skill"}),
        returned("propose_skill"),
        returned("propose_skill"),
    ]
    assert drafted_names(events) == []

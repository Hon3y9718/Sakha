"""Acceptance tests for the skills screen and commands in the chat (docs/PLAN.md, CHAT 7 to 10)."""

import json
import shutil
import stat
from pathlib import Path
from typing import Any

import pytest
from textual.screen import Screen
from textual.widgets import Collapsible, OptionList, Static

from agentos.cli.confirm import ConfirmScreen
from agentos.cli.skillscreen import SkillReviewScreen
from agentos.core.audit import AuditError
from agentos.skills.checks import check
from agentos.skills.library import install
from agentos.skills.lock import read_lock
from agentos.store.audit import SqliteAuditLog
from tests.support.chat import Chat, drive, until
from tests.support.replies import InOrder, text_reply, tool_call_reply
from tests.support.transport import FixtureTransport

RLO = chr(0x202E)
CONFIG = (
    'model = "openai:gpt-test"\n[files]\nallowed = ["{work}"]\n'
    '[skills]\nfolders = ["{work}-skills"]\nwarn_above = 1\n'
)


def make(parent: Path, name: str, body: str = "Body of the skill.\n", **files: str) -> Path:
    folder = parent / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: Does a job.\nargument-hint: '[topic]'\n---\n{body}"
    )
    for path, text in files.items():
        (folder / path).write_text(text)
    return folder


def on_screen(chat: Chat, kind: type[Screen[Any]]) -> bool:
    return isinstance(chat.app.screen, kind)


def screen_words(chat: Chat) -> str:
    return " ".join(str(widget.render()) for widget in chat.app.screen.query(Static))


async def answer(chat: Chat, kind: type[Screen[Any]], key: str) -> str:
    await until(lambda: on_screen(chat, kind), chat)
    words = screen_words(chat)
    await chat.press(key)
    return words


async def command(chat: Chat, text: str) -> None:
    await chat.write(text)
    await chat.press("enter")


async def install_it(chat: Chat, folder: Path) -> None:
    await command(chat, f"/skills install {folder}")
    await answer(chat, SkillReviewScreen, "1")
    await until(lambda: any("Installed" in t for t in chat.texts("notice")), chat)


def events(chat: Chat) -> list[Any]:
    return [e for e in chat.runtime.audit.without_task() if e.kind.startswith("skill_")]


def sent_text(transport: FixtureTransport) -> str:
    return str(transport.sent[-1].body["messages"][-1]["content"])  # type: ignore[index]


def source(tmp_path: Path, name: str = "report", **kwargs: Any) -> Path:
    return make(tmp_path / "src", name, **kwargs)


# CHAT 7: install


def test_chat_7_the_review_screen_shows_what_will_be_kept_and_nothing_is_kept_yet(
    tmp_path: Path,
) -> None:
    folder = source(tmp_path, run_sh="#!/bin/sh\necho hi\n")

    async def scenario(chat: Chat) -> None:
        await command(chat, f"/skills install {folder}")
        words = await answer(chat, SkillReviewScreen, "2")
        for fact in ("report", "Does a job.", str(folder), check(folder).hash, "run_sh", "script"):
            assert fact in words
        assert "Body of the skill." in words
        assert "estimate" in words
        assert not (chat.home / "skills" / "report").exists()
        assert read_lock(chat.home) == ()
        assert events(chat) == []

    drive(tmp_path, scenario, config=CONFIG)


@pytest.mark.parametrize("key", ["escape", "2", "enter", "n"])
def test_chat_7_anything_but_yes_keeps_nothing_and_enter_alone_is_never_yes(
    key: str, tmp_path: Path
) -> None:
    folder = source(tmp_path)

    async def scenario(chat: Chat) -> None:
        await command(chat, f"/skills install {folder}")
        await answer(chat, SkillReviewScreen, key)
        await chat.pilot.pause(0.3)
        assert not (chat.home / "skills").exists()
        assert read_lock(chat.home) == ()

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_7_yes_keeps_the_skill_private_enables_it_and_audits_it_without_content(
    tmp_path: Path,
) -> None:
    folder = source(tmp_path, run_sh="#!/bin/sh\n")

    async def scenario(chat: Chat) -> None:
        await install_it(chat, folder)
        kept = chat.home / "skills" / "report"
        assert stat.S_IMODE(kept.stat().st_mode) == 0o700
        assert stat.S_IMODE((kept / "SKILL.md").stat().st_mode) == 0o600
        assert (kept / "run_sh").read_text() == "#!/bin/sh\n"
        (entry,) = read_lock(chat.home)
        assert (entry.name, entry.enabled, entry.source) == ("report", True, str(folder))
        (event,) = events(chat)
        assert (event.kind, event.outcome, event.task) == ("skill_installed", "ok", None)
        assert (event.actor.kind, event.actor.name) == ("user", "cli")
        assert event.detail == {
            "name": "report",
            "source": str(folder),
            "commit": None,
            "hash": entry.hash,
        }
        assert "Body of the skill" not in str(event)

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_7_a_zip_installs_the_same_way(tmp_path: Path) -> None:
    folder = source(tmp_path)
    archive = Path(shutil.make_archive(str(tmp_path / "report"), "zip", folder))

    async def scenario(chat: Chat) -> None:
        await install_it(chat, archive)
        assert (chat.home / "skills" / "report" / "SKILL.md").is_file()

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_7_an_installed_name_is_refused_with_the_way_to_update(tmp_path: Path) -> None:
    folder = source(tmp_path)

    async def scenario(chat: Chat) -> None:
        await install_it(chat, folder)
        await command(chat, f"/skills install {folder}")
        await until(
            lambda: any("use /skills update report" in t for t in chat.texts("notice")), chat
        )
        assert not on_screen(chat, SkillReviewScreen)
        assert len(events(chat)) == 1

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_7_a_source_that_fails_the_check_says_why_and_shows_no_review(
    tmp_path: Path,
) -> None:
    broken = tmp_path / "src" / "broken"
    broken.mkdir(parents=True)
    (broken / "SKILL.md").write_text("no header here")

    async def scenario(chat: Chat) -> None:
        await command(chat, f"/skills install {broken}")
        await until(lambda: any("header" in t for t in chat.texts("notice")), chat)
        assert not on_screen(chat, SkillReviewScreen)
        await command(chat, "/skills install")
        await until(lambda: any("install" in t.lower() for t in chat.texts("notice")[1:]), chat)
        assert read_lock(chat.home) == ()

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_7_if_the_audit_log_cannot_be_written_nothing_is_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = source(tmp_path)

    def broken(self: SqliteAuditLog, event: object) -> None:
        raise AuditError("disk full")

    async def scenario(chat: Chat) -> None:
        monkeypatch.setattr(SqliteAuditLog, "append", broken)
        await command(chat, f"/skills install {folder}")
        await answer(chat, SkillReviewScreen, "1")
        await until(lambda: any("recorded" in t for t in chat.texts("error")), chat)
        assert not (chat.home / "skills" / "report").exists()
        assert read_lock(chat.home) == ()

    drive(tmp_path, scenario, config=CONFIG)


# CHAT 8: the list and changes


def test_chat_8_the_list_shows_every_state_with_labelled_estimates(tmp_path: Path) -> None:
    folder = source(tmp_path)
    make(tmp_path / "work-skills", "unreviewed")

    async def scenario(chat: Chat) -> None:
        await install_it(chat, folder)
        await command(chat, "/skills")
        await until(lambda: any("unreviewed" in t for t in chat.texts("notice")), chat)
        text = next(t for t in chat.texts("notice") if "unreviewed" in t)
        report = next(line for line in text.splitlines() if "report" in line)
        assert "enabled" in report
        assert "estimate" in report
        assert "needs review" in next(line for line in text.splitlines() if "unreviewed" in line)

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_8_disable_and_enable_change_the_lock_and_are_audited_first(tmp_path: Path) -> None:
    folder = source(tmp_path)

    async def scenario(chat: Chat) -> None:
        await install_it(chat, folder)
        await command(chat, "/skills disable report")
        await until(lambda: not read_lock(chat.home)[0].enabled, chat)
        await command(chat, "/skills enable report")
        await until(lambda: read_lock(chat.home)[0].enabled, chat)
        assert [(e.kind, e.detail["name"]) for e in events(chat)] == [
            ("skill_installed", "report"),
            ("skill_disabled", "report"),
            ("skill_enabled", "report"),
        ]
        assert events(chat)[1].detail["hash"] == read_lock(chat.home)[0].hash

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_8_an_unknown_name_is_said_and_nothing_is_recorded(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await command(chat, "/skills enable nothing")
        await until(lambda: any("not installed" in t for t in chat.texts("notice")), chat)
        assert events(chat) == []

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_8_a_change_that_cannot_be_recorded_is_not_made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = source(tmp_path)

    async def scenario(chat: Chat) -> None:
        await install_it(chat, folder)

        def broken(self: SqliteAuditLog, event: object) -> None:
            raise AuditError("disk full")

        monkeypatch.setattr(SqliteAuditLog, "append", broken)
        await command(chat, "/skills disable report")
        await until(lambda: bool(chat.texts("error")), chat)
        assert read_lock(chat.home)[0].enabled is True

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_8_update_shows_the_changed_files_and_only_yes_replaces_the_skill(
    tmp_path: Path,
) -> None:
    folder = source(tmp_path, notes="one\n", old="x\n")

    async def scenario(chat: Chat) -> None:
        await install_it(chat, folder)
        (folder / "notes").write_text("two\n")
        (folder / "old").unlink()
        (folder / "fresh").write_text("new\n")
        before = read_lock(chat.home)[0].hash
        await command(chat, "/skills update report")
        words = await answer(chat, SkillReviewScreen, "2")
        for path, word in (("notes", "changed"), ("old", "removed"), ("fresh", "added")):
            assert any(path in line and word in line.lower() for line in words.splitlines())
        assert read_lock(chat.home)[0].hash == before
        await command(chat, "/skills update report")
        await answer(chat, SkillReviewScreen, "1")
        await until(lambda: read_lock(chat.home)[0].hash != before, chat)
        assert (chat.home / "skills" / "report" / "fresh").read_text() == "new\n"
        assert [e.kind for e in events(chat)] == ["skill_installed", "skill_updated"]

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_8_update_of_an_unchanged_source_says_up_to_date_and_changes_nothing(
    tmp_path: Path,
) -> None:
    folder = source(tmp_path)

    async def scenario(chat: Chat) -> None:
        await install_it(chat, folder)
        await command(chat, "/skills update report")
        await until(lambda: any("up to date" in t for t in chat.texts("notice")), chat)
        assert not on_screen(chat, SkillReviewScreen)
        assert len(events(chat)) == 1

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_8_review_approves_a_skill_that_needs_it_and_only_on_yes(tmp_path: Path) -> None:
    make(tmp_path / "work-skills", "listed")

    async def scenario(chat: Chat) -> None:
        await command(chat, "/skills review listed")
        await answer(chat, SkillReviewScreen, "2")
        await chat.pilot.pause(0.2)
        assert read_lock(chat.home) == ()
        await command(chat, "/skills review listed")
        await answer(chat, SkillReviewScreen, "1")
        await until(lambda: bool(read_lock(chat.home)), chat)
        assert [e.kind for e in events(chat)] == ["skill_reviewed"]
        assert events(chat)[0].detail["name"] == "listed"

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_8_review_of_a_skill_that_needs_none_says_so(tmp_path: Path) -> None:
    folder = source(tmp_path)

    async def scenario(chat: Chat) -> None:
        await install_it(chat, folder)
        await command(chat, "/skills review report")
        await until(lambda: any("nothing to review" in t for t in chat.texts("notice")), chat)
        assert not on_screen(chat, SkillReviewScreen)

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_8_remove_asks_then_trashes_the_folder_and_drops_the_lock_entry(
    tmp_path: Path,
) -> None:
    folder = source(tmp_path)

    async def scenario(chat: Chat) -> None:
        await install_it(chat, folder)
        kept = chat.home / "skills" / "report"
        await command(chat, "/skills remove report")
        await answer(chat, ConfirmScreen, "2")
        await chat.pilot.pause(0.2)
        assert kept.is_dir()
        assert chat.trashed == []
        await command(chat, "/skills remove report")
        await answer(chat, ConfirmScreen, "1")
        await until(lambda: bool(chat.trashed), chat)
        assert chat.trashed == [str(kept)]
        assert read_lock(chat.home) == ()
        assert [e.kind for e in events(chat)] == ["skill_installed", "skill_removed"]

    drive(tmp_path, scenario, config=CONFIG)


# CHAT 9: using a skill


def test_chat_9_a_skill_runs_with_its_body_in_a_named_block_and_the_prompt_appended(
    tmp_path: Path,
) -> None:
    folder = source(tmp_path)

    async def scenario(chat: Chat) -> None:
        await install_it(chat, folder)
        await chat.send("/report this week's mail")
        digest = read_lock(chat.home)[0].hash
        message = sent_text(transport)
        assert f'<skill name="report" sha256="{digest}">' in message
        assert "reviewed and installed" in message
        assert "Body of the skill." in message
        assert message.rstrip().endswith("ARGUMENTS: this week's mail\n</skill>")
        assert chat.texts("user")[-1] == "> /report this week's mail"
        (opener,) = chat.app.query(Collapsible)
        assert opener.title == "skill: report"
        assert opener.collapsed is True
        assert opener.query_one(".skill-text", Static).render() == message

    transport = FixtureTransport(reply=text_reply("Hello!"))
    drive(tmp_path, scenario, transport, config=CONFIG)


def test_chat_9_a_placeholder_is_replaced_and_nothing_is_appended(tmp_path: Path) -> None:
    folder = source(tmp_path, body="Write about $ARGUMENTS now.\n")

    async def scenario(chat: Chat) -> None:
        await install_it(chat, folder)
        await chat.send("/report cats")
        message = sent_text(transport)
        assert "Write about cats now." in message
        assert "ARGUMENTS:" not in message

    transport = FixtureTransport(reply=text_reply("Hello!"))
    drive(tmp_path, scenario, transport, config=CONFIG)


@pytest.mark.parametrize("state", ["disabled", "unreviewed", "hidden-from-users"])
def test_chat_9_only_an_enabled_user_invocable_skill_runs(state: str, tmp_path: Path) -> None:
    folder = source(tmp_path)
    if state == "hidden-from-users":
        (folder / "SKILL.md").write_text(
            "---\nname: report\ndescription: d\nuser-invocable: false\n---\nB\n"
        )
    if state == "unreviewed":
        make(tmp_path / "work-skills", "report")

    async def scenario(chat: Chat) -> None:
        if state != "unreviewed":
            await install_it(chat, folder)
        if state == "disabled":
            await command(chat, "/skills disable report")
            await until(lambda: not read_lock(chat.home)[0].enabled, chat)
        await chat.send("/report now")
        assert chat.app.tasks_run == 0
        assert any(
            "no /report" in t.lower() or "There is no /report" in t for t in chat.texts("notice")
        )

    transport = FixtureTransport(reply=text_reply("Hello!"))
    drive(tmp_path, scenario, transport, config=CONFIG)
    assert transport.sent == []


def test_chat_9_a_built_in_wins_a_name_clash_and_the_list_shows_it(tmp_path: Path) -> None:
    folder = make(tmp_path / "src", "status")

    async def scenario(chat: Chat) -> None:
        await install_it(chat, folder)
        await chat.send("/status")
        assert any("Model:" in t for t in chat.texts("notice"))
        await command(chat, "/skills")
        await until(lambda: any("built-in" in t for t in chat.texts("notice")), chat)

    transport = FixtureTransport(reply=text_reply("Hello!"))
    drive(tmp_path, scenario, transport, config=CONFIG)
    assert transport.sent == []


def test_chat_9_the_menu_offers_enabled_skills_after_the_built_ins_and_enter_fills_the_box(
    tmp_path: Path,
) -> None:
    folder = source(tmp_path)

    async def scenario(chat: Chat) -> None:
        await install_it(chat, folder)
        await chat.write("/")
        menu = chat.app.query_one("#menu", OptionList)
        assert menu.option_count == 14
        last = str(menu.get_option_at_index(13).prompt)
        assert "/report" in last
        assert "Does a job." in last
        assert "[topic]" in last
        chat.prompt.clear()
        await chat.write("/rep")
        await chat.press("enter")
        assert chat.prompt.text == "/report "
        assert chat.app.tasks_run == 0

    drive(tmp_path, scenario, config=CONFIG)


# CHAT 10: the hint


def test_chat_10_the_hint_line_warns_above_warn_above_and_is_labelled(tmp_path: Path) -> None:
    first = source(tmp_path, "report")
    second = source(tmp_path, "digest")

    async def scenario(chat: Chat) -> None:
        await install_it(chat, first)
        assert chat.text_of("#hint-left") == "? for shortcuts"
        await install_it(chat, second)
        hint = chat.text_of("#hint-left")
        assert "2 skills enabled, about " in hint
        assert "tokens on every request (estimate). /skills to trim." in hint
        await command(chat, "/skills disable digest")
        await until(lambda: chat.text_of("#hint-left") == "? for shortcuts", chat)

    drive(tmp_path, scenario, config=CONFIG)


# CHAT 18 and 21: the catalogue, the session list and the order


def keep_all(chat: Chat, tmp_path: Path, *names: str) -> None:
    for name in names:
        folder = source(tmp_path, name)
        install(chat.home, check(folder), str(folder), None, 1)


def load_reply(name: str) -> str:
    reply = json.loads(tool_call_reply("use_skill"))
    reply["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = json.dumps(
        {"name": name}
    )
    return json.dumps(reply)


def system_sent(transport: FixtureTransport) -> str:
    return str(transport.sent[-1].body["messages"][0]["content"])  # type: ignore[index]


def test_chat_21_use_limits_the_catalogue_for_the_session_and_reset_ends_it(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        keep_all(chat, tmp_path, "report", "digest")
        await command(chat, "/skills use report")
        await until(lambda: any("report" in t for t in chat.texts("notice")), chat)
        await chat.send("hi")
        assert "- report: " in system_sent(transport)
        assert "- digest: " not in system_sent(transport)
        assert [e.enabled for e in read_lock(chat.home)] == [True, True]
        await command(chat, "/skills reset")
        await chat.send("hi again")
        assert "- digest: " in system_sent(transport)

    transport = FixtureTransport(reply=text_reply("Hello!"))
    drive(tmp_path, scenario, transport, config=CONFIG)


def test_chat_21_use_with_a_name_that_is_not_offered_says_so_and_limits_nothing(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        keep_all(chat, tmp_path, "report")
        await command(chat, "/skills use report ghost")
        await until(lambda: any("ghost" in t for t in chat.texts("notice")), chat)
        await chat.send("hi")
        assert "- report: " in system_sent(transport)

    transport = FixtureTransport(reply=text_reply("Hello!"))
    drive(tmp_path, scenario, transport, config=CONFIG)


def test_chat_21_the_list_puts_the_most_loaded_skill_first(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        keep_all(chat, tmp_path, "alpha", "beta")
        await chat.send("load it")
        await command(chat, "/skills")
        await until(lambda: any("beta" in t for t in chat.texts("notice")), chat)
        lines = next(t for t in chat.texts("notice") if "beta" in t).splitlines()
        assert [line.split()[0] for line in lines[:2]] == ["beta", "alpha"]

    drive(
        tmp_path,
        scenario,
        InOrder(load_reply("beta"), text_reply("done")),
        config=CONFIG,
    )


def test_chat_18_the_list_and_the_hint_say_how_many_skills_the_catalogue_left_out(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        keep_all(chat, tmp_path, *[f"skill-{n:02}" for n in range(30)])
        await command(chat, "/skills")
        await until(lambda: any("skill-00" in t for t in chat.texts("notice")), chat)
        left_out = chat.runtime.catalogue().left_out
        assert left_out > 0
        text = next(t for t in chat.texts("notice") if "skill-00" in t)
        assert f"{left_out} skills left out of the agent's catalogue" in text
        assert f"{left_out} left out of the agent's catalogue" in chat.text_of("#hint-left")

    drive(tmp_path, scenario, config=CONFIG + "catalogue_chars = 500\n")


@pytest.mark.parametrize("action", ["enable", "disable", "update", "review", "remove"])
@pytest.mark.parametrize("name", ["../config.toml", "../../Documents", "a/b", "/etc", ".", ".."])
def test_chat_8_a_name_that_is_not_a_skill_name_is_refused_and_nothing_is_touched(
    tmp_path: Path, action: str, name: str
) -> None:
    folder = source(tmp_path)

    async def scenario(chat: Chat) -> None:
        await install_it(chat, folder)
        (chat.home / "config.toml").write_text("keep")
        before = read_lock(chat.home)
        await command(chat, f"/skills {action} {name}")
        await until(lambda: any("not a skill name" in t for t in chat.texts("notice")), chat)
        assert not on_screen(chat, ConfirmScreen)
        assert not on_screen(chat, SkillReviewScreen)
        assert chat.trashed == []
        assert (chat.home / "config.toml").read_text() == "keep"
        assert read_lock(chat.home) == before
        assert [e.kind for e in events(chat)] == ["skill_installed"]

    drive(tmp_path, scenario, config=CONFIG)

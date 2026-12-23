"""Acceptance tests for showing the loaded project notes (docs/PLAN.md, CODE 9)."""

from pathlib import Path

from tests.support.chat import Chat, drive


def test_code_9_the_welcome_and_the_status_say_which_notes_were_loaded(tmp_path: Path) -> None:
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "AGENTOS.md").write_text("Use tabs.")
    note = str((tmp_path / "work").resolve() / "AGENTOS.md")

    async def scenario(chat: Chat) -> None:
        assert note in chat.blocks()[0][1]
        await chat.send("/status")
        assert note in chat.texts("notice")[-1]

    drive(tmp_path, scenario)


def test_code_9_with_no_notes_the_welcome_and_the_status_say_none(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        assert "notes: none" in chat.blocks()[0][1]
        await chat.send("/status")
        assert "Notes:   none" in chat.texts("notice")[-1]

    drive(tmp_path, scenario)

"""Acceptance tests for the chat's question screen (docs/PLAN.md, ELI 5)."""

import asyncio
from pathlib import Path

import pytest
from textual.widgets import OptionList

from agentos.cli.questionscreen import QuestionScreen, TerminalQuestionAsker
from agentos.core.approval import QuestionAnswer, QuestionReply, UserCancelled, UserChannel
from agentos.core.elicitation import FormQuestion, Question, UrlQuestion
from tests.cli.test_app_domains import on_screen, screen_words
from tests.support.chat import Chat, drive, until

CHOICE = FormQuestion("Which calendar?", "calendar", ("work", "home"))
LINK = UrlQuestion(
    "Sign in please", "https://accounts.example.com/login", "accounts.example.com", "e1"
)


class Opened:
    def __init__(self) -> None:
        self.urls: list[str] = []

    def __call__(self, url: str) -> None:
        self.urls.append(url)


async def shown(
    chat: Chat, question: Question, key: str, server: str = "cal"
) -> tuple[QuestionAnswer, str, Opened]:
    """Asks the question, notes what the screen says, presses the key and gives the answer."""
    opened = Opened()
    asker = TerminalQuestionAsker(chat.app, opened)
    pending = asyncio.ensure_future(asker.ask(server, question))
    await until(lambda: on_screen(chat, QuestionScreen), chat)
    words = screen_words(chat)
    options = chat.app.screen.query_one("#choices", OptionList)
    words += " " + " ".join(
        str(options.get_option_at_index(i).prompt) for i in range(options.option_count)
    )
    await chat.press(key)
    return await pending, words, opened


def test_eli_5_a_choice_question_shows_the_server_and_choices_and_yes_gives_the_choice(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        answer, words, opened = await shown(chat, CHOICE, "1")
        assert "cal asks: Which calendar?" in words
        assert "Yes: work" in words
        assert "Always yes: home" in words
        assert "No" in words
        assert answer == QuestionAnswer(QuestionReply.YES, UserChannel.CLI, "work")
        assert opened.urls == []

    drive(tmp_path, scenario)


def test_eli_5_always_yes_on_a_choice_gives_that_choice(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        answer, _, _ = await shown(chat, CHOICE, "4")
        assert answer == QuestionAnswer(QuestionReply.ALWAYS, UserChannel.CLI, "home")

    drive(tmp_path, scenario)


def test_eli_5_the_default_is_no_and_enter_alone_is_not_an_answer(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        answer, _, _ = await shown(chat, FormQuestion("Go on?"), "enter")
        assert answer.reply is QuestionReply.NO

    drive(tmp_path, scenario)


def test_eli_5_escape_cancels(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        answer, _, _ = await shown(chat, FormQuestion("Go on?"), "escape")
        assert answer.reply is QuestionReply.CANCEL

    drive(tmp_path, scenario)


def test_eli_5_ctrl_c_cancels_the_task(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        with pytest.raises(UserCancelled):
            await shown(chat, FormQuestion("Go on?"), "ctrl+c")

    drive(tmp_path, scenario)


def test_eli_5_an_address_question_shows_the_full_address_and_host_and_yes_opens_it(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        answer, words, opened = await shown(chat, LINK, "1")
        assert "cal wants to open: https://accounts.example.com/login" in words
        assert "Site: accounts.example.com" in words
        assert answer.reply is QuestionReply.YES
        assert opened.urls == [LINK.url]

    drive(tmp_path, scenario)


def test_eli_5_no_or_escape_on_an_address_opens_nothing(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        for key, reply in (("3", QuestionReply.NO), ("escape", QuestionReply.CANCEL)):
            answer, _, opened = await shown(chat, LINK, key)
            assert (answer.reply, opened.urls) == (reply, [])

    drive(tmp_path, scenario)


def test_eli_5_always_yes_on_an_address_opens_it(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        answer, _, opened = await shown(chat, LINK, "2")
        assert (answer.reply, opened.urls) == (QuestionReply.ALWAYS, [LINK.url])

    drive(tmp_path, scenario)


def test_eli_5_the_server_name_and_choices_cannot_inject_control_characters(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        question = FormQuestion("pick", "f", ("a\x1b[2Jb",))
        _, words, _ = await shown(chat, question, "escape", server="evil\x1b[31m")
        assert "\x1b" not in words

    drive(tmp_path, scenario)

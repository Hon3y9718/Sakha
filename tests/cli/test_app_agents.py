"""Acceptance tests for the agents panel and the shared approval queue (CHAT 26 to 28).

There is no delegation yet, so a second agent is a test double that reports events and asks for
approval through the same reporter and approver the main agent uses.
"""

import asyncio
import uuid
from pathlib import Path

from rich.text import Text
from textual.widgets import OptionList, Static

from agentos.cli.app import ChatApp
from agentos.cli.approval import ApprovalScreen
from agentos.core.approval import ApprovalAnswer, ApprovalDecision, ApprovalRequest
from agentos.core.ids import TaskId, UserId
from agentos.core.reporter import (
    AgentEvent,
    ApprovalAnswered,
    ApprovalAsked,
    ModelSaid,
    TaskFinished,
    TaskStarted,
    ToolFinished,
    ToolStarted,
)
from agentos.core.task import Failed, Succeeded
from tests.support.chat import Chat, drive, plain, until
from tests.support.replies import text_reply
from tests.support.transport import FixtureTransport

RLO = chr(0x202E)


class Other:
    """A second agent: it reports and asks for approval as another agent would."""

    def __init__(self, app: ChatApp, name: str) -> None:
        self.app = app
        self.name = name
        self.task = TaskId.new()

    def report(self, event: AgentEvent) -> None:
        self.app.reporter.report(event)

    def start(self) -> None:
        self.report(TaskStarted(self.task, self.name, 0, "work"))

    def say(self, text: str) -> None:
        self.report(ModelSaid(self.task, self.name, 1, text))

    def use_tool(self, tool: str) -> None:
        self.report(ToolStarted(self.task, self.name, 1, "c1", tool, "args"))
        self.report(ToolFinished(self.task, self.name, 1, "c1", tool, True, "ok"))

    def finish(self, succeeded: bool = True) -> None:
        status = Succeeded("ok") if succeeded else Failed("broke")
        self.report(TaskFinished(self.task, self.name, 2, status))

    def ask(self, summary: str) -> asyncio.Task[ApprovalDecision]:
        self.report(ApprovalAsked(self.task, self.name, 1, "c2", "shell", summary, "risky"))
        request = ApprovalRequest(
            uuid.uuid7(), self.task, UserId.local(), "shell", summary, "risky", self.name
        )
        return asyncio.create_task(self.app.approver.request(request))


def panel(chat: Chat) -> OptionList:
    return chat.app.query_one("#agents-panel", OptionList)


def rows(chat: Chat) -> list[str]:
    return [
        option.prompt.plain
        for option in (panel(chat).get_option_at_index(i) for i in range(panel(chat).option_count))
        if isinstance(option.prompt, Text)
    ]


def dot_colours(chat: Chat) -> list[str]:
    """The style of each row's first character, the dot."""
    colours: list[str] = []
    for index in range(panel(chat).option_count):
        prompt = panel(chat).get_option_at_index(index).prompt
        assert isinstance(prompt, Text)
        colours.append(str(prompt.get_style_at_offset(chat.app.console, 0)))
    return colours


def viewed(chat: Chat) -> list[str]:
    """What the transcript on show says, as plain text, one entry per block."""
    for widget in chat.app.query("#transcript, #agent-transcript"):
        if widget.display:
            return [plain(child) for child in widget.children]
    return []


def hint(chat: Chat) -> str:
    return plain(chat.app.query_one("#hint-left", Static))


# CHAT 26: the panel and its rows


def test_chat_26_the_panel_is_hidden_until_ctrl_a_or_agents_shows_it_and_the_same_hides_it(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        assert not panel(chat).display
        await chat.press("ctrl+a")
        assert panel(chat).display
        await chat.press("ctrl+a")
        assert not panel(chat).display
        assert chat.app.focused is chat.prompt
        await chat.send("/agents")
        assert panel(chat).display
        await chat.press("ctrl+a")
        assert not panel(chat).display
        assert chat.prompt.text == ""

    drive(tmp_path, scenario)


def test_chat_26_main_is_the_first_row_and_idle_before_anything_happens(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        assert [row.split() for row in rows(chat)] == [["●", "main", "idle"]]

    drive(tmp_path, scenario)


def test_chat_26_each_agent_has_a_row_with_a_coloured_dot_and_its_state_from_its_events(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        mail, web, files = (Other(chat.app, name) for name in ("mail", "web", "files"))
        mail.start()
        web.start()
        web.finish()
        files.start()
        files.finish(succeeded=False)
        mail.ask("send it")
        await chat.pilot.pause()
        assert [row.split()[1:] for row in rows(chat)] == [
            ["main", "idle"],
            ["mail", "waiting", "for", "you"],
            ["web", "done"],
            ["files", "failed"],
        ]
        colours = dot_colours(chat)
        assert len(set(colours)) == 4
        assert "#d97757" not in colours[0]  # idle is dim, not the running orange
        assert "yellow" in colours[1]
        assert "green" in colours[2]
        assert "red" in colours[3]
        mail.finish()
        files.start()
        await chat.pilot.pause()
        assert "#d97757" in dot_colours(chat)[3]  # running is orange

    drive(tmp_path, scenario)


def test_chat_26_an_agent_name_is_escaped_in_its_row(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        Other(chat.app, f"[bold]x{RLO}\nnext").start()
        await chat.pilot.pause()
        shown = rows(chat)[1]
        assert RLO not in shown
        assert "\n" not in shown
        assert "[bold]x" in shown

    drive(tmp_path, scenario)


def test_chat_26_the_row_of_the_main_agent_follows_the_main_task(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("hi")
        assert rows(chat)[0].split()[1:] == ["main", "done"]

    drive(tmp_path, scenario)


# CHAT 27: switching the transcript


def test_chat_27_up_down_and_enter_in_the_panel_show_that_agents_transcript(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("hi")
        mail, web = Other(chat.app, "mail"), Other(chat.app, "web")
        mail.start()
        mail.say("mail report")
        mail.use_tool("read_file")
        web.start()
        web.say("web report")
        await chat.press("ctrl+a")
        assert chat.app.focused is panel(chat)
        await chat.press("down", "enter")
        shown = viewed(chat)
        assert any("mail report" in block for block in shown)
        assert not any("web report" in block or block == "> hi" for block in shown)
        assert any("read_file" in block for block in shown)
        await chat.press("down", "enter")
        assert any("web report" in block for block in viewed(chat))
        assert not any("mail report" in block for block in viewed(chat))
        await chat.press("up", "up", "enter")
        assert any("Hello!" in block for block in viewed(chat))
        assert not any("report" in block for block in viewed(chat))

    drive(tmp_path, scenario)


def test_chat_27_what_an_agent_reports_while_you_look_at_it_appears_and_others_stay_out(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        mail, web = Other(chat.app, "mail"), Other(chat.app, "web")
        mail.start()
        web.start()
        await chat.press("ctrl+a", "down", "enter")
        mail.say("first")
        web.say("elsewhere")
        mail.say("second")
        await chat.pilot.pause(0.1)
        texts = viewed(chat)
        assert [t for t in texts if t in ("first", "second", "elsewhere")] == ["first", "second"]
        main_texts = [plain(child) for child in chat.app.query("#transcript > *")]
        assert not any(t in ("first", "second", "elsewhere") for t in main_texts)

    drive(tmp_path, scenario)


def test_chat_27_sending_goes_to_main_and_brings_its_view_back(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        mail = Other(chat.app, "mail")
        mail.start()
        mail.say("mail report")
        await chat.press("ctrl+a", "down", "enter")
        assert any("mail report" in block for block in viewed(chat))
        await chat.press("ctrl+a")  # back to the box, still looking at mail
        await chat.send("question for main")
        assert any("question for main" in block for block in viewed(chat))
        assert any("Hello!" in block for block in viewed(chat))
        assert not any("mail report" in block for block in viewed(chat))

    transport = drive(tmp_path, scenario)
    assert "question for main" in str(transport.sent[0].body)
    assert len(transport.sent) == 1


# CHAT 28: one approval queue


def test_chat_28_requests_from_several_agents_open_one_at_a_time_in_order_naming_the_agent(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        mail, web = Other(chat.app, "mail"), Other(chat.app, "web")
        first = mail.ask("send the letter")
        await until(lambda: isinstance(chat.app.screen, ApprovalScreen), chat)
        second = web.ask("post it publicly")
        await chat.pilot.pause(0.1)
        words = " ".join(str(w.render()) for w in chat.app.screen.query(Static))
        assert "mail wants to:" in words
        assert "send the letter" in words
        assert "post it publicly" not in words
        assert "1 more waiting" in words
        assert not first.done()
        assert not second.done()
        await chat.press("1")
        assert (await asyncio.wait_for(first, 5)).answer is ApprovalAnswer.APPROVED
        await chat.pilot.pause(0.2)
        words = " ".join(str(w.render()) for w in chat.app.screen.query(Static))
        assert "web wants to:" in words
        assert "post it publicly" in words
        assert not second.done()
        await chat.press("escape")
        assert (await asyncio.wait_for(second, 5)).answer is ApprovalAnswer.DENIED

    drive(tmp_path, scenario)


def test_chat_28_an_agent_cannot_answer_for_a_request_by_sending_events(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        mail, web = Other(chat.app, "mail"), Other(chat.app, "web")
        first = mail.ask("send the letter")
        await until(lambda: isinstance(chat.app.screen, ApprovalScreen), chat)
        second = web.ask("post it publicly")
        web.finish()
        mail.start()
        await chat.pilot.pause(0.2)
        assert isinstance(chat.app.screen, ApprovalScreen)
        assert not first.done()
        assert not second.done()
        await chat.press("ctrl+c")
        await chat.press("ctrl+c")
        assert (await asyncio.wait_for(first, 5)).answer is ApprovalAnswer.CANCELLED
        assert (await asyncio.wait_for(second, 5)).answer is ApprovalAnswer.CANCELLED

    drive(tmp_path, scenario)


def test_chat_28_the_hint_line_counts_the_agents_running_and_those_needing_you(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        assert hint(chat) == "? for shortcuts"
        mail, web = Other(chat.app, "mail"), Other(chat.app, "web")
        mail.start()
        await chat.pilot.pause()
        assert hint(chat).endswith("1 agent running · 0 need you")
        web.start()
        pending = mail.ask("send it")
        await chat.pilot.pause()
        assert hint(chat).endswith("2 agents running · 1 need you")
        await until(lambda: isinstance(chat.app.screen, ApprovalScreen), chat)
        await chat.press("1")
        await asyncio.wait_for(pending, 5)
        mail.report(ApprovalAnswered(mail.task, "mail", 1, "c2", ApprovalAnswer.APPROVED, ""))
        mail.finish()
        web.finish()
        await chat.pilot.pause()
        assert hint(chat) == "? for shortcuts"

    drive(tmp_path, scenario, FixtureTransport(reply=text_reply("Hello!")))

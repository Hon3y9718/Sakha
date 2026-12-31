"""The chat screen."""

from __future__ import annotations

import asyncio
import contextlib
import importlib.metadata
import os
import shlex
import time
import uuid
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, VerticalScroll
from textual.widget import Widget
from textual.widgets import Collapsible, Markdown, OptionList, Static, TextArea
from textual.widgets.markdown import MarkdownStream
from textual.widgets.option_list import Option

from agentos.cli import slash
from agentos.cli.agents import MAIN, Agents
from agentos.cli.agentspanel import AgentsPanel
from agentos.cli.approval import TerminalApprover
from agentos.cli.catalogue import about_text
from agentos.cli.confirm import ConfirmScreen
from agentos.cli.connectorscreen import chat_connectors
from agentos.cli.connectorscreen import status_line as connectors_status_line
from agentos.cli.conversation import remember
from agentos.cli.domains import approved_connector_hosts, approved_domains, offer_pattern
from agentos.cli.drafted import drafted_names
from agentos.cli.foldergrants import (
    FOLDERS_USAGE,
    START_CHOICES,
    TRUST_QUESTION,
    FolderAccess,
    FolderCommand,
    TerminalGrantAsker,
    never_trusted,
    suggested_places,
)
from agentos.cli.format import audit_lines, log_lines, task_lines
from agentos.cli.grantscreen import CANCEL, NO, GrantScreen
from agentos.cli.history import History
from agentos.cli.home import (
    CONFIG_NAME,
    DATABASE_NAME,
    HomeError,
    add_allowed_domain,
    add_connector_host,
    add_trusted_command,
    set_default_model,
)
from agentos.cli.keyscreen import KeyScreen
from agentos.cli.mentions import Mention, completions, mention_at
from agentos.cli.modelscreen import ModelScreen
from agentos.cli.orders import chat_orders
from agentos.cli.questionscreen import TerminalQuestionAsker
from agentos.cli.render import (
    Block,
    Failure,
    Interrupted,
    Say,
    ToolLine,
    ToolResult,
    block_for,
    transcript_lines,
)
from agentos.cli.runtime import Runtime, share_output, switch_model, typed_shell_result
from agentos.cli.scheduler import OrderScheduler, Sleep
from agentos.cli.secrets import LayeredSecretStore
from agentos.cli.skillscreen import SkillReviewScreen, run_cancellable
from agentos.cli.status import shown_notes, skills_hint, status_lines
from agentos.cli.theme import ACCENT
from agentos.cli.transcriptscreen import TranscriptScreen
from agentos.cli.trust import approved_shell_lines
from agentos.core.audit import Actor, AuditError, AuditEvent, Outcome
from agentos.core.config import Config, default_secret_name
from agentos.core.escape import escape_for_display, strip_hiding
from agentos.core.ids import TaskId, TaskIdError
from agentos.core.jsonvalue import JsonObject
from agentos.core.models import Message, ModelSpec, ModelSpecError, Provider
from agentos.core.orders import OrderStoreError
from agentos.core.reporter import AgentEvent, ModelSaid, ModelSaying
from agentos.core.secrets import Secret, SecretError
from agentos.core.shellrisk import rules_to_offer
from agentos.core.task import Cancelled, Failed, Succeeded, TaskError, TaskStatus, TaskStoreError
from agentos.models.hosts import provider_host
from agentos.skills.checks import CheckedSkill, CheckError, check
from agentos.skills.drafts import DraftError, list_drafts, read_draft, remove_draft
from agentos.skills.fetch import FetchedSkill, FetchError, fetch_skill
from agentos.skills.gitclone import clone_skill
from agentos.skills.hostask import fetch_approved, hosts_question, update_header
from agentos.skills.library import (
    FoundSkill,
    LibraryError,
    State,
    approve,
    find,
    install,
    offered,
    remove,
    require_name,
    set_enabled,
    skill_message,
    skills_dir,
    update,
)
from agentos.skills.lock import LockEntry, LockError, read_lock
from agentos.skills.review import list_lines, review_text
from agentos.skills.skill import is_plain
from agentos.skills.sources import (
    CloneSource,
    Source,
    SourceError,
    parse_clone_source,
    parse_source,
)
from agentos.store.logs import LogStoreError
from agentos.store.orders import SqliteOrderStore

LIST_TASKS = 20
MAX_QUEUED = 5
LIST_LOGS = 50
MENU_DESCRIPTION = 80
SKILLS_USAGE = (
    "/skills install <folder, .zip or https address> to add one.\n"
    "/skills [enable|disable|update|review|remove] <name>; /skills alone lists them.\n"
    "/skills drafts lists what the agent proposed; /skills drafts <name> reviews one, "
    "/skills drafts remove <name> discards it.\n"
    "/skills use <names> limits the agent to those skills for this session; /skills reset ends it."
)
CTRL_C_WINDOW_SECS = 2.0
CTRL_D_WINDOW_SECS = 0.8
SHUTDOWN_WAIT_SECS = 5.0
_GLYPHS = "✻✽✶✳✢✳✶✽"
BULLET = "●"
RESULT_MARK = "⎿"


@dataclass(frozen=True, slots=True)
class _Show:
    """Something to draw that did not come from the agent."""

    block: Block


@dataclass(frozen=True, slots=True)
class _Done:
    """The task is over: what was asked and how it ended."""

    text: str
    status: TaskStatus
    task: TaskId | None
    shell: bool = False  # a `!` line, not a message for the agent


@dataclass(frozen=True, slots=True)
class _Waiting:
    """A message typed while a task ran, and the dim line that shows it."""

    text: str
    line: Widget


@dataclass(slots=True)
class _Search:
    """Ctrl+R: what is being looked for, where the match is, and the draft to give back."""

    draft: str
    query: str = ""
    found: int | None = None


class _Queued:
    """A `Reporter` that only queues what it hears, so drawing can never touch the agent."""

    def __init__(self, queue: asyncio.Queue[AgentEvent | _Show | _Done]) -> None:
        self._queue = queue

    def report(self, event: AgentEvent) -> None:
        self._queue.put_nowait(event)


class PromptBox(TextArea):
    """The multi-line input box."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("ctrl+c", "interrupt", priority=True),
        Binding("ctrl+d", "eof", priority=True),
        Binding("escape", "stop_task"),
        Binding("up", "history(-1)", priority=True),
        Binding("down", "history(1)", priority=True),
        Binding("tab", "complete", priority=True),
        Binding("ctrl+r", "search", priority=True),
    ]

    chat: ChatApp  # set by the app that owns the box

    def before_cursor(self) -> str:
        row, column = self.cursor_location
        lines = self.text.split("\n")
        return "\n".join([*lines[:row], lines[row][:column]])

    async def action_interrupt(self) -> None:
        await self.chat.control_c()

    async def action_eof(self) -> None:
        if self.text:
            self.action_delete_right()
        else:
            await self.chat.control_d()

    async def action_stop_task(self) -> None:
        await self.chat.stop_task()

    def action_search(self) -> None:
        self.chat.search_history()

    def action_history(self, step: int) -> None:
        if self.chat.searching:
            return
        if self.chat.menu_is_open:
            self.chat.move_in_menu(step)
            return
        row, last = self.cursor_location[0], self.text.count("\n")
        if (step < 0 and row == 0) or (step > 0 and row == last):
            self.chat.recall(step)
        elif step < 0:
            self.action_cursor_up()
        else:
            self.action_cursor_down()

    def action_complete(self) -> None:
        self.chat.complete_command()

    async def _on_key(self, event: events.Key) -> None:
        # These are handled here, in order with every other key, not as delayed actions: in a
        # fast burst of typing (a script, a paste without brackets) a delayed Enter or `?` would
        # act before the letters typed ahead of it had been put in.
        if self.chat.searching:
            event.stop()
            event.prevent_default()
            self.chat.search_key(event)
        elif event.character == "?" and not self.text:
            event.stop()
            event.prevent_default()
            await self.chat.notice("\n".join(slash.help_text()))
        elif event.key == "enter":
            event.stop()
            event.prevent_default()
            if self.before_cursor().endswith("\\"):
                self.action_delete_left()
                self.insert("\n")
            else:
                await self.chat.send_from_box()
        elif event.key in ("ctrl+j", "alt+enter", "shift+enter"):
            event.stop()
            event.prevent_default()
            self.insert("\n")
        else:
            await super()._on_key(event)


class ChatApp(App[None]):
    """The interactive chat on a started runtime."""

    TITLE = "AgentOS"
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("ctrl+a", "toggle_agents", priority=True, show=False),
        Binding("ctrl+o", "show_transcript", priority=True, show=False),
    ]
    CSS = f"""
    #_default {{ background: ansi_default; color: ansi_default; }}
    #agents-panel {{ height: auto; max-height: 8; background: ansi_default; border: none;
                     padding: 0 3; display: none; }}
    #agents-panel > .option-list--option-highlighted {{ background: ansi_default;
        text-style: bold; }}
    #transcript, #agent-transcript {{ height: 1fr; background: ansi_default;
                   scrollbar-size-vertical: 0;
                   scrollbar-background: ansi_default; scrollbar-color: ansi_bright_black;
                   padding: 0 1; }}
    #welcome {{ border: round {ACCENT}; padding: 0 2; margin: 1 0 0 0; height: auto;
                width: 1fr; max-width: 62; }}
    .user {{ margin: 1 0 0 0; height: auto; color: ansi_bright_black; }}
    .reply {{ height: auto; margin: 1 0 0 0; }}
    .bullet {{ width: 2; color: {ACCENT}; }}
    .tool {{ height: auto; margin: 1 0 0 0; }}
    .result {{ height: auto; color: ansi_bright_black; }}
    .result.bad {{ color: ansi_red; }}
    .error {{ height: auto; margin: 1 0 0 0; color: ansi_red; }}
    .interrupted {{ height: auto; margin: 1 0 0 0; color: ansi_bright_black; }}
    .notice {{ height: auto; margin: 1 0 0 0; color: ansi_bright_black; }}
    .queued {{ height: auto; margin: 1 0 0 0; color: ansi_bright_black; text-style: dim; }}
    .skill {{ height: auto; margin: 1 0 0 0; background: ansi_default; border-top: none;
              padding: 0; color: ansi_bright_black; }}
    .skill > Contents {{ padding: 0 0 0 2; }}
    Markdown {{ background: ansi_default; margin: 0; padding: 0; width: 1fr; height: auto; }}
    MarkdownH1, MarkdownH2, MarkdownH3 {{ background: ansi_default; color: ansi_default;
        text-style: bold; text-align: left; content-align: left top; margin: 0; padding: 0;
        border: none; }}
    MarkdownBullet {{ color: ansi_default; }}
    MarkdownFence {{ background: ansi_default; margin: 0; border-left: tall ansi_bright_black; }}
    MarkdownBulletList, MarkdownOrderedList {{ margin: 0 0 1 0; }}
    #activity {{ height: 1; padding: 0 1; color: {ACCENT}; }}
    #inputbox {{ height: auto; min-height: 3; border: round ansi_bright_black; padding: 0 1; }}
    #inputbox:focus-within {{ border: round ansi_default; }}
    #chevron {{ width: 2; color: ansi_default; }}
    PromptBox {{ height: auto; max-height: 8; background: ansi_default; border: none;
                 padding: 0; width: 1fr; color: ansi_default; }}
    PromptBox:focus {{ border: none; background: ansi_default; }}
    PromptBox > .text-area--cursor-line {{ background: ansi_default; }}
    PromptBox > .text-area--placeholder {{ color: ansi_bright_black; }}
    #menu {{ height: auto; max-height: 9; background: ansi_default; border: none;
             padding: 0 3; display: none; }}
    #menu > .option-list--option-highlighted {{ background: ansi_default; color: {ACCENT};
        text-style: bold; }}
    #hints {{ height: 1; padding: 0 2; color: ansi_bright_black; }}
    #hint-left {{ width: 1fr; }}
    #hint-right {{ width: auto; }}
    Toast {{ background: ansi_default; border: round ansi_bright_black; }}
    """

    def __init__(
        self,
        *,
        runtime: Runtime,
        config: Config,
        history: History,
        store: LayeredSecretStore,
        key_source: str | None,
        cwd: Path,
        clock: Callable[[], float] = time.monotonic,
        stream_text: bool = False,
        home: Path,
        order_sleep: Sleep = asyncio.sleep,
        trust_cwd: bool = False,
    ) -> None:
        super().__init__(ansi_color=True)
        self._runtime = runtime
        self._config = config
        self._history = history
        self._store = store
        self._key_source = key_source
        self._cwd = cwd
        self._clock = clock
        self._stream_text = stream_text
        self._home = home
        self._order_sleep = order_sleep
        self._order_store: SqliteOrderStore | None = None
        self._scheduler: OrderScheduler | None = None
        self._log_failure_said = False
        self._offered: set[str] = set()  # addresses already offered for keeping this session
        self._offered_hosts: set[tuple[str, str]] = set()  # likewise, per connector
        self._offered_rules: set[tuple[str, ...]] = set()  # commands already offered, likewise
        self._trusted = {tuple(rule.split()) for rule in config.shell.trusted}
        self._used = {config.model.provider}  # providers this session has already talked to
        self._approver = TerminalApprover(self)
        self._access = FolderAccess(runtime.grant_store, runtime.folders)
        self._grants = TerminalGrantAsker(self, self._access)
        self._questions = TerminalQuestionAsker(self)
        self._trust_cwd = trust_cwd  # ask about the current folder at start
        self._queue: asyncio.Queue[AgentEvent | _Show | _Done] = asyncio.Queue()
        self._reporter = _Queued(self._queue)
        self._memory: tuple[Message, ...] = ()
        self._work: asyncio.Task[None] | None = None
        self._tasks_run = 0
        self._working_since: float | None = None
        self._frame = 0
        self._last_ctrl_c: float | None = None
        self._last_ctrl_d: float | None = None
        self._menu_names: list[str] = []
        self._menu_skills: set[str] = set()  # the names in the menu that are skills
        self._mention: Mention | None = None  # the `@word` the menu lists paths for
        self._mention_paths: list[str] = []
        self._waiting: list[_Waiting] = []
        self._search: _Search | None = None
        self._streaming: tuple[Markdown, MarkdownStream] | None = None
        # Held directly: `query_one` looks at the screen on top, which may be a dialog.
        self._transcript = VerticalScroll(id="transcript")
        self._agents = Agents()
        self._agent_names = [MAIN]  # raw names, in the order of the panel's rows
        self._viewing = MAIN
        self._other = VerticalScroll(id="agent-transcript")  # shows any agent but main
        self._other.display = False
        self._panel = AgentsPanel(id="agents-panel")
        self._skills_hint = ""
        self._activity = Static("", id="activity")
        self._prompt = PromptBox(
            id="prompt",
            show_line_numbers=False,
            soft_wrap=True,
            tab_behavior="focus",
            placeholder='Try "summarise the files in ~/work"',
            theme="css",
        )
        self._menu = OptionList(id="menu")
        self._hint_left = Static("? for shortcuts", id="hint-left")
        self._hint_right = Static(f"{config.mode} · {config.model}", id="hint-right")
        self._prompt.chat = self

    @property
    def config(self) -> Config:
        """The settings in use; the model changes when the user switches it."""
        return self._config

    @property
    def reporter(self) -> _Queued:
        """Where any agent reports its events."""
        return self._reporter

    @property
    def approver(self) -> TerminalApprover:
        """Where any agent asks the user; the user's keyboard is the only answer."""
        return self._approver

    @property
    def busy(self) -> bool:
        """Whether a task is running or messages are waiting to be sent."""
        return self._work is not None or bool(self._waiting)

    @property
    def tasks_run(self) -> int:
        """How many tasks this session has started."""
        return self._tasks_run

    @property
    def menu_is_open(self) -> bool:
        """Whether the slash or path menu is showing."""
        return bool(self._menu_names or self._mention_paths)

    @property
    def searching(self) -> bool:
        """Whether Ctrl+R is looking through the history."""
        return self._search is not None

    # The screen

    def compose(self) -> ComposeResult:
        yield self._transcript
        yield self._other
        yield self._panel
        yield self._activity
        with Horizontal(id="inputbox"):
            yield Static(">", id="chevron")
            yield self._prompt
        yield self._menu
        with Horizontal(id="hints"):
            yield self._hint_left
            yield self._hint_right

    async def on_mount(self) -> None:
        await self._add(self._welcome())
        self._refresh_hint()
        self._panel.show_rows(self._agents.rows())
        self._prompt.focus()
        if self._trust_cwd:
            await self._ask_to_trust_cwd()
        self.set_interval(0.12, self._tick)
        self.run_worker(self._draw(), exit_on_error=False)
        await self._start_orders()

    async def _start_orders(self) -> None:
        """Starts running standing orders for as long as the chat is open."""
        if not self._runtime.orders.enabled:
            return
        try:
            self._order_store = SqliteOrderStore(self._home / DATABASE_NAME, self._runtime.redactor)
        except OrderStoreError as error:
            await self.notice(f"Standing orders are off: {escape_for_display(str(error))}")
            return
        self._scheduler = OrderScheduler(
            self._runtime, self._order_store, self._approver, self.notice, self._order_sleep
        )
        self._scheduler.start()

    async def _stop_orders(self) -> None:
        """Cancels the order runs in progress and closes what the scheduler used."""
        scheduler, store = self._scheduler, self._order_store
        self._scheduler = self._order_store = None
        if scheduler is not None:
            await scheduler.close()
        if store is not None:
            store.close()

    async def _ask_to_trust_cwd(self) -> None:
        """Asks once about the current folder, unless it is already allowed or may never be."""
        real = os.path.realpath(self._cwd)
        if self._access.covers(real):
            return
        shown = escape_for_display(real)
        why = never_trusted(real, user_home=self._runtime.user_home, agentos_home=self._home)
        if why is not None:
            await self.notice(
                f"{shown} is not trusted: {why}. Allow a folder inside it "
                "with /folders or `agentos folders add`."
            )
            return

        async def answered(choice: str | None) -> None:
            await self.notice(self._access.answer_start(real, choice or NO))

        question = f"{TRUST_QUESTION}\n{shown}"
        self.push_screen(GrantScreen("Folder trust", question, START_CHOICES), answered)

    def _welcome(self) -> Static:
        try:
            version = f" v{importlib.metadata.version('agentos')}"
        except importlib.metadata.PackageNotFoundError:
            version = ""
        lines = [
            Text.assemble(
                (f"{BULLET} "[:0] + "✻ ", ACCENT),
                ("Welcome to ", "bold"),
                ("AgentOS", f"bold {ACCENT}"),
                (f"!{version}", "bold"),
            ),
            Text(""),
            Text("  /help for help", style="dim"),
            Text(f"  model: {self._config.model} · mode: {self._config.mode}", style="dim"),
            Text(f"  folder: {_tail(escape_for_display(str(self._cwd)))}", style="dim"),
            Text(f"  notes: {shown_notes(self._note_paths())}", style="dim"),
        ]
        lines += [
            Text(f"  {escape_for_display(note)}", style="dim") for note in self._runtime.notices
        ]
        widget = Static(Text("\n").join(lines), id="welcome")
        widget.add_class("welcome")
        return widget

    async def _add(self, widget: Widget) -> None:
        await self._transcript.mount(widget)
        self._transcript.scroll_end(animate=False)

    async def notice(self, text: str) -> None:
        """Adds a dim line (or lines) of information to the transcript."""
        await self._add(_block(Static(Text(text)), "notice"))

    def _tick(self) -> None:
        if self._working_since is None:
            self._activity.update("")
            return
        self._frame += 1
        seconds = int(self._clock() - self._working_since)
        self._activity.update(
            Text(
                f"{_GLYPHS[self._frame % len(_GLYPHS)]} Working… ({seconds}s · esc to interrupt)",
                style=ACCENT,
            )
        )

    # Drawing what the agent reports

    async def _draw(self) -> None:
        while True:
            item = await self._queue.get()
            try:
                await self._handle(item)
            except Exception as error:  # noqa: BLE001 - drawing must never stop the screen
                with contextlib.suppress(Exception):
                    await self._add(_error_line(f"drawing failed ({type(error).__name__})"))

    async def _handle(self, item: AgentEvent | _Show | _Done) -> None:
        if not isinstance(item, _Show | _Done):
            self._track(item)
            if item.agent != MAIN:
                await self._draw_other(item)
                return
        if isinstance(item, ModelSaying):
            await self._piece(item.text)
            return
        if isinstance(item, ModelSaid) and self._streaming is not None:
            say = block_for(item)
            assert isinstance(say, Say)
            await self._finish_reply(say.text)
            return
        if isinstance(item, _Done):
            await self._finish_reply(None)  # a reply cut short keeps the text shown so far
            if not item.shell:
                self._memory = remember(self._memory, item.text, item.status)
            self._working_since = None
            self._work = None
            self._tick()
            await self._say_log_failed()
            if item.task is not None:
                if item.shell:
                    await self._share_typed_output(item.text, item.status, item.task)
                await self._offer_domains(item.task)
                await self._offer_connector_hosts(item.task)
                await self._announce_drafts(item.task)
                await self._offer_commands(item.task)
            await self._send_next()
            return
        block = item.block if isinstance(item, _Show) else block_for(item)
        if block is not None:
            await self._finish_reply(None)
            await self._add(_widget_for(block))

    async def _piece(self, text: str) -> None:
        """One more piece of the reply: the first opens the block, the rest are appended."""
        if self._streaming is None:
            markdown = Markdown("", open_links=False)
            row = _block(Horizontal(Static(BULLET, classes="bullet"), markdown), "reply")
            await self._add(row)
            self._streaming = (markdown, Markdown.get_stream(markdown))
        await self._streaming[1].write(escape_for_display(text, keep_layout=True))

    async def _finish_reply(self, final: str | None) -> None:
        """Ends the reply being streamed; with the final text, that replaces what was shown."""
        if self._streaming is None:
            return
        markdown, stream = self._streaming
        self._streaming = None
        await stream.stop()
        if final is not None:
            await markdown.update(final)

    # Sending

    async def send_from_box(self) -> None:
        """Enter: runs the highlighted command if the menu is open, else sends the text."""
        box = self._prompt
        text = box.text
        if self._menu_names:
            name = self._menu_names[self._menu.highlighted or 0]
            if name in self._menu_skills:  # a skill needs its prompt: fill the box, send nothing
                box.text = f"/{name} "
                box.move_cursor(box.document.end)
                return
            text = f"/{name}"
        clean, hidden = strip_hiding(text)
        if not clean.strip():
            return
        await self._view(MAIN)
        queue = self.busy
        if queue and clean.startswith(("/", "!")):
            await self.notice("A task is running. Press Esc to interrupt it, or wait for it.")
            return
        if queue and len(self._waiting) >= MAX_QUEUED:
            await self.notice(f"{MAX_QUEUED} messages are already waiting. Wait or press Esc.")
            return
        box.clear()
        warning = self._history.add(clean)
        if queue:
            line = _block(Static(Text(f"> {clean}  (queued)")), "queued")
            self._waiting.append(_Waiting(clean, line))
            await self._add(line)
        else:
            await self._add(_user_line(clean))
        if warning:
            await self.notice(escape_for_display(warning))
        if hidden:
            await self.notice(
                f"{hidden} hiding character(s) were removed or replaced in what you sent."
            )
        if queue:
            return
        if clean.startswith("!"):
            await self._start_shell(clean[1:].strip())
            return
        parsed = slash.parse(clean)
        called = slash.parse_skill_call(clean)
        skill = None
        if called is not None and not slash.is_known(called[0]):
            skill = await self._invocable(called[0])
        if skill is not None and called is not None:
            await self._use_skill(skill, called[1])
        elif parsed is None:
            await self._start(clean)
        elif not slash.is_known(parsed[0]):
            await self.notice(slash.unknown_notice(parsed[0]))
        else:
            await self._command(*parsed)

    async def _start(self, text: str, *, shell: bool = False) -> None:
        self._tasks_run += 1
        self._working_since = self._clock()
        self._tick()  # the working line shows at once, not at the next timer tick
        self._work = asyncio.create_task(self._run(text, shell))

    async def _send_next(self) -> None:
        """Sends the oldest waiting message, if any, now that the task is over."""
        if not self._waiting:
            return
        waiting = self._waiting.pop(0)
        await waiting.line.remove()
        await self._add(_user_line(waiting.text))
        await self._start(waiting.text)

    async def _unqueue(self) -> None:
        """Puts the waiting messages back in the box, unsent."""
        waiting, self._waiting = self._waiting, []
        if not waiting:
            return
        for item in waiting:
            await item.line.remove()
        box = self._prompt
        texts = [item.text for item in waiting]
        box.text = "\n".join([*texts, box.text] if box.text else texts)
        box.move_cursor(box.document.end)

    async def _start_shell(self, command: str) -> None:
        """A `!` line: runs it as a task of its own; the typed line is the user's approval."""
        if not command:
            await self.notice("Type a command after !, for example !ls.")
        elif self._runtime.shell is None:
            await self.notice("The shell tool is off, so ! cannot run anything.")
        else:
            await self._start(command, shell=True)

    async def _share_typed_output(self, command: str, status: TaskStatus, task: TaskId) -> None:
        """Shows what a `!` command printed, then asks whether the agent may see it."""
        try:
            ran, text = typed_shell_result(self._runtime.audit.for_task(task))
        except AuditError:
            await self._add(_error_line("the result could not be read from the audit log"))
            return
        if not ran or not isinstance(status, Succeeded):
            return  # a refusal or failure is already on screen
        await self.notice(escape_for_display(text, keep_layout=True) or "(no output)")
        question = "Let the agent see this? (y/N)"
        if await self.push_screen_wait(ConfirmScreen("Share the output?", question)):
            self._memory = share_output(self._memory, command, text)

    async def _run(self, text: str, shell: bool) -> None:
        status: TaskStatus = Cancelled()
        task_id: TaskId | None = None
        try:
            if shell:
                task, status = await self._runtime.run_typed_shell(
                    text, approver=self._approver, reporter=self._reporter
                )
            else:
                task, status = await self._runtime.run_task(
                    text,
                    approver=self._approver,
                    reporter=self._reporter,
                    history=self._memory,
                    stream_text=self._stream_text,
                    grants=self._grants,
                    questions=self._questions,
                )
            task_id = task.id
        except asyncio.CancelledError:
            self._queue.put_nowait(_Show(Interrupted()))
        except (TaskError, TaskStoreError) as error:
            status = Failed("records")
            self._queue.put_nowait(
                _Show(Failure(f"the records could not be used: {escape_for_display(str(error))}"))
            )
        except Exception as error:  # noqa: BLE001 - nothing a task does may stop the app
            status = Failed("unexpected")
            self._queue.put_nowait(
                _Show(Failure(f"the task stopped unexpectedly ({type(error).__name__})"))
            )
        finally:
            self._queue.put_nowait(_Done(text, status, task_id, shell))

    async def _say_log_failed(self) -> None:
        """Says, once, that the log stopped working; the chat itself carries on."""
        logs = self._runtime.logs
        if logs is not None and logs.handler.failure and not self._log_failure_said:
            self._log_failure_said = True
            await self.notice(f"{logs.handler.failure}; the rest of this session is not logged.")

    # Keeping an address the user allowed

    async def _offer_domains(self, task: TaskId) -> None:
        """Asks, for each address allowed during the task, whether to allow it for good."""
        try:
            events = self._runtime.audit.for_task(task)
        except AuditError:
            return
        path = self._home / CONFIG_NAME
        for host, port in approved_domains(events):
            pattern = offer_pattern(host, port)
            if (
                pattern is None
                or pattern in self._config.shell.allowed_domains
                or pattern in self._offered
            ):
                continue
            self._offered.add(pattern)
            question = (
                f"Always allow {pattern} for shell commands? "
                f"This adds it to allowed_domains in {path}."
            )
            if await self.push_screen_wait(ConfirmScreen("Keep this address allowed?", question)):
                await self._keep_domain(pattern, task)

    async def _offer_connector_hosts(self, task: TaskId) -> None:
        """Asks, for each host allowed for a connector during the task, whether to keep it."""
        try:
            began = self._runtime.audit.for_task(task)[0].at  # the connector's records have no task
            events = self._runtime.audit.without_task()
        except AuditError, IndexError:
            return
        path = self._home / CONFIG_NAME
        for name, host, port in approved_connector_hosts(events, began):
            pattern = offer_pattern(host, port)
            server = self._config.connectors.mcp.get(name)
            if (
                pattern is None
                or server is None
                or pattern in server.hosts
                or (name, pattern) in self._offered_hosts
            ):
                continue
            self._offered_hosts.add((name, pattern))
            question = (
                f"Always allow {pattern} for the connector {escape_for_display(name)}? "
                f"This adds it to its hosts in {path}."
            )
            if await self.push_screen_wait(
                ConfirmScreen("Keep this host for the connector?", question)
            ):
                await self._keep_connector_host(name, pattern, task)

    async def _offer_commands(self, task: TaskId) -> None:
        """Asks, for each tier 1 command the user approved in the task, whether to trust it."""
        try:
            events = self._runtime.audit.for_task(task)
        except AuditError:
            return
        path = self._home / CONFIG_NAME
        for line in approved_shell_lines(events):
            for rule in rules_to_offer(line, self._trusted):
                if rule in self._offered_rules:
                    continue
                self._offered_rules.add(rule)
                shown = escape_for_display(" ".join(rule))
                question = (
                    f"Always allow `{shown}` in shell commands without asking? "
                    f"This adds it to [shell] trusted in {path}."
                )
                if await self.push_screen_wait(ConfirmScreen("Trust this command?", question)):
                    await self._trust_command(rule, task)

    def _record(
        self, kind: str, outcome: Outcome, detail: JsonObject, task: TaskId | None = None
    ) -> None:
        """Appends what the user asked for to the audit log; raises `AuditError` if it cannot."""
        runtime = self._runtime
        runtime.audit.append(
            AuditEvent(
                id=uuid.uuid7(),
                at=runtime.clock.now(),
                user=runtime.user,
                task=task,
                actor=Actor("user", "cli"),
                kind=kind,
                outcome=outcome,
                detail=detail,
            )
        )

    async def _change_config(
        self,
        detail: JsonObject,
        write: Callable[[], None],
        task: TaskId | None = None,
    ) -> bool:
        """Records the request, makes the change, records the result; says so if either fails."""
        try:
            self._record("config_change_requested", "ok", detail, task)
        except AuditError:
            await self._add(_error_line("the change could not be recorded, so it was not made"))
            return False
        try:
            write()
        except HomeError as error:
            with contextlib.suppress(AuditError):
                self._record(
                    "config_changed",
                    "error",
                    {**detail, "reason": "the file was left as it was"},
                    task,
                )
            await self._add(_error_line(escape_for_display(str(error))))
            return False
        try:
            self._record("config_changed", "ok", detail, task)
        except AuditError:
            await self._add(_error_line("the change was made but could not be recorded"))
        return True

    async def _keep_domain(self, pattern: str, task: TaskId) -> None:
        """Writes the address into the config, after recording that the user asked for it."""
        detail: JsonObject = {"setting": "shell.allowed_domains", "added": pattern}
        shell = self._runtime.shell

        def write() -> None:
            add_allowed_domain(self._home, pattern)
            if shell is not None:
                shell.allow_domain(pattern)

        if await self._change_config(detail, write, task):
            await self.notice(f"Added {pattern} to allowed_domains in {self._home / CONFIG_NAME}.")

    async def _keep_connector_host(self, name: str, pattern: str, task: TaskId) -> None:
        """Writes the host into the connector's hosts, after recording that the user asked."""
        detail: JsonObject = {
            "setting": f"connectors.mcp.{name}.hosts",
            "added": pattern,
        }

        def write() -> None:
            add_connector_host(self._home, name, pattern)

        if await self._change_config(detail, write, task):
            await self.notice(
                f"Added {pattern} to the hosts of {name} in {self._home / CONFIG_NAME}."
            )

    async def _trust_command(self, rule: tuple[str, ...], task: TaskId) -> None:
        """Writes the rule into the config, after recording that the user asked for it."""
        text = " ".join(rule)
        detail: JsonObject = {"setting": "shell.trusted", "added": text}
        shell = self._runtime.shell

        def write() -> None:
            add_trusted_command(self._home, text)
            self._trusted.add(rule)
            if shell is not None:
                shell.trust(rule)

        if await self._change_config(detail, write, task):
            await self.notice(f"Added {text} to trusted in {self._home / CONFIG_NAME}.")

    # Choosing the model

    def _find_key(self, provider: Provider) -> tuple[Secret, str] | None:
        name = self._config.secrets.get(provider) or default_secret_name(provider)
        try:
            return self._store.lookup(name)
        except SecretError:
            return None

    def _has_key(self, provider: Provider) -> bool:
        return self._find_key(provider) is not None

    def _folder_command(self) -> FolderCommand:
        return FolderCommand(
            self._runtime.grant_store,
            user_home=self._runtime.user_home,
            cwd=self._cwd,
            configured=self._config.files.allowed,
            live=self._runtime.folders,
        )

    async def _folders_command(self, arguments: str) -> None:
        try:
            words = shlex.split(arguments)
        except ValueError:
            await self.notice(FOLDERS_USAGE)
            return
        command = self._folder_command()
        _, lines = command.run(words)
        await self.notice("\n".join(lines))
        if words:
            return
        places = suggested_places(
            self._access,
            cwd=Path(os.path.realpath(self._cwd)),
            user_home=self._runtime.user_home,
            agentos_home=self._home,
        )
        if not places:
            return

        async def picked(choice: str | None) -> None:
            if choice is None or choice in (NO, CANCEL):
                return
            place = places[int(choice)][1]
            modes = [("read", "Read only"), ("write", "Read and write"), (NO, "No (esc)")]
            question = f"Allow {escape_for_display(place)}?"

            async def moded(mode: str | None) -> None:
                match mode:
                    case "read" | "write":
                        _, done = command.add(Path(place), mode)
                        await self.notice("\n".join(done))
                    case _:
                        pass

            self.push_screen(GrantScreen("Folder access", question, modes), moded)

        choices = [
            (str(number), f"{label}: {place}") for number, (label, place) in enumerate(places)
        ]
        choices.append((NO, "No (esc)"))
        question = "Allow one of these places?"
        self.push_screen(GrantScreen("Suggested places", question, choices), picked)

    async def _model_command(self, arguments: str) -> None:
        if not arguments:
            self.push_screen(ModelScreen(self._config.model, self._has_key), self._switch_to)
            return
        try:
            spec = ModelSpec.parse(arguments)
        except ModelSpecError:
            await self.notice(
                "That is not a model. Write it as provider:model, for example openai:gpt-4.1."
            )
            return
        await self._switch_to(spec)

    async def _kept(self, why: str) -> None:
        await self.notice(f"Kept {self._config.model}: {why}.")

    async def _switch_to(self, spec: ModelSpec | None) -> None:
        if spec is None:
            return
        if spec == self._config.model:
            await self.notice(f"Already using {spec}.")
            return
        found = self._find_key(spec.provider)
        if found is None and spec.provider is not Provider.OLLAMA:
            self.push_screen(
                KeyScreen(self._store, self._config.secrets, spec.provider),
                lambda line: self._key_added(spec, line),
            )
            return
        await self._confirm_host(spec, found)

    async def _key_added(self, spec: ModelSpec, line: str | None) -> None:
        if line:
            await self.notice(line)
        found = self._find_key(spec.provider)
        if found is None:
            await self._kept(f"no key for {spec.provider.value} was added")
            return
        await self._confirm_host(spec, found)

    async def _confirm_host(self, spec: ModelSpec, found: tuple[Secret, str] | None) -> None:
        if spec.provider in self._used:
            await self._apply(spec, found)
            return
        host = provider_host(spec.provider)
        question = (
            f"This session has not used {spec.provider.value} yet. Your messages and this "
            f"conversation would be sent to {host}. Switch to {spec}?"
        )

        async def answered(yes: bool | None) -> None:
            if yes:
                await self._apply(spec, found)
            else:
                await self._kept("you chose not to send it to a new provider")

        self.push_screen(ConfirmScreen("Switch provider?", question), answered)

    async def _apply(self, spec: ModelSpec, found: tuple[Secret, str] | None) -> None:
        try:
            self._record(
                "model_changed", "ok", {"from": str(self._config.model), "to": str(spec)}
            )  # nothing is changed that cannot be recorded
        except AuditError:
            await self._add(_error_line("the change could not be recorded, so it was not made"))
            return
        switch_model(self._runtime, spec, found[0] if found else None)
        self._config = self._config.model_copy(update={"model": spec})
        self._used.add(spec.provider)
        if found:
            self._key_source = found[1]
        self._hint_right.update(f"{self._config.mode} · {spec}")
        await self.notice(f"Now using {spec}. The conversation so far goes with it.")
        path = self._home / CONFIG_NAME

        async def answered(yes: bool | None) -> None:
            if yes:
                detail: JsonObject = {"setting": "model", "to": str(spec)}
                if await self._change_config(detail, lambda: set_default_model(self._home, spec)):
                    await self.notice(f"Saved {spec} as the default in {path}.")

        question = f'Use it as the default from now on? This writes model = "{spec}" to {path}.'
        self.push_screen(ConfirmScreen("Make this the default?", question), answered)

    # Skills

    def _found_skills(self) -> tuple[FoundSkill, ...]:
        """Every skill, checked now; raises `LockError` if the lock file is damaged."""
        return find(self._home, [Path(folder) for folder in self._config.skills.folders])

    def _usable_skills(self) -> list[FoundSkill]:
        """The enabled, reviewed skills the user may run by name (none if the lock is damaged)."""
        try:
            found = offered(self._found_skills(), self._config.skills.only)
        except LockError:
            return []
        return [skill for skill in found if skill.checked and skill.checked.skill.user_invocable]

    def _menu_entries(self) -> list[tuple[str, str, str]]:
        entries: list[tuple[str, str, str]] = []
        for found in self._usable_skills():
            assert found.checked is not None  # only checked skills are offered
            skill = found.checked.skill
            description = skill.description
            if len(description) > MENU_DESCRIPTION:
                description = description[: MENU_DESCRIPTION - 1] + "\u2026"
            entries.append((skill.name, description, skill.argument_hint or ""))
        return entries

    def _refresh_hint(self) -> None:
        """Puts the skills warning, if there is one, after "? for shortcuts"."""
        config = self._config.skills
        hint = skills_hint(
            self._usable_skills(),
            config.description_chars,
            config.warn_above,
            self._runtime.catalogue().left_out,
        )
        self._skills_hint = hint or ""
        self._paint_hint()

    def _paint_hint(self) -> None:
        if self._search is not None:
            shown = escape_for_display(self._search.query)
            failed = "" if self._search.found is not None or not shown else "  (no match)"
            self._hint_left.update(f"reverse search: {shown}{failed}")
            return
        notes = [note for note in (self._skills_hint, self._agents.hint()) if note]
        self._hint_left.update("? for shortcuts" + "".join(f" \u00b7 {note}" for note in notes))

    # The agents panel

    def _track(self, event: AgentEvent) -> None:
        """Counts an event in its agent's state, then redraws the rows and the hint."""
        self._agents.report(event)
        if event.agent not in self._agent_names:
            self._agent_names.append(event.agent)
        self._panel.show_rows(self._agents.rows())
        self._paint_hint()

    async def _draw_other(self, event: AgentEvent) -> None:
        """An event of another agent: drawn only if that agent's transcript is on show."""
        block = block_for(event)
        if block is not None and self._viewing == event.agent:
            await self._other.mount(_widget_for(block))
            self._other.scroll_end(animate=False)

    async def _view(self, agent: str) -> None:
        """Shows the transcript of `agent`: main's own, or the others rebuilt from their events."""
        self._viewing = agent
        self._transcript.display = agent == MAIN
        self._other.display = agent != MAIN
        if agent == MAIN:
            return
        await self._other.remove_children()
        blocks = (block_for(event) for event in self._agents.events(agent))
        await self._other.mount_all([_widget_for(block) for block in blocks if block is not None])
        self._other.scroll_end(animate=False)

    async def action_toggle_agents(self) -> None:
        """Ctrl+A or /agents: shows or hides the panel (not while a dialog has the keys)."""
        if len(self.screen_stack) > 1:
            return
        self._panel.display = not self._panel.display
        (self._panel if self._panel.display else self._prompt).focus()

    async def action_show_transcript(self) -> None:
        """Ctrl+O: the full transcript of the agent on show, from the audit log."""
        if len(self.screen_stack) > 1:
            return
        tasks = dict.fromkeys(event.task for event in self._agents.events(self._viewing))
        try:
            events = [event for task in tasks for event in self._runtime.audit.for_task(task)]
        except AuditError as error:
            await self.notice(f"the records could not be read: {escape_for_display(str(error))}")
            return
        await self.push_screen(TranscriptScreen(transcript_lines(events)))

    async def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list is self._panel:
            await self._view(self._agent_names[event.option_index])

    async def _invocable(self, name: str) -> FoundSkill | None:
        """The enabled skill the user may run by this name, if there is one."""
        return next(
            (skill for skill in self._usable_skills() if skill.name == name),
            None,
        )

    async def _use_skill(self, found: FoundSkill, prompt: str) -> None:
        """Sends the skill's text as one message; the transcript folds it under one line."""
        assert found.checked is not None  # only checked skills are offered
        skill = found.checked.skill
        message = skill_message(skill.name, found.checked.hash, skill.body, prompt)
        shown = Static(Text(escape_for_display(message, keep_layout=True)), classes="skill-text")
        opener = Collapsible(shown, title=f"skill: {skill.name}", collapsed=True)
        await self._add(_block(opener, "skill"))
        await self._start(message)

    async def _skills_command(self, arguments: str) -> None:
        words = arguments.split(None, 1)
        action = words[0].lower() if words else ""
        rest = words[1].strip() if len(words) > 1 else ""
        try:
            if action in ("enable", "disable", "update", "review", "remove") and rest:
                require_name(rest)
            match action:
                case "":
                    await self._list_skills()
                case "install" if rest:
                    await self._install_skill(rest)
                case "enable" | "disable" if rest:
                    await self._switch_skill(rest, action == "enable")
                case "update" if rest:
                    await self._update_skill(rest)
                case "review" if rest:
                    await self._review_skill(rest)
                case "remove" if rest:
                    await self._remove_skill(rest)
                case "drafts":
                    await self._drafts_command(rest)
                case "use" if rest:
                    await self._limit_skills(rest.split())
                case "reset" if not rest:
                    await self._limit_skills(None)
                case _:
                    await self.notice(SKILLS_USAGE)
        except (LockError, LibraryError, CheckError, DraftError) as error:
            await self.notice(escape_for_display(str(error)))

    async def _list_skills(self) -> None:
        found = self._found_skills()
        if not found:
            await self.notice("No skills yet. " + SKILLS_USAGE.splitlines()[0])
            return
        lines = list_lines(
            found,
            self._config.skills.description_chars,
            slash.builtin_names(),
            self._runtime.skill_loads(),
        )
        if (session := self._runtime.skills_session) is not None:
            lines.append(f"This session uses only: {escape_for_display(', '.join(session))}")
        if left_out := self._runtime.catalogue().left_out:
            lines.append(f"{left_out} skills left out of the agent's catalogue (it is full).")
        self._refresh_hint()
        await self.notice("\n".join(lines))

    async def _limit_skills(self, names: list[str] | None) -> None:
        """Limits what the agent is offered this session to `names`, or lifts the limit."""
        if names is not None:
            usable = {skill.name for skill in self._usable_skills()}
            if unknown := [name for name in names if name not in usable]:
                await self.notice(f"Not an enabled skill: {escape_for_display(', '.join(unknown))}")
                return
        self._runtime.skills_session = None if names is None else tuple(names)
        self._refresh_hint()
        await self.notice(
            "The agent is offered every enabled skill again."
            if names is None
            else f"The agent is offered only {escape_for_display(', '.join(names))} this session."
        )

    def _lock_entry(self, name: str) -> LockEntry | None:
        return next((entry for entry in read_lock(self._home) if entry.name == name), None)

    def _skill_detail(self, name: str, entry: LockEntry | None) -> JsonObject:
        """What is recorded about a change: the skill's name, source, commit and hash."""
        if entry is None:
            return {"name": name}
        return {"name": name, "source": entry.source, "commit": entry.commit, "hash": entry.hash}

    async def _keep_skill_change(
        self, kind: str, detail: JsonObject, change: Callable[[], object], done: str
    ) -> None:
        """Records the change, then makes it; if it cannot be recorded nothing is changed."""
        try:
            self._record(kind, "ok", detail)
        except AuditError:
            await self._add(_error_line("the change could not be recorded, so it was not made"))
            return
        try:
            change()
        except (LockError, LibraryError, DraftError) as error:
            with contextlib.suppress(AuditError):
                self._record("skill_change_failed", "error", {**detail, "attempted": kind})
            await self._add(_error_line(escape_for_display(str(error))))
            return
        self._refresh_hint()
        await self.notice(done)

    def _now(self) -> int:
        return self._runtime.clock.now().millis

    async def _install_skill(self, where: str) -> None:
        if "://" in where:
            await self._install_remote(where)
            return
        source = os.path.abspath(self._cwd / Path(where).expanduser())
        if not is_plain(source):
            await self.notice(
                "The path has control or hiding characters, so it cannot be a source."
            )
            return
        checked = check(Path(source))
        name = checked.skill.name
        if self._lock_entry(name) is not None or skills_dir(self._home).joinpath(name).exists():
            await self.notice(f"{name} is already installed: use /skills update {name}")
            return
        review = review_text(
            checked,
            source=source,
            commit=None,
            old=None,
            description_chars=self._config.skills.description_chars,
        )
        detail: JsonObject = {"name": name, "source": source, "commit": None, "hash": checked.hash}

        async def answered(yes: bool | None) -> None:
            if yes:
                await self._keep_skill_change(
                    "skill_installed",
                    detail,
                    lambda: install(self._home, checked, source, None, self._now()),
                    f"Installed {name}. Run it with /{name} and your prompt.",
                )

        self.push_screen(SkillReviewScreen(f"Install the skill {name}?", review), answered)

    async def _switch_skill(self, name: str, enable: bool) -> None:
        entry = self._lock_entry(name)
        if entry is None:
            await self.notice(f"{escape_for_display(name)} is not installed")
            return
        word = "enabled" if enable else "disabled"
        await self._keep_skill_change(
            f"skill_{word}",
            self._skill_detail(name, entry),
            lambda: set_enabled(self._home, name, enable),
            f"{name} is {word}.",
        )

    async def _update_skill(self, name: str) -> None:
        entry = self._lock_entry(name)
        if entry is None:
            await self.notice(f"{escape_for_display(name)} is not installed")
            return
        if "://" in entry.source:
            self._run_skill_flow(self._update_remote(name, entry))
            return
        if entry.source == "draft":
            await self.notice(
                f"{name} came from a draft: review a newer draft with /skills drafts."
            )
            return
        checked = check(Path(entry.source))
        if checked.skill.name != name:
            await self.notice(f"The source now holds a skill with another name, so {name} is kept.")
            return
        if checked.hash == entry.hash:
            await self.notice(f"{name} is up to date.")
            return
        try:
            old = check(skills_dir(self._home) / name)
        except CheckError:
            old = None
        review = review_text(
            checked,
            source=entry.source,
            commit=entry.commit,
            old=old,
            description_chars=self._config.skills.description_chars,
        )
        detail = {**self._skill_detail(name, entry), "hash": checked.hash}

        async def answered(yes: bool | None) -> None:
            if yes:
                await self._keep_skill_change(
                    "skill_updated",
                    detail,
                    lambda: update(
                        self._home,
                        checked,
                        entry.source,
                        entry.commit,
                        self._now(),
                        self._runtime.trash,
                    ),
                    f"Updated {name}.",
                )

        self.push_screen(SkillReviewScreen(f"Update the skill {name}?", review), answered)

    def _run_skill_flow(self, flow: Coroutine[None, None, None]) -> None:
        """Runs a screen-driven skill flow as a worker, so the chat stays responsive."""

        async def guarded() -> None:
            try:
                await flow
            except (
                LockError,
                LibraryError,
                CheckError,
                DraftError,
                FetchError,
                AuditError,
            ) as error:
                await self.notice(escape_for_display(str(error)))

        self.run_worker(guarded(), exit_on_error=False)

    async def _fetch_remote(self, source: Source | CloneSource) -> FetchedSkill | None:
        """Asks about the hosts, then downloads behind a cancel screen; None means nothing was."""

        async def ask(title: str, question: str) -> bool:
            return bool(
                await self.push_screen(ConfirmScreen(title, question), wait_for_dismiss=True)
            )

        if isinstance(source, CloneSource):
            fetched = await self._clone_remote(source, ask)
        else:
            fetched = await self._download_remote(source, ask)
        if fetched is None:
            await self.notice("Nothing was downloaded or kept.")
        return fetched

    async def _download_remote(
        self, source: Source, ask: Callable[[str, str], Awaitable[bool]]
    ) -> FetchedSkill | None:
        async def fetch(hosts: frozenset[str]) -> FetchedSkill | None:
            return await run_cancellable(
                self,
                fetch_skill(
                    source,
                    approved_hosts=hosts,
                    transport=self._runtime.skill_transport,
                    audit=self._runtime.audit,
                    clock=self._runtime.clock,
                    user=self._runtime.user,
                ),
            )

        return await fetch_approved(source, ask, fetch)

    async def _clone_remote(
        self, source: CloneSource, ask: Callable[[str, str], Awaitable[bool]]
    ) -> FetchedSkill | None:
        """Asks about the one host, then clones inside the shell's sandbox."""
        sandbox = self._runtime.git
        if sandbox is None:
            await self.notice("Installing from a git address needs the shell tool, which is off.")
            return None
        if not await ask("Connect to this host?", hosts_question((source.host,))):
            return None
        return await run_cancellable(
            self,
            clone_skill(
                source,
                approved_host=source.host,
                runner=sandbox.runner,
                path=sandbox.path,
                home=str(sandbox.home),
                agentos_home=str(self._home),
                audit=self._runtime.audit,
                clock=self._runtime.clock,
                user=self._runtime.user,
            ),
        )

    async def _install_remote(self, where: str) -> None:
        address = where.strip()
        try:
            source = _parse_remote(address)
        except SourceError as error:
            await self.notice(
                f"Not an address a skill can come from: {escape_for_display(str(error))}"
            )
            return
        self._run_skill_flow(self._install_fetched(source, address))

    async def _install_fetched(self, source: Source | CloneSource, address: str) -> None:
        fetched = await self._fetch_remote(source)
        if fetched is not None:
            await self._review_install(fetched.checked, address, fetched.commit)

    async def _review_install(self, checked: CheckedSkill, source: str, commit: str | None) -> None:
        """Shows the review of a new skill and installs it on yes; a worker must run this."""
        name = checked.skill.name
        if self._lock_entry(name) is not None or skills_dir(self._home).joinpath(name).exists():
            await self.notice(f"{name} is already installed: use /skills update {name}")
            return
        review = review_text(
            checked,
            source=source,
            commit=commit,
            old=None,
            description_chars=self._config.skills.description_chars,
        )
        detail: JsonObject = {
            "name": name,
            "source": source,
            "commit": commit,
            "hash": checked.hash,
        }
        if await self.push_screen(
            SkillReviewScreen(f"Install the skill {name}?", review), wait_for_dismiss=True
        ):
            await self._keep_skill_change(
                "skill_installed",
                detail,
                lambda: install(self._home, checked, source, commit, self._now()),
                f"Installed {name}. Run it with /{name} and your prompt.",
            )

    # Drafts the agent proposed

    async def _announce_drafts(self, task: TaskId) -> None:
        """Says which skills the agent drafted during the task, if any."""
        try:
            events = self._runtime.audit.for_task(task)
        except AuditError:
            return
        for name in drafted_names(events):
            await self.notice(
                f"The agent drafted a skill: {escape_for_display(name)}. "
                "/skills drafts to review it."
            )

    async def _drafts_command(self, rest: str) -> None:
        words = rest.split(None, 1)
        if not words:
            await self._list_drafts()
        elif words[0] == "remove" and len(words) == 2:
            await self._remove_draft(words[1].strip())
        elif len(words) == 1:
            self._run_skill_flow(self._review_draft(words[0]))
        else:
            await self.notice(SKILLS_USAGE)

    async def _list_drafts(self) -> None:
        names = list_drafts(self._home)
        if not names:
            await self.notice("No drafts. The agent saves one when it proposes a skill.")
            return
        await self.notice(
            "\n".join(names)
            + "\n/skills drafts <name> to review one, /skills drafts remove <name>."
        )

    async def _review_draft(self, name: str) -> None:
        # Read again now, so what the user edited is what they review and what is installed.
        await self._review_install(read_draft(self._home, name), "draft", None)

    async def _remove_draft(self, name: str) -> None:
        if name not in list_drafts(self._home):
            await self.notice(f"There is no draft named {escape_for_display(name)}.")
            return
        question = f"Move the draft {name} to the Trash? The agent can propose it again."

        async def answered(yes: bool | None) -> None:
            if yes:
                await self._keep_skill_change(
                    "skill_draft_removed",
                    {"name": name},
                    lambda: remove_draft(self._home, name, self._runtime.trash),
                    f"Removed the draft {name}; its folder is in the Trash.",
                )

        self.push_screen(ConfirmScreen("Remove this draft?", question), answered)

    async def _update_remote(self, name: str, entry: LockEntry) -> None:
        try:
            source = _parse_remote(entry.source)
        except SourceError as error:
            await self.notice(
                f"The recorded source is no longer valid: {escape_for_display(str(error))}"
            )
            return
        fetched = await self._fetch_remote(source)
        if fetched is None:
            return
        checked = fetched.checked
        if checked.skill.name != name:
            await self.notice(f"The source now holds a skill with another name, so {name} is kept.")
            return
        if fetched.commit == entry.commit and checked.hash == entry.hash:
            await self.notice(f"{name} is up to date.")
            return
        try:
            old = check(skills_dir(self._home) / name)
        except CheckError:
            old = None
        review = update_header(
            entry.commit, fetched.commit, entry.hash, checked.hash
        ) + review_text(
            checked,
            source=entry.source,
            commit=fetched.commit,
            old=old,
            description_chars=self._config.skills.description_chars,
        )
        detail = {**self._skill_detail(name, entry), "commit": fetched.commit, "hash": checked.hash}
        if await self.push_screen(
            SkillReviewScreen(f"Update the skill {name}?", review), wait_for_dismiss=True
        ):
            await self._keep_skill_change(
                "skill_updated",
                detail,
                lambda: update(
                    self._home,
                    checked,
                    entry.source,
                    fetched.commit,
                    self._now(),
                    self._runtime.trash,
                ),
                f"Updated {name}.",
            )

    async def _review_skill(self, name: str) -> None:
        found = next((skill for skill in self._found_skills() if skill.name == name), None)
        if found is None:
            await self.notice(f"There is no skill named {escape_for_display(name)}.")
            return
        checked: CheckedSkill | None = found.checked
        if found.state is not State.NEEDS_REVIEW or checked is None:
            why = found.problem or f"it is {found.state.value}"
            await self.notice(f"{name}: nothing to review ({escape_for_display(why)}).")
            return
        entry = self._lock_entry(name)
        source = entry.source if entry else str(found.folder)
        review = review_text(
            checked,
            source=source,
            commit=entry.commit if entry else None,
            old=None,
            description_chars=self._config.skills.description_chars,
        )
        detail: JsonObject = {
            "name": name,
            "source": source,
            "commit": entry.commit if entry else None,
            "hash": checked.hash,
        }

        async def answered(yes: bool | None) -> None:
            if yes:
                await self._keep_skill_change(
                    "skill_reviewed",
                    detail,
                    lambda: approve(self._home, found, self._now()),
                    f"{name} is reviewed and enabled.",
                )

        self.push_screen(SkillReviewScreen(f"Approve the skill {name}?", review), answered)

    async def _remove_skill(self, name: str) -> None:
        entry = self._lock_entry(name)
        if entry is None and not skills_dir(self._home).joinpath(name).exists():
            await self.notice(f"{escape_for_display(name)} is not installed")
            return
        question = f"Move {name} to the Trash and forget it? You can install it again later."

        async def answered(yes: bool | None) -> None:
            if yes:
                await self._keep_skill_change(
                    "skill_removed",
                    self._skill_detail(name, entry),
                    lambda: remove(self._home, name, self._runtime.trash),
                    f"Removed {name}; its folder is in the Trash.",
                )

        self.push_screen(ConfirmScreen("Remove this skill?", question), answered)

    # Commands

    async def _command(self, name: str, arguments: str) -> None:
        match name:
            case "help":
                await self.notice(self._help(arguments))
            case "exit" | "quit":
                await self.leave()
            case "clear":
                await self._clear()
            case "status":
                await self.notice("\n".join(self._status()))
            case "keys":
                self.push_screen(KeyScreen(self._store, self._config.secrets), self._key_done)
            case "audit":
                await self._audit(arguments)
            case "tasks":
                await self._tasks()
            case "logs":
                await self._logs()
            case "skills":
                await self._skills_command(arguments)
            case "folders":
                await self._folders_command(arguments)
            case "agents":
                await self.action_toggle_agents()
            case "orders":
                self.run_worker(
                    chat_orders(
                        self, arguments, self._runtime, self._home, self.notice, self._scheduler
                    ),
                    exit_on_error=False,
                )
            case "connectors":
                self.run_worker(
                    chat_connectors(self, arguments, self._runtime, self._config, self.notice),
                    exit_on_error=False,
                )
            case _:
                await self._model_command(arguments)

    def _help(self, topic: str) -> str:
        if not topic:
            return "\n".join(slash.help_text())
        return about_text(topic, self._runtime.setup())

    def _status(self) -> list[str]:
        return status_lines(
            model=str(self._runtime.model),
            mode=self._config.mode,
            folders=self._runtime.allowed,
            tools=self._runtime.tool_names,
            tasks_run=self._tasks_run,
            key_source=self._key_source,
            notes=self._note_paths(),
            trusted=len(self._trusted),
            connectors=connectors_status_line(
                self._config,
                self._runtime.servers.status() if self._runtime.servers else (),
            ),
        )

    def _note_paths(self) -> list[str]:
        return [note.path for note in self._runtime.notes]

    async def _clear(self) -> None:
        self._memory = ()
        for widget in list(self._transcript.children):
            if not widget.has_class("welcome"):
                await widget.remove()

    async def _tasks(self) -> None:
        try:
            tasks = self._runtime.tasks.recent(self._runtime.user, LIST_TASKS)
        except TaskStoreError as error:
            await self.notice(f"the records could not be read: {escape_for_display(str(error))}")
            return
        await self.notice("\n".join(task_lines(tasks)))

    async def _logs(self) -> None:
        logs = self._runtime.logs
        if logs is None:
            await self.notice("the log is not being kept in this session")
            return
        try:
            recent = self._runtime.tasks.recent(self._runtime.user, 1)
            if not recent:
                await self.notice("no task to show yet")
                return
            rows = logs.handler.recent(recent[0].id, None, LIST_LOGS)
        except (TaskStoreError, LogStoreError) as error:
            await self.notice(f"the log could not be read: {escape_for_display(str(error))}")
            return
        await self.notice("\n".join(log_lines(rows)))

    async def _audit(self, arguments: str) -> None:
        try:
            if arguments:
                try:
                    task = TaskId.parse(arguments)
                except TaskIdError:
                    await self.notice("no task with that id")
                    return
            else:
                recent = self._runtime.tasks.recent(self._runtime.user, 1)
                if not recent:
                    await self.notice("no task to show yet")
                    return
                task = recent[0].id
            events_ = self._runtime.audit.for_task(task)
        except (TaskStoreError, AuditError) as error:
            await self.notice(f"the records could not be read: {escape_for_display(str(error))}")
            return
        await self.notice("\n".join(audit_lines(events_)) if events_ else "no task with that id")

    async def _key_done(self, result: str | None) -> None:
        if result:
            await self.notice(result)

    # The slash menu and history

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        menu = self._menu
        text = event.text_area.text
        searching = self._search is not None
        skills = self._menu_entries() if text.startswith("/") and not searching else []
        matches = [] if searching else slash.complete_with_skills(text, skills)
        mention = None
        paths: list[str] = []
        if not matches and not searching:
            before = self._prompt.before_cursor()
            mention = mention_at(before, len(before))
            if mention is not None:
                paths = completions(mention.partial, self._runtime.folders)
        self._menu_names = [name for name, _ in matches]
        self._menu_skills = {n for n, _, _ in skills if not slash.is_known(n)}
        self._mention = mention if paths else None
        self._mention_paths = paths
        menu.clear_options()
        menu.add_options(
            [
                Option(Text.assemble((f"/{name}", "bold"), (f"  {description}", "dim")))
                for name, description in matches
            ]
            + [Option(Text(escape_for_display(path))) for path in paths]
        )
        menu.display = bool(matches or paths)
        if matches or paths:
            menu.highlighted = 0

    def move_in_menu(self, step: int) -> None:
        """Moves the highlight in the open slash menu."""
        if step < 0:
            self._menu.action_cursor_up()
        else:
            self._menu.action_cursor_down()

    def complete_command(self) -> None:
        """Tab: fills in the highlighted command, or inserts the highlighted path as text."""
        box = self._prompt
        if self._mention is not None:
            before = box.before_cursor()
            path = self._mention_paths[self._menu.highlighted or 0]
            kept = before[: self._mention.start] + "@" + path
            box.text = kept + box.text[len(before) :]
            box.move_cursor((kept.count("\n"), len(kept) - (kept.rfind("\n") + 1)))
            return
        if not self._menu_names:
            return
        box.text = f"/{self._menu_names[self._menu.highlighted or 0]}"
        box.move_cursor(box.document.end)

    def recall(self, step: int) -> None:
        """Up or Down at the edge of the box: an older or newer sent message."""
        box = self._prompt
        text = self._history.previous(box.text) if step < 0 else self._history.next()
        if text is not None:
            box.text = text
            box.move_cursor(box.document.end)

    def search_history(self) -> None:
        """Ctrl+R: starts looking back through the history, or finds the next older match."""
        if self._search is None:
            self._search = _Search(self._prompt.text)
            self._menu.display = False
            self._menu_names, self._mention_paths, self._mention = [], [], None
        elif self._search.found is not None:
            self._find(self._search.found)
        self._paint_hint()

    def search_key(self, event: events.Key) -> None:
        """A key pressed while searching: Enter keeps the match, Esc gives back the draft."""
        search = self._search
        assert search is not None
        if event.key in ("enter", "escape"):
            self._end_search(keep=event.key == "enter")
            return
        if event.key == "backspace":
            search.query = search.query[:-1]
        elif event.is_printable and event.character:
            search.query += event.character
        else:
            return
        self._find(None)
        self._paint_hint()

    def _find(self, before: int | None) -> None:
        """Looks for the query among the messages older than `before`; shows a match."""
        search = self._search
        assert search is not None
        found = self._history.search(search.query, before) if search.query else None
        if found is None:
            if before is None:
                search.found = None
            return
        search.found = found
        self._prompt.text = self._history.entries[found]
        self._prompt.move_cursor(self._prompt.document.end)

    def _end_search(self, *, keep: bool) -> None:
        search = self._search
        assert search is not None
        self._search = None
        if not keep:
            self._prompt.text = search.draft
            self._prompt.move_cursor(self._prompt.document.end)
        self._paint_hint()

    # Stopping

    async def stop_task(self) -> None:
        """Esc: interrupts the running task, if there is one; queued messages come back."""
        if self._work is not None:
            await self._unqueue()
            self._work.cancel()

    async def control_c(self) -> None:
        """Ctrl+C: interrupts a task; at an idle prompt clears the box, and twice quickly leaves."""
        if self._search is not None:
            self._end_search(keep=False)
            return
        if self._work is not None:
            await self._unqueue()
            self._work.cancel()
            return
        now = self._clock()
        if self._last_ctrl_c is not None and now - self._last_ctrl_c < CTRL_C_WINDOW_SECS:
            await self.leave()
            return
        self._last_ctrl_c = now
        self._prompt.clear()
        await self.notice("Press Ctrl+C again to exit.")

    async def control_d(self) -> None:
        """Ctrl+D on an empty box: twice quickly leaves."""
        now = self._clock()
        if self._last_ctrl_d is not None and now - self._last_ctrl_d < CTRL_D_WINDOW_SECS:
            await self.leave()
            return
        self._last_ctrl_d = now
        await self.notice("Press Ctrl+D again to exit.")

    async def leave(self) -> None:
        """Stops any running task (it is recorded as cancelled) and closes the app."""
        work = self._work
        self._waiting = []  # nothing is sent once the app is closing
        if work is not None:
            work.cancel()
            with contextlib.suppress(asyncio.CancelledError, TimeoutError):
                async with asyncio.timeout(SHUTDOWN_WAIT_SECS):
                    await asyncio.wait([work])
        await self._stop_orders()
        self.exit()

    async def on_unmount(self) -> None:
        """However the app closes, a task still running is stopped, and so are order runs."""
        if self._work is not None:
            self._work.cancel()
        await self._stop_orders()


def _tail(path: str, width: int = 44) -> str:
    """The end of a long path, which is the part that tells folders apart."""
    return path if len(path) <= width else "\u2026" + path[-(width - 1) :]


def _parse_remote(address: str) -> Source | CloneSource:
    """The source an https address names: a repository ending in .git is cloned."""
    if address.partition("#")[0].endswith(".git"):
        return parse_clone_source(address)
    return parse_source(address)


def _block(widget: Static | Horizontal | Collapsible, kind: str) -> Widget:
    widget.add_class(kind)
    return widget


def _user_line(text: str) -> Widget:
    return _block(Static(Text(f"> {text}")), "user")


def _error_line(text: str) -> Widget:
    return _block(Static(Text(f"{BULLET} {text}")), "error")


def _widget_for(block: Block) -> Widget:
    match block:
        case Say(text):
            row = Horizontal(Static(BULLET, classes="bullet"), Markdown(text, open_links=False))
            return _block(row, "reply")
        case ToolLine(name, summary):
            line = Text.assemble((f"{BULLET} ", ACCENT), (name, "bold"), (f"({summary})", "dim"))
            return _block(Static(line), "tool")
        case ToolResult(brief, ok):
            result = _block(Static(Text(f"  {RESULT_MARK}  {brief}")), "result")
            if not ok:
                result.add_class("bad")
            return result
        case Failure(reason):
            return _error_line(reason)
        case Interrupted():
            return _block(Static(Text("Interrupted")), "interrupted")

"""Opens the real chat app headless, on a real runtime with a scripted model, and drives it."""

import asyncio
import sys
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, overload

from rich.text import Text
from textual.pilot import Pilot
from textual.widget import Widget
from textual.widgets import Markdown, Static

from agentos.cli.app import ChatApp, PromptBox
from agentos.cli.history import History, history_path
from agentos.cli.home import prepare_home
from agentos.cli.runtime import Runtime, build_runtime
from agentos.cli.secrets import LayeredSecretStore
from agentos.core.config import Config, parse_config
from agentos.core.secrets import Redactor, Secret
from agentos.models.http import HttpTransport
from tests.support.keychain import FakeKeychain
from tests.support.replies import text_reply
from tests.support.transport import FixtureTransport

FAKE_RUNNER = str(Path(__file__).resolve().parent / "fake_runner.py")
KEY = "sk-test-0123456789abcdef0123456789"
CONFIG = 'model = "openai:gpt-test"\n[files]\nallowed = ["{work}"]\n'


class Ticking:
    """A clock that moves only when told to."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@dataclass
class Chat:
    """The running app and what a test needs to look at around it."""

    app: ChatApp
    pilot: Pilot[None]
    runtime: Runtime
    config: Config
    history: History
    keychain: FakeKeychain
    clock: Ticking
    home: Path
    work: Path
    config_path: Path
    trashed: list[str] = field(default_factory=list[str])

    @property
    def prompt(self) -> PromptBox:
        return self.app.query_one(PromptBox)

    async def write(self, text: str) -> None:
        """Puts text in the input box as if typed."""
        self.prompt.insert(text)
        await self.pilot.pause()

    async def press(self, *keys: str) -> None:
        await self.pilot.press(*keys)
        await self.pilot.pause()

    async def send(self, text: str) -> None:
        """Types a message and presses Enter, then waits for the task to finish."""
        await self.write(text)
        await self.press("enter")
        await self.settle()

    async def settle(self, seconds: float = 10.0) -> None:
        """Waits until no task is running and everything reported has been drawn."""
        async with asyncio.timeout(seconds):
            while self.app.busy:
                await self.pilot.pause(0.02)
        await self.pilot.pause()

    def blocks(self) -> list[tuple[str, str]]:
        """The transcript, in order, as (kind, plain text)."""
        found: list[tuple[str, str]] = []
        for widget in self.app.query("#transcript > *"):
            kind = next(iter(sorted(set(widget.classes) - {"bad"})), "")
            found.append((kind, plain(widget)))
        return found

    def texts(self, kind: str) -> list[str]:
        return [text for found, text in self.blocks() if found == kind]

    def text_of(self, selector: str) -> str:
        """The text of one widget, found by its id."""
        return plain(self.app.query_one(selector))

    def screen_text(self) -> str:
        """Everything drawn on the screen, as the terminal would show it."""
        return self.app.export_screenshot()


def plain(widget: Widget) -> str:
    """The text a widget shows."""
    if isinstance(widget, Markdown):
        return widget.source
    for markdown in widget.query(Markdown):
        return markdown.source
    if isinstance(widget, Static):
        content = widget.content
        return content.plain if isinstance(content, Text) else str(content)
    return " ".join(plain(child) for child in widget.children)


@asynccontextmanager
async def open_chat(
    tmp_path: Path,
    transport: HttpTransport,
    *,
    size: tuple[int, int] = (100, 30),
    config: str | None = None,
    runner: str | None = "check_ok",
    keychain: FakeKeychain | None = None,
    app_class: type[ChatApp] = ChatApp,
    stream: bool = False,
    cwd: Path | None = None,
    trust_cwd: bool = False,
) -> AsyncGenerator[Chat]:
    """Builds the runtime and the app the way startup does, and runs the app headless."""
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    config_text = (config or CONFIG).format(work=work)
    parsed = parse_config(config_text)
    home = tmp_path / "home"
    prepare_home(home)
    config_path = home / "config.toml"
    config_path.write_text(config_text)
    config_path.chmod(0o600)
    command = [sys.executable, FAKE_RUNNER, runner] if runner else None
    trashed: list[str] = []
    runtime = await build_runtime(
        parsed,
        home=home,
        user_home=tmp_path,
        key=Secret(KEY),
        transport=transport,
        trash=trashed.append,
        runner_command=command,
    )
    keychain = keychain or FakeKeychain()
    clock = Ticking()
    store = LayeredSecretStore(environ={}, dotenv=None, keychain=keychain, warn=lambda _text: None)
    history = History(history_path(home, tmp_path), Redactor([Secret(KEY)]))
    app = app_class(
        runtime=runtime,
        config=parsed,
        history=history,
        store=store,
        key_source="environment",
        cwd=cwd or tmp_path,
        clock=clock,
        stream_text=stream,
        home=home,
        trust_cwd=trust_cwd,
    )
    try:
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            yield Chat(
                app,
                pilot,
                runtime,
                parsed,
                history,
                keychain,
                clock,
                home,
                work,
                config_path,
                trashed,
            )
    finally:
        runtime.close()


async def until(check: Callable[[], bool], chat: Chat, seconds: float = 10.0) -> None:
    """Waits (a little at a time) until `check()` is true."""
    async with asyncio.timeout(seconds):
        while not check():
            await chat.pilot.pause(0.02)


@overload
def drive(
    tmp_path: Path,
    scenario: Callable[[Chat], Awaitable[None]],
    transport: None = None,
    **options: Any,
) -> FixtureTransport: ...


@overload
def drive[T: HttpTransport](
    tmp_path: Path, scenario: Callable[[Chat], Awaitable[None]], transport: T, **options: Any
) -> T: ...


def drive(
    tmp_path: Path,
    scenario: Callable[[Chat], Awaitable[None]],
    transport: HttpTransport | None = None,
    **options: Any,
) -> HttpTransport:
    """Opens the chat on a scripted model, runs the scenario, and gives back the transport."""
    used = transport or FixtureTransport(reply=text_reply("Hello!"))

    async def go() -> None:
        async with open_chat(tmp_path, used, **options) as chat:
            await scenario(chat)

    asyncio.run(asyncio.wait_for(go(), 90))
    return used

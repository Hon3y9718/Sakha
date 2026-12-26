"""A scripted terminal and a prepared home folder, for tests of the command and of startup."""

import sys
from pathlib import Path

from agentos.cli.commands import run_cli
from agentos.cli.startup import Env
from tests.support.keychain import FakeKeychain
from tests.support.transport import FixtureTransport

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
FAKE_RUNNER = str(Path(__file__).resolve().parent / "fake_runner.py")
KEY = "sk-test-0123456789abcdef0123456789"
CONFIG = 'model = "openai:gpt-test"\n[files]\nallowed = ["~/work"]\n'
DEVELOPMENT = 'mode = "development"\n' + CONFIG


class Terminal:
    """A scripted terminal: answers in order, and everything printed, split by stream."""

    def __init__(self, tmp_path: Path, *answers: str, interactive: bool = True) -> None:
        self.out: list[str] = []
        self.err: list[str] = []
        self.answers = list(answers)
        self.stdin = ""
        self.home = tmp_path
        self.agentos = tmp_path / ".agentos"
        self.keychain = FakeKeychain()
        self.transport = FixtureTransport(
            reply=(FIXTURES / "openai" / "reply_text.json").read_text()
        )
        self.environ: dict[str, str] = {}
        self.interactive = interactive
        self.runner: list[str] | None = [sys.executable, FAKE_RUNNER, "check_ok"]

    def env(self) -> Env:
        return Env(
            environ=self.environ,
            user_home=self.home,
            cwd=self.home,
            interactive=self.interactive,
            ask=lambda prompt: self.answers.pop(0),
            ask_secret=lambda prompt: self.answers.pop(0),
            read_stdin=lambda: self.stdin,
            out=self.out.append,
            err=self.err.append,
            keychain=self.keychain,
            transport=self.transport,
            trash=lambda _path: None,
            runner_command=self.runner,
            run_program=_no_outside_program,
        )

    def run(self, *argv: str) -> int:
        return run_cli(argv, self.env())

    @property
    def printed(self) -> str:
        return "\n".join([*self.out, *self.err])


def configured(tmp_path: Path, config: str = CONFIG, **environ: str) -> Terminal:
    term = Terminal(tmp_path)
    term.agentos.mkdir(mode=0o700)
    (term.agentos / "config.toml").write_text(config)
    (term.agentos / "config.toml").chmod(0o600)
    (tmp_path / "work").mkdir()
    term.environ = {"OPENAI_API_KEY": KEY, **environ}
    return term


def _no_outside_program(command: object) -> int:
    """Tests never run a real outside program such as `uv tool uninstall`."""
    raise AssertionError(f"a test tried to run an outside program: {command!r}")

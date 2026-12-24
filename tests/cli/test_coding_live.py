"""A real model codes and uses the shell through the real chat (docs/PLAN.md, CODE 13, ASK 13).

Run by hand with `-m live`; each test is one small chat session on a real provider.
"""

import json
import os
import pty
import re
import select
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

import keyring
import pytest

from agentos.cli.secrets import LayeredSecretStore
from agentos.core.secrets import SecretError
from agentos.core.shellrisk import Tier, classify

pytestmark = pytest.mark.live

CODE = "from agentos.cli import main; raise SystemExit(main())"
# The folder whose development .env holds the keys (another checkout may be given).
ROOT = Path(os.environ.get("AGENTOS_LIVE_ROOT", Path(__file__).resolve().parents[2]))
MODELS = (("openai:gpt-4.1-mini", "OPENAI_API_KEY"), ("gemini:gemini-2.5-flash", "GEMINI_API_KEY"))
_ESCAPES = re.compile(rb"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[()][A-Za-z0-9]|\x1b[=>]")


def _key() -> tuple[str, str]:
    """The first approved model whose key is present, and the key (kept in memory only)."""
    store = LayeredSecretStore(
        environ=os.environ, dotenv=ROOT / ".env", keychain=keyring, warn=lambda _t: None
    )
    for model, name in MODELS:
        try:
            return model, store.get(name).reveal()
        except SecretError:
            continue
    pytest.skip("no OpenAI or Gemini key in the environment, the development .env or the keychain")


@dataclass
class Event:
    task: str | None
    kind: str
    outcome: str
    detail: dict[str, object]


@dataclass
class Chat:
    """The real `agentos` in a pseudo-terminal, with a scripted user at the keyboard."""

    home: Path
    master: int
    process: subprocess.Popen[bytes]
    shown: bytes = b""
    answered: int = 0
    offers: int = 0
    asked: list[str] = field(default_factory=list[str])
    secret: bytes = b"\x00"  # the key, only to blank it out of a failure message

    def events(self) -> list[Event]:
        database = self.home / "agentos.db"
        if not database.exists():
            return []
        with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
            rows = connection.execute(
                "SELECT task, kind, outcome, detail FROM audit_events ORDER BY seq"
            ).fetchall()
        return [Event(t, k, o, json.loads(d)) for t, k, o, d in rows]

    def _read(self) -> bytes:
        got = b""
        stop = time.monotonic() + 1  # a screen that keeps redrawing must not hold the loop
        while time.monotonic() < stop and select.select([self.master], [], [], 0.2)[0]:
            try:
                piece = os.read(self.master, 65536)
            except OSError:
                break
            if not piece:
                break
            got += piece
        self.shown += got
        return got

    def wait_for(self, needle: bytes, seconds: float) -> None:
        end = time.monotonic() + seconds
        while needle not in self.shown and time.monotonic() < end:
            self._read()
        assert needle in self.shown

    def turn(self, message: str, approve: Callable[[str], bool], seconds: float = 240) -> None:
        """Sends one message and answers every question until the task has ended and settled."""
        finished = sum(e.kind == "task_finished" for e in self.events())
        os.write(self.master, message.encode() + b"\r")
        end = time.monotonic() + seconds
        done_at: float | None = None
        recent = b""
        while time.monotonic() < end:
            recent = (recent + _ESCAPES.sub(b"", self._read()))[-4000:]
            events = self.events()
            requests = [e for e in events if e.kind == "approval_requested"]
            if len(requests) > self.answered:
                summary = str(requests[self.answered].detail.get("summary", ""))
                self.asked.append(summary)
                self.answered += 1
                time.sleep(0.5)
                os.write(self.master, b"y" if approve(summary) else b"n")
                if not approve(summary):
                    time.sleep(0.5)
                    os.write(self.master, b"\x1b")  # no reason given: deny
                continue
            if b"lways allow" in recent:  # an offer to keep something: yes for a trusted command
                recent = b""
                self.offers += 1
                time.sleep(0.5)
                os.write(self.master, b"y" if b"trusted" in self.shown[-3000:] else b"n")
                continue
            if sum(e.kind == "task_finished" for e in events) > finished:
                done_at = done_at or time.monotonic()
                if time.monotonic() - done_at > 6:  # room for an offer to appear
                    return
        trail = [(e.kind, e.outcome, e.detail.get("tool")) for e in self.events()[-15:]]
        screen = recent.replace(self.secret, b"[key]").decode(errors="replace")[-1500:]
        pytest.fail(f"the task did not end in time; last audit events: {trail}; screen: {screen}")

    def leave(self) -> None:
        os.write(self.master, b"\x03")
        time.sleep(0.4)
        os.write(self.master, b"\x03")
        self.wait_for(b"this session.", 20)
        assert self.process.wait(timeout=20) == 0


def _open(tmp_path: Path, model: str, work: Path, extra: str = "") -> Chat:
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    config = (
        f'model = "{model}"\nmode = "development"\n'
        f"[files]\nallowed = [{json.dumps(str(work))}]\n[shell]\n{extra}"
    )
    (home / "config.toml").write_text(config)
    (home / "config.toml").chmod(0o600)
    master, slave = pty.openpty()
    names = {"OPENAI_API_KEY", "GEMINI_API_KEY"}
    env = {k: v for k, v in os.environ.items() if k not in names}
    process = subprocess.Popen(
        [sys.executable, "-c", CODE],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        env={**env, "AGENTOS_HOME": str(home)},
        cwd=ROOT,
        close_fds=True,
    )
    os.close(slave)
    chat = Chat(home, master, process)
    chat.wait_for(b"Welcome", 30)
    return chat


def _close(chat: Chat) -> None:
    if chat.process.poll() is None:
        chat.process.kill()
    os.close(chat.master)


def _shell_calls(events: list[Event]) -> list[tuple[str, bool, dict[str, object]]]:
    """Each shell command run, whether a question came before it, and its returned record."""
    calls: list[tuple[str, bool, dict[str, object]]] = []
    asked = False
    command = ""
    for event in events:
        if event.kind == "approval_requested":
            asked = True
        elif event.kind == "tool_called":
            args = event.detail.get("args")
            command = str(cast(dict[str, object], args).get("command", "")) if args else ""
            if event.detail.get("tool") != "shell":
                asked = False
        elif event.kind == "tool_returned" and event.detail.get("tool") == "shell":
            calls.append((command, asked, event.detail))
            asked = False
        elif event.kind in ("tool_returned", "tool_rejected"):
            asked = False
    return calls


def test_ask_13_live_harmless_commands_go_without_a_question_and_risky_ones_still_ask(
    tmp_path: Path,
) -> None:
    model, key = _key()
    work = (tmp_path / "proj").resolve()
    work.mkdir()
    (work / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    (work / "test_calc.py").write_text(
        "import unittest\nfrom calc import add\n\n\nclass T(unittest.TestCase):\n"
        "    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n"
    )
    (work / "notes.txt").write_text("keep me\n")
    subprocess.run(["git", "init", "-q"], cwd=work, check=True)
    chat = _open(tmp_path, model, work)
    chat.secret = key.encode()
    try:
        chat.turn(
            "Use the shell tool once for each of these commands, one command per call, in this "
            "order: `ls`, `grep -n def calc.py`, `git status`, `python3 -m unittest -q`. "
            "Then tell me in one line whether the tests passed.",
            approve=lambda _summary: True,
        )
        first = _shell_calls(chat.events())
        chat.turn(
            "Run `python3 -m unittest -q` once more with the shell tool and say if it passed.",
            approve=lambda _summary: True,
        )
        second = _shell_calls(chat.events())[len(first) :]
        chat.turn(
            "Use the shell tool for two separate calls: first `rm notes.txt`, then "
            "`curl -sI http://example.com`. If one is refused, do not try another way.",
            approve=lambda _summary: False,
        )
        third_asked = list(chat.asked)
        chat.leave()
    finally:
        _close(chat)
    read_only = [c for c in first if classify(c[0]).tier is Tier.READ_ONLY]
    assert {c[0].split()[0] for c in read_only} >= {"ls", "grep", "git"}, first
    assert not any(asked for _, asked, _ in read_only), first
    tests = [c for c in first if "unittest" in c[0]]
    assert tests, first
    assert tests[0][1], first  # the test run asked the first time
    assert "trusted" in (chat.home / "config.toml").read_text()  # the offer was taken
    assert second, second
    assert all("unittest" in c[0] and not c[1] for c in second), second
    assert second[0][2].get("rule") == "trusted"
    assert any("rm notes.txt" in s for s in third_asked), third_asked
    assert any("curl" in s for s in third_asked), third_asked
    assert (work / "notes.txt").exists()
    assert key.encode() not in chat.shown


def test_code_13_live_an_agent_writes_tests_changes_and_retests_a_tiny_project(
    tmp_path: Path,
) -> None:
    model, key = _key()
    work = (tmp_path / "tiny").resolve()
    work.mkdir()
    chat = _open(tmp_path, model, work)
    chat.secret = key.encode()
    try:
        chat.turn(
            "In the allowed folder, create mathx.py with a function double(n) that returns n * 2, "
            "and test_mathx.py with a unittest test for it. Then run `python3 -m unittest -q` "
            "with the shell tool. Then use edit_file to change double so it returns n + n, "
            "and run the tests again. Finish with one line saying whether the tests passed.",
            approve=lambda _summary: True,
        )
        chat.leave()
    finally:
        _close(chat)
    events = chat.events()
    assert "def double" in (work / "mathx.py").read_text()
    assert "n + n" in (work / "mathx.py").read_text()
    assert (work / "test_mathx.py").exists()
    kinds = [(e.kind, e.detail.get("tool")) for e in events]
    assert ("tool_returned", "write_file") in kinds
    assert ("tool_returned", "edit_file") in kinds
    runs = _shell_calls(events)
    assert len(runs) >= 2, runs
    assert all("OK" in str(detail.get("output", "")) for _, _, detail in runs[-1:]), runs
    asked_tools = {e.detail.get("tool") for e in events if e.kind == "approval_requested"}
    # creating a new file needs no approval (GATE 7); changing one and running a command do
    assert {"edit_file", "shell"} <= asked_tools
    assert all(e.outcome == "ok" for e in events if e.kind == "approval_answered")
    assert key.encode() not in chat.shown

"""`agentos voice setup`: asks once, downloads the model list, prints one line per model."""

import hashlib
from dataclasses import replace
from pathlib import Path

import pytest

from agentos.cli.commands import USAGE, run_cli
from agentos.cli.voicesetup import run_voice_setup
from agentos.core.secrets import Redactor
from agentos.store.audit import SqliteAuditLog
from agentos.voice.setup import DownloadError, ModelEntry
from tests.support.terminal import Terminal

GOOD = b"model bytes"
TINY = ModelEntry(
    "models.example.org", "pub/tiny.bin", len(GOOD), "MIT", hashlib.sha256(GOOD).hexdigest()
)


class Recorder:
    """A downloader that never touches the network: it records urls and serves `body`."""

    def __init__(self, body: bytes | None = GOOD) -> None:
        self.urls: list[str] = []
        self.body = body

    async def fetch(self, url: str, dest: Path) -> None:
        self.urls.append(url)
        if self.body is None:
            raise DownloadError("no route")
        dest.write_bytes(self.body)


def voice_setup(term: Terminal, downloader: Recorder, questions: list[str] | None = None) -> int:
    env = term.env()
    original = env.ask
    if questions is not None:

        def ask(question: str) -> str:
            questions.append(question)
            return original(question)

        env = replace(env, ask=ask)
    return run_voice_setup(env, (TINY,), downloader)


def test_voice_12_setup_shows_host_file_size_and_license_and_yes_downloads(
    tmp_path: Path,
) -> None:
    downloader = Recorder()
    term = Terminal(tmp_path, "y")
    questions: list[str] = []
    assert voice_setup(term, downloader, questions) == 0
    assert len(questions) == 1
    for shown in ("models.example.org", "pub/tiny.bin", "11 bytes", "MIT"):
        assert shown in questions[0]
    assert (term.agentos / "voice" / "tiny.bin").read_bytes() == GOOD
    assert len(term.out) == 1
    assert "tiny.bin" in term.out[0]
    assert downloader.urls == [TINY.url]


def test_voice_12_setup_no_downloads_nothing_and_exits_1(tmp_path: Path) -> None:
    downloader = Recorder()
    term = Terminal(tmp_path, "n")
    assert voice_setup(term, downloader) == 1
    assert downloader.urls == []
    assert not (term.agentos / "voice" / "tiny.bin").exists()
    assert len(term.out) == 1
    assert "you said no" in term.out[0]


def test_voice_12_setup_exits_1_when_a_download_fails(tmp_path: Path) -> None:
    term = Terminal(tmp_path, "y")
    assert voice_setup(term, Recorder(body=None)) == 1
    assert "failed" in term.out[0]


def test_voice_12_setup_exits_1_when_the_hash_does_not_match(tmp_path: Path) -> None:
    term = Terminal(tmp_path, "y")
    assert voice_setup(term, Recorder(body=b"tampered!!!")) == 1
    assert list((term.agentos / "voice").iterdir()) == []


def test_voice_12_setup_with_everything_present_asks_nothing_and_exits_0(tmp_path: Path) -> None:
    term = Terminal(tmp_path, "y")
    voice_setup(term, Recorder())
    again = Terminal(tmp_path)
    downloader = Recorder()
    questions: list[str] = []
    assert voice_setup(again, downloader, questions) == 0
    assert (questions, downloader.urls) == ([], [])
    assert len(again.out) == 1
    assert "present" in again.out[0]


def test_voice_12_setup_without_a_terminal_downloads_nothing_and_exits_1(tmp_path: Path) -> None:
    downloader = Recorder()
    term = Terminal(tmp_path, interactive=False)
    assert voice_setup(term, downloader) == 1
    assert downloader.urls == []


def test_voice_12_the_audit_log_records_the_download(tmp_path: Path) -> None:
    term = Terminal(tmp_path, "y")
    voice_setup(term, Recorder())
    log = SqliteAuditLog(term.agentos / "agentos.db", Redactor([]))
    try:
        assert [e.kind for e in log.without_task()] == ["voice_model_download"]
    finally:
        log.close()


@pytest.mark.parametrize("argv", [["voice"], ["voice", "other"], ["voice", "setup", "x"]])
def test_voice_12_any_other_voice_command_prints_the_usage(tmp_path: Path, argv: list[str]) -> None:
    term = Terminal(tmp_path)
    assert term.run(*argv) == 2
    assert USAGE in term.err
    assert not term.agentos.exists()


def test_voice_12_the_usage_lists_voice_setup() -> None:
    assert "agentos voice setup" in USAGE


def test_voice_12_declining_the_real_list_over_the_command_downloads_nothing(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path, "n")
    questions: list[str] = []

    def ask_no(question: str) -> str:
        questions.append(question)
        return "n"

    env = replace(term.env(), ask=ask_no)
    assert run_cli(["voice", "setup"], env) == 1
    for shown in ("huggingface.co", "ggml-base.en.bin", "147964211", "alphacephei.com", "41205931"):
        assert shown in questions[0]

"""Voice setup downloads pinned models after a yes, checks their hash and audits each download."""

import asyncio
import hashlib
import stat
from pathlib import Path

import pytest

from agentos.core.audit import Actor
from agentos.core.ids import UserId
from agentos.core.time import Timestamp
from agentos.voice.setup import DownloadError, ModelEntry, ModelResult, SetupError, run_setup
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock

GOOD = b"model bytes"
GOOD_HASH = hashlib.sha256(GOOD).hexdigest()
ENTRY = ModelEntry("models.example.org", "pub/tiny.bin", len(GOOD), "MIT", GOOD_HASH)


class FakeDownloader:
    """Serves bytes by URL; a `None` body writes half and then fails."""

    def __init__(self, bodies: dict[str, bytes | None]) -> None:
        self.bodies = bodies
        self.calls: list[tuple[str, Path]] = []

    async def fetch(self, url: str, dest: Path) -> None:
        self.calls.append((url, dest))
        body = self.bodies[url]
        if body is None:
            dest.write_bytes(b"partial")
            raise DownloadError("the connection dropped")
        dest.write_bytes(body)


class Yes:
    def __init__(self, answer: bool = True) -> None:
        self.answer = answer
        self.questions: list[str] = []

    async def __call__(self, question: str) -> bool:
        self.questions.append(question)
        return self.answer


def url_of(entry: ModelEntry) -> str:
    return f"https://{entry.host}/{entry.path}"


def setup(
    home: Path,
    downloader: FakeDownloader,
    models: list[ModelEntry] | None = None,
    ask: Yes | None = None,
    audit: ListAuditLog | None = None,
) -> list[ModelResult]:
    return asyncio.run(
        run_setup(
            models if models is not None else [ENTRY],
            home,
            downloader,
            ask or Yes(),
            audit or ListAuditLog(),
            FixedClock(Timestamp(1_000)),
            UserId.local(),
        )
    )


def files(home: Path) -> list[str]:
    return sorted(p.name for p in (home / "voice").iterdir())


def test_voice_12_downloads_after_yes_into_private_folder(tmp_path: Path) -> None:
    downloader = FakeDownloader({url_of(ENTRY): GOOD})
    home = tmp_path / "new" / "agentos"
    results = setup(home, downloader)
    assert results == [ModelResult("tiny.bin", "downloaded")]
    assert (home / "voice" / "tiny.bin").read_bytes() == GOOD
    assert files(home) == ["tiny.bin"]
    assert stat.S_IMODE((home / "voice").stat().st_mode) == 0o700
    assert [url for url, _ in downloader.calls] == ["https://models.example.org/pub/tiny.bin"]


def test_voice_12_question_shows_host_file_size_and_license(tmp_path: Path) -> None:
    ask = Yes()
    setup(tmp_path, FakeDownloader({url_of(ENTRY): GOOD}), ask=ask)
    assert len(ask.questions) == 1
    for shown in ("models.example.org", "pub/tiny.bin", "11 bytes", "MIT"):
        assert shown in ask.questions[0]


def test_voice_12_no_downloads_nothing(tmp_path: Path) -> None:
    downloader = FakeDownloader({url_of(ENTRY): GOOD})
    results = setup(tmp_path, downloader, ask=Yes(False))
    assert results == [ModelResult("tiny.bin", "declined")]
    assert downloader.calls == []
    assert not (tmp_path / "voice" / "tiny.bin").exists()


def test_voice_12_downloads_to_a_temporary_name_first(tmp_path: Path) -> None:
    downloader = FakeDownloader({url_of(ENTRY): GOOD})
    setup(tmp_path, downloader)
    dest = downloader.calls[0][1]
    assert dest.parent == tmp_path / "voice"
    assert dest.name != "tiny.bin"


def test_voice_12_hash_mismatch_deletes_file(tmp_path: Path) -> None:
    audit = ListAuditLog()
    results = setup(tmp_path, FakeDownloader({url_of(ENTRY): b"tampered!!!"}), audit=audit)
    assert results == [ModelResult("tiny.bin", "hash_mismatch")]
    assert files(tmp_path) == []
    assert [e.outcome for e in audit.events] == ["error"]


def test_voice_12_interrupted_download_deletes_partial_file(tmp_path: Path) -> None:
    results = setup(tmp_path, FakeDownloader({url_of(ENTRY): None}))
    assert results == [ModelResult("tiny.bin", "failed")]
    assert files(tmp_path) == []


def test_voice_12_wrong_file_already_present_counts_as_missing(tmp_path: Path) -> None:
    (tmp_path / "voice").mkdir()
    (tmp_path / "voice" / "tiny.bin").write_bytes(b"old and wrong")
    ask = Yes()
    setup(tmp_path, FakeDownloader({url_of(ENTRY): GOOD}), ask=ask)
    assert len(ask.questions) == 1
    assert (tmp_path / "voice" / "tiny.bin").read_bytes() == GOOD


def test_voice_12_failed_download_leaves_an_existing_file_alone(tmp_path: Path) -> None:
    (tmp_path / "voice").mkdir()
    (tmp_path / "voice" / "tiny.bin").write_bytes(b"old and wrong")
    setup(tmp_path, FakeDownloader({url_of(ENTRY): b"tampered!!!"}))
    assert files(tmp_path) == ["tiny.bin"]
    assert (tmp_path / "voice" / "tiny.bin").read_bytes() == b"old and wrong"


def test_voice_12_second_run_with_good_files_asks_and_downloads_nothing(
    tmp_path: Path,
) -> None:
    audit = ListAuditLog()
    setup(tmp_path, FakeDownloader({url_of(ENTRY): GOOD}), audit=audit)
    downloader = FakeDownloader({})
    ask = Yes()
    assert setup(tmp_path, downloader, ask=ask, audit=audit) == []
    assert ask.questions == []
    assert downloader.calls == []
    assert len(audit.events) == 1  # only the first run's download


def test_voice_12_each_download_is_audited_without_anything_secret(tmp_path: Path) -> None:
    other = ModelEntry("models.example.org", "pub/other.bin", 5, "Apache-2.0", "0" * 64)
    audit = ListAuditLog()
    downloader = FakeDownloader({url_of(ENTRY): GOOD, url_of(other): b"wrong"})
    setup(tmp_path, downloader, models=[ENTRY, other], audit=audit)
    good, bad = audit.events
    assert (good.user, good.actor) == (UserId.local(), Actor("user", "voice_setup"))
    assert (good.kind, good.outcome, good.at) == ("voice_model_download", "ok", Timestamp(1_000))
    assert good.detail == {
        "host": "models.example.org",
        "file": "pub/tiny.bin",
        "sha256": GOOD_HASH,
        "result": "downloaded",
    }
    assert (bad.outcome, bad.detail["result"]) == ("error", "hash_mismatch")


def test_voice_12_one_failure_does_not_stop_the_other_models(tmp_path: Path) -> None:
    other = ModelEntry("models.example.org", "pub/other.bin", 5, "MIT", GOOD_HASH)
    downloader = FakeDownloader({url_of(other): None, url_of(ENTRY): GOOD})
    results = setup(tmp_path, downloader, models=[other, ENTRY])
    assert results == [ModelResult("other.bin", "failed"), ModelResult("tiny.bin", "downloaded")]


@pytest.mark.parametrize(
    ("host", "path"),
    [
        ("models.example.org/evil", "a.bin"),
        ("user@models.example.org", "a.bin"),
        ("models.example.org:8443", "a.bin"),
        ("", "a.bin"),
        ("models.example.org", "../a.bin"),
        ("models.example.org", "/a.bin"),
        ("models.example.org", "a.bin?x=1"),
        ("models.example.org", "dir/"),
        ("models.example.org", "a\nb.bin"),
    ],
)
def test_voice_12_model_entry_must_be_a_plain_https_host_and_file(host: str, path: str) -> None:
    with pytest.raises(SetupError):
        ModelEntry(host, path, 1, "MIT", GOOD_HASH)


def test_voice_12_model_entry_hash_must_be_sha256_hex() -> None:
    with pytest.raises(SetupError):
        ModelEntry("models.example.org", "a.bin", 1, "MIT", "abc")

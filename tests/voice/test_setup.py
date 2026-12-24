"""Voice setup downloads pinned models after a yes, checks their hash and audits each download."""

import asyncio
import hashlib
import io
import stat
import zipfile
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


# Zip models: unpacked only after the hash matches, and never outside the model folder


def make_zip(entries: dict[str, bytes], symlinks: dict[str, str] | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, body in entries.items():
            archive.writestr(name, body)
        for name, target in (symlinks or {}).items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (0o120777 << 16) | 0x20
            archive.writestr(info, target)
    return buffer.getvalue()


def zip_entry(body: bytes) -> ModelEntry:
    return ModelEntry(
        "models.example.org",
        "pub/small-0.1.zip",
        len(body),
        "Apache-2.0",
        hashlib.sha256(body).hexdigest(),
        unpack=True,
    )


GOOD_ZIP = make_zip({"small-0.1/am/final.mdl": b"net", "small-0.1/conf/model.conf": b"c"})


def test_voice_12_a_good_zip_is_kept_and_unpacked_into_a_private_folder(tmp_path: Path) -> None:
    entry = zip_entry(GOOD_ZIP)
    audit = ListAuditLog()
    results = setup(
        tmp_path, FakeDownloader({url_of(entry): GOOD_ZIP}), models=[entry], audit=audit
    )
    assert results == [ModelResult("small-0.1.zip", "downloaded")]
    folder = tmp_path / "voice" / "small-0.1"
    assert (folder / "am" / "final.mdl").read_bytes() == b"net"
    assert (folder / "conf" / "model.conf").read_bytes() == b"c"
    assert files(tmp_path) == ["small-0.1", "small-0.1.zip"]
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE((folder / "am").stat().st_mode) == 0o700
    kinds = [(e.kind, e.outcome, e.detail["result"]) for e in audit.events]
    assert kinds == [
        ("voice_model_download", "ok", "downloaded"),
        ("voice_model_unpack", "ok", "unpacked"),
    ]
    assert audit.events[1].detail["file"] == "pub/small-0.1.zip"
    assert audit.events[1].detail["sha256"] == entry.sha256
    assert "net" not in str(audit.events[1].detail)


def test_voice_12_a_zip_that_is_not_the_pinned_one_is_never_unpacked(tmp_path: Path) -> None:
    entry = zip_entry(GOOD_ZIP)
    other = make_zip({"small-0.1/x": b"evil"})
    results = setup(tmp_path, FakeDownloader({url_of(entry): other}), models=[entry])
    assert results == [ModelResult("small-0.1.zip", "hash_mismatch")]
    assert files(tmp_path) == []


def test_voice_12_second_run_with_the_zip_and_folder_present_does_nothing(tmp_path: Path) -> None:
    entry = zip_entry(GOOD_ZIP)
    setup(tmp_path, FakeDownloader({url_of(entry): GOOD_ZIP}), models=[entry])
    downloader = FakeDownloader({})
    ask = Yes()
    audit = ListAuditLog()
    assert setup(tmp_path, downloader, models=[entry], ask=ask, audit=audit) == []
    assert (ask.questions, downloader.calls, audit.events) == ([], [], [])


def test_voice_12_a_missing_folder_is_unpacked_again_from_the_kept_zip(tmp_path: Path) -> None:
    entry = zip_entry(GOOD_ZIP)
    (tmp_path / "voice").mkdir()
    (tmp_path / "voice" / "small-0.1.zip").write_bytes(GOOD_ZIP)
    downloader = FakeDownloader({})
    ask = Yes()
    audit = ListAuditLog()
    results = setup(tmp_path, downloader, models=[entry], ask=ask, audit=audit)
    assert results == [ModelResult("small-0.1.zip", "downloaded")]
    assert (tmp_path / "voice" / "small-0.1" / "am" / "final.mdl").read_bytes() == b"net"
    assert (downloader.calls, ask.questions) == ([], [])
    assert [e.kind for e in audit.events] == ["voice_model_unpack"]


@pytest.mark.parametrize(
    ("entries", "symlinks"),
    [
        ({"/etc/evil": b"x"}, None),
        ({"small-0.1/../../evil": b"x"}, None),
        ({"../evil": b"x"}, None),
        ({"small-0.1/a/../../../evil": b"x"}, None),
        ({"small-0.1\\..\\evil": b"x"}, None),
        ({"small-0.1/ok": b"fine"}, {"small-0.1/link": "/etc"}),
    ],
)
def test_voice_12_an_unsafe_zip_entry_fails_the_unpack_and_leaves_no_folder(
    tmp_path: Path, entries: dict[str, bytes], symlinks: dict[str, str] | None
) -> None:
    body = make_zip(entries, symlinks)
    entry = zip_entry(body)
    audit = ListAuditLog()
    results = setup(tmp_path, FakeDownloader({url_of(entry): body}), models=[entry], audit=audit)
    assert results == [ModelResult("small-0.1.zip", "unpack_failed")]
    assert files(tmp_path) == ["small-0.1.zip"]
    assert not (tmp_path / "evil").exists()
    assert not (tmp_path.parent / "evil").exists()
    assert audit.events[-1].kind == "voice_model_unpack"
    assert (audit.events[-1].outcome, audit.events[-1].detail["result"]) == (
        "error",
        "unpack_failed",
    )


def test_voice_12_a_zip_that_is_not_a_zip_fails_the_unpack(tmp_path: Path) -> None:
    entry = zip_entry(b"not a zip at all")
    results = setup(tmp_path, FakeDownloader({url_of(entry): b"not a zip at all"}), models=[entry])
    assert results == [ModelResult("small-0.1.zip", "unpack_failed")]
    assert files(tmp_path) == ["small-0.1.zip"]


def test_voice_12_a_zip_without_the_top_folder_is_unpacked_as_it_is(tmp_path: Path) -> None:
    body = make_zip({"am/final.mdl": b"net"})
    entry = zip_entry(body)
    setup(tmp_path, FakeDownloader({url_of(entry): body}), models=[entry])
    assert (tmp_path / "voice" / "small-0.1" / "am" / "final.mdl").read_bytes() == b"net"


def test_voice_12_only_a_zip_entry_may_ask_to_be_unpacked() -> None:
    with pytest.raises(SetupError):
        ModelEntry("models.example.org", "pub/tiny.bin", 1, "MIT", GOOD_HASH, unpack=True)


@pytest.mark.parametrize("host", ["us.aws.cdn.hf.co", "a-b.example.org"])
def test_voice_12_a_redirect_host_is_a_plain_host(host: str) -> None:
    assert ModelEntry("h.example", "a.bin", 1, "MIT", GOOD_HASH, redirect_host=host)


@pytest.mark.parametrize("host", ["", "x.org/evil", "x.org:8443", "u@x.org"])
def test_voice_12_a_redirect_host_with_more_than_a_host_is_refused(host: str) -> None:
    with pytest.raises(SetupError):
        ModelEntry("h.example", "a.bin", 1, "MIT", GOOD_HASH, redirect_host=host)


def make_zip_with_folders() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("small-0.1/", b"")
        archive.writestr("small-0.1/empty/", b"")
        archive.writestr("small-0.1/deep/er/", b"")
        archive.writestr("small-0.1/a/b/one", b"1")
        archive.writestr("small-0.1/a/b/two", b"2")
    return buffer.getvalue()


def test_voice_12_folder_entries_and_nested_files_are_unpacked_privately(tmp_path: Path) -> None:
    body = make_zip_with_folders()
    entry = zip_entry(body)
    results = setup(tmp_path, FakeDownloader({url_of(entry): body}), models=[entry])
    assert results == [ModelResult("small-0.1.zip", "downloaded")]
    folder = tmp_path / "voice" / "small-0.1"
    assert (folder / "a" / "b" / "one").read_bytes() == b"1"
    assert (folder / "a" / "b" / "two").read_bytes() == b"2"
    assert (folder / "deep" / "er").is_dir()
    assert stat.S_IMODE((folder / "empty").stat().st_mode) == 0o700
    assert stat.S_IMODE((folder / "a" / "b").stat().st_mode) == 0o700


def test_voice_12_a_stale_temporary_folder_does_not_stop_the_unpack(tmp_path: Path) -> None:
    entry = zip_entry(GOOD_ZIP)
    stale = tmp_path / "voice" / ".small-0.1.unpack"
    stale.mkdir(parents=True)
    (stale / "junk").write_bytes(b"old")
    setup(tmp_path, FakeDownloader({url_of(entry): GOOD_ZIP}), models=[entry])
    assert files(tmp_path) == ["small-0.1", "small-0.1.zip"]
    assert not (tmp_path / "voice" / "small-0.1" / "junk").exists()


def test_voice_12_the_unpack_is_audited_for_the_user(tmp_path: Path) -> None:
    entry = zip_entry(GOOD_ZIP)
    audit = ListAuditLog()
    setup(tmp_path, FakeDownloader({url_of(entry): GOOD_ZIP}), models=[entry], audit=audit)
    assert audit.events[1].user == UserId.local()
    bad = make_zip({"../x": b"x"})
    other = zip_entry(bad)
    audit = ListAuditLog()
    setup(tmp_path / "b", FakeDownloader({url_of(other): bad}), models=[other], audit=audit)
    assert audit.events[1].user == UserId.local()


def test_voice_12_no_declines_every_missing_model(tmp_path: Path) -> None:
    other = ModelEntry("models.example.org", "pub/other.bin", 5, "MIT", GOOD_HASH)
    results = setup(tmp_path, FakeDownloader({}), models=[ENTRY, other], ask=Yes(False))
    assert results == [ModelResult("tiny.bin", "declined"), ModelResult("other.bin", "declined")]


def test_voice_12_a_failed_first_model_does_not_stop_a_zip_after_it(tmp_path: Path) -> None:
    entry = zip_entry(GOOD_ZIP)
    downloader = FakeDownloader({url_of(ENTRY): None, url_of(entry): GOOD_ZIP})
    results = setup(tmp_path, downloader, models=[ENTRY, entry])
    assert results == [
        ModelResult("tiny.bin", "failed"),
        ModelResult("small-0.1.zip", "downloaded"),
    ]

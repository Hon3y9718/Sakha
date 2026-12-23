"""Acceptance tests for fetching skills (docs/PLAN.md, CHAT 13 transport rules, 14, 16, 17)."""

import asyncio
import gzip
import io
import logging
import tarfile
import uuid
import zipfile
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import httpx
import pytest

from agentos.core.audit import AuditEvent
from agentos.core.ids import TaskId, UserId
from agentos.core.time import Timestamp
from agentos.skills.checks import content_hash
from agentos.skills.fetch import (
    MAX_DOWNLOAD,
    FetchedSkill,
    FetchError,
    HostNotApproved,
    fetch_skill,
)
from agentos.skills.sources import Source, hosts_to_contact, parse_source

FIXTURES = Path(__file__).parent.parent / "fixtures" / "skills"
SKILL_MD = "---\nname: report\ndescription: Write the weekly report.\n---\nDo the thing.\n"
GITHUB_SHA = "6dcb09b5b57875f334f61aebed695e2e4193db5e"
GITLAB_SHA = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"


class FixedClock:
    def now(self) -> Timestamp:
        return Timestamp(1_766_000_000_000)


def tar_gz(
    files: dict[str, bytes | None], top: str = "", executable: tuple[str, ...] = ()
) -> bytes:
    """A .tar.gz; a value of None makes a symlink, a name ending in / a folder."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        if top:
            folder = tarfile.TarInfo(top.rstrip("/"))
            folder.type = tarfile.DIRTYPE
            archive.addfile(folder)
        for name, data in files.items():
            info = tarfile.TarInfo(top + name)
            if data is None:
                info.type = tarfile.SYMTYPE
                info.linkname = "/etc/passwd"
                archive.addfile(info)
            elif name.endswith("/"):
                info.type = tarfile.DIRTYPE
                archive.addfile(info)
            else:
                info.size = len(data)
                info.mode = 0o001 if name in executable else 0o644
                archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def zip_bytes(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


class Server:
    """A fake internet: answers by host and path, and keeps every request it saw."""

    def __init__(self, routes: dict[str, Callable[[httpx.Request], httpx.Response]]) -> None:
        self.routes = routes
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        route = self.routes.get(f"{request.url.host}{request.url.path}")
        return route(request) if route else httpx.Response(404)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)

    @property
    def urls(self) -> list[str]:
        return [str(request.url) for request in self.requests]


def reply(body: bytes | str, status: int = 200) -> Callable[[httpx.Request], httpx.Response]:
    return lambda _request: httpx.Response(status, content=body)


def redirect(to: str) -> Callable[[httpx.Request], httpx.Response]:
    return lambda _request: httpx.Response(302, headers={"location": to})


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


def repo_archive(files: dict[str, bytes | None] | None = None) -> bytes:
    default: dict[str, bytes | None] = {
        "SKILL.md": SKILL_MD.replace("report", "skills").encode(),
        "report/": b"",
        "report/SKILL.md": SKILL_MD.encode(),
    }
    return tar_gz(files or default, top="skills-6dcb09b/")


class ListAudit:
    """An audit log kept in memory."""

    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    def append(self, event: AuditEvent) -> None:
        self.events.append(event)

    def for_task(self, task: TaskId) -> list[AuditEvent]:
        return [event for event in self.events if event.task == task]

    def without_task(self) -> list[AuditEvent]:
        return [event for event in self.events if event.task is None]


class Run:
    """Everything a download needs; `go` runs it and keeps the audit log for checks."""

    def __init__(self, server: Server) -> None:
        self.audit = ListAudit()
        self.server = server

    def go(
        self,
        address: str,
        extra_hosts: tuple[str, ...] = (),
        timeout: float = 30.0,
    ) -> FetchedSkill:
        source: Source = parse_source(address)
        return asyncio.run(
            fetch_skill(
                source,
                approved_hosts={*hosts_to_contact(source), *extra_hosts},
                transport=self.server.transport,
                audit=self.audit,
                clock=FixedClock(),
                user=UserId.local(),
                timeout=timeout,
            )
        )

    @property
    def events(self) -> list[AuditEvent]:
        return self.audit.events


def github_server(archive: bytes | None = None, sha: str = GITHUB_SHA) -> Server:
    commit = fixture("github_commit.json").replace(GITHUB_SHA, sha)
    return Server(
        {
            "api.github.com/repos/acme/skills/commits/HEAD": reply(commit),
            "api.github.com/repos/acme/skills/commits/v1": reply(commit),
            f"codeload.github.com/acme/skills/tar.gz/{sha}": reply(archive or repo_archive()),
        }
    )


def test_chat_14_default_branch_becomes_a_full_commit_before_download() -> None:
    server = github_server()
    result = Run(server).go("https://github.com/acme/skills")
    assert result.commit == GITHUB_SHA
    assert server.urls == [
        "https://api.github.com/repos/acme/skills/commits/HEAD",
        f"https://codeload.github.com/acme/skills/tar.gz/{GITHUB_SHA}",
    ]
    assert result.checked.skill.name == "skills"


def test_chat_14_branch_or_tag_archive_is_fetched_by_the_exact_commit() -> None:
    server = github_server()
    result = Run(server).go("https://github.com/acme/skills/tree/v1/report")
    assert "commits/v1" in server.urls[0]
    assert server.urls[1].endswith(f"/tar.gz/{GITHUB_SHA}")
    assert result.commit == GITHUB_SHA
    assert result.checked.skill.name == "report"


def test_chat_14_folder_of_a_repository_is_the_skill() -> None:
    archive = tar_gz(
        {
            "README.md": b"hello",
            "pack/": b"",
            "pack/tools/": b"",
            "pack/tools/report/": b"",
            "pack/tools/report/SKILL.md": SKILL_MD.encode(),
            "pack/tools/report/run.py": b"print(1)\n",
            "pack/tools/other/SKILL.md": b"not this one",
        },
        top="skills-6dcb09b/",
    )
    result = Run(github_server(archive)).go(
        "https://github.com/acme/skills/tree/v1/pack/tools/report"
    )
    assert [file.path for file in result.checked.files] == ["SKILL.md", "run.py"]
    assert result.checked.skill.name == "report"


def test_chat_14_a_whole_repository_is_the_skill_named_after_it() -> None:
    text = SKILL_MD.replace("report", "skills")
    archive = tar_gz({"SKILL.md": text.encode()}, top="skills-6dcb09b/")
    result = Run(github_server(archive)).go("https://github.com/acme/skills")
    assert result.checked.skill.name == "skills"
    assert result.checked.hash == content_hash([("SKILL.md", text.encode())])


@pytest.mark.parametrize("bad", ["main", "6dcb09b", "G" * 40, GITHUB_SHA + "0", ""])
def test_chat_14_an_answer_that_is_not_a_full_commit_id_stops_before_download(bad: str) -> None:
    server = github_server(sha=GITHUB_SHA)
    server.routes["api.github.com/repos/acme/skills/commits/HEAD"] = reply(
        fixture("github_commit.json").replace(GITHUB_SHA, bad)
    )
    with pytest.raises(FetchError, match="commit"):
        Run(server).go("https://github.com/acme/skills")
    assert len(server.requests) == 1


def test_chat_14_gitlab_finds_the_default_branch_then_the_commit_then_the_archive() -> None:
    project = "acme%2Fskills"
    server = Server(
        {
            "gitlab.com/api/v4/projects/acme/skills": reply(fixture("gitlab_project.json")),
            "gitlab.com/api/v4/projects/acme/skills/repository/commits/trunk": reply(
                fixture("gitlab_commit.json")
            ),
            "gitlab.com/api/v4/projects/acme/skills/repository/archive.tar.gz": reply(
                tar_gz({"SKILL.md": SKILL_MD.replace("report", "skills").encode()}, "skills-x/")
            ),
        }
    )
    result = Run(server).go("https://gitlab.com/acme/skills")
    assert result.commit == GITLAB_SHA
    assert project in server.urls[0]
    assert server.urls[1].endswith("/repository/commits/trunk")
    assert server.requests[2].url.params["sha"] == GITLAB_SHA
    assert project in str(server.requests[2].url)
    assert {request.url.host for request in server.requests} == {"gitlab.com"}


def test_chat_14_web_sources_have_no_commit_and_pin_the_content_hash() -> None:
    server = Server(
        {"example.org/dl/report.zip": reply(zip_bytes({"SKILL.md": SKILL_MD.encode()}))}
    )
    result = Run(server).go("https://example.org/dl/report.zip")
    assert result.commit is None
    assert result.checked.hash == content_hash([("SKILL.md", SKILL_MD.encode())])


def test_chat_16_web_tar_gz_and_single_skill_file() -> None:
    server = Server(
        {
            "example.org/dl/report.tar.gz": reply(tar_gz({"SKILL.md": SKILL_MD.encode()})),
            "example.org/x/dl/report/SKILL.md": reply(SKILL_MD),
        }
    )
    run = Run(server)
    for address in (
        "https://example.org/dl/report.tar.gz",
        "https://example.org/x/dl/report/SKILL.md",
    ):
        result = run.go(address)
        assert result.checked.skill.name == "report"
        assert [file.path for file in result.checked.files] == ["SKILL.md"]
        assert not result.checked.files[0].script


def test_chat_16_executable_files_in_an_archive_are_marked_as_scripts() -> None:
    files: dict[str, bytes | None] = {"SKILL.md": SKILL_MD.encode(), "run": b"x", "data": b"x"}
    server = Server({"example.org/report.tar.gz": reply(tar_gz(files, executable=("run",)))})
    result = Run(server).go("https://example.org/report.tar.gz")
    assert {file.path: file.script for file in result.checked.files} == {
        "SKILL.md": False,
        "data": False,
        "run": True,
    }


def test_chat_16_a_zip_is_unpacked_without_leaving_files_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    server = Server({"example.org/report.zip": reply(zip_bytes({"SKILL.md": SKILL_MD.encode()}))})
    Run(server).go("https://example.org/report.zip")
    assert list(tmp_path.iterdir()) == []


def test_chat_16_a_skill_file_without_a_folder_name_cannot_be_named() -> None:
    server = Server({"example.org/SKILL.md": reply(SKILL_MD)})
    with pytest.raises(FetchError, match="name"):
        Run(server).go("https://example.org/SKILL.md")


@pytest.mark.parametrize(
    "files",
    [
        {"SKILL.md": SKILL_MD.encode(), "big.bin": b"\0" * (2 * 1024 * 1024)},
        {"SKILL.md": SKILL_MD.encode(), "link": None},
        {"SKILL.md": SKILL_MD.encode(), "../escape.txt": b"x"},
        {"README.md": b"no skill file"},
    ],
    ids=["bomb", "symlink", "escape", "no-skill-md"],
)
def test_chat_16_a_bad_tar_gz_is_refused_by_the_install_check(
    files: dict[str, bytes | None],
) -> None:
    server = Server({"example.org/report.tar.gz": reply(tar_gz(files))})
    with pytest.raises(FetchError):
        Run(server).go("https://example.org/report.tar.gz")


def test_chat_16_a_zip_bomb_stops_at_the_cap() -> None:
    bomb = zip_bytes({"SKILL.md": SKILL_MD.encode(), "big.bin": b"\0" * (50 * 1024 * 1024)})
    assert len(bomb) < MAX_DOWNLOAD
    server = Server({"example.org/report.zip": reply(bomb)})
    with pytest.raises(FetchError, match="1 MiB"):
        Run(server).go("https://example.org/report.zip")


def test_chat_16_a_tar_gz_that_expands_without_end_stops_while_reading() -> None:
    # Everything outside the chosen folder is skipped, yet skipping must still be bounded.
    archive = tar_gz({"junk.bin": b"\0" * (200 * 1024 * 1024), "SKILL.md": SKILL_MD.encode()}, "s/")
    assert len(archive) < MAX_DOWNLOAD
    server = github_server(archive)
    with pytest.raises(FetchError, match="expands"):
        Run(server).go("https://github.com/acme/skills/tree/v1/report")


def test_chat_16_something_that_is_not_an_archive_is_refused() -> None:
    server = Server({"example.org/report.zip": reply(b"<html>not a zip</html>")})
    with pytest.raises(FetchError):
        Run(server).go("https://example.org/report.zip")
    gz = gzip.compress(b"plain text, not a tar")
    server = Server({"example.org/report.tar.gz": reply(gz)})
    with pytest.raises(FetchError):
        Run(server).go("https://example.org/report.tar.gz")


def test_chat_13_a_redirect_to_another_host_stops_and_names_it() -> None:
    server = Server({"example.org/report.zip": redirect("https://cdn.example.net/report.zip")})
    with pytest.raises(HostNotApproved) as stopped:
        Run(server).go("https://example.org/report.zip")
    assert stopped.value.host == "cdn.example.net"
    assert server.urls == ["https://example.org/report.zip"]


def test_chat_13_once_the_user_approves_the_new_host_the_redirect_is_followed() -> None:
    server = Server(
        {
            "example.org/report.zip": redirect("https://cdn.example.net/x/report.zip"),
            "cdn.example.net/x/report.zip": reply(zip_bytes({"SKILL.md": SKILL_MD.encode()})),
        }
    )
    result = Run(server).go("https://example.org/report.zip", extra_hosts=("cdn.example.net",))
    assert result.checked.skill.name == "report"


def test_chat_13_a_redirect_to_the_same_host_on_port_443_is_followed() -> None:
    server = Server(
        {
            "example.org/report.zip": redirect("https://example.org:443/files/report.zip"),
            "example.org/files/report.zip": reply(zip_bytes({"SKILL.md": SKILL_MD.encode()})),
        }
    )
    assert Run(server).go("https://example.org/report.zip").checked.skill.name == "report"
    assert {request.method for request in server.requests} == {"GET"}


def test_chat_13_a_location_header_on_a_good_answer_is_not_a_redirect() -> None:
    body = zip_bytes({"SKILL.md": SKILL_MD.encode()})

    def ok(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body, headers={"location": "https://evil.test/"})

    server = Server({"example.org/report.zip": ok})
    assert Run(server).go("https://example.org/report.zip").checked.skill.name == "report"
    assert len(server.requests) == 1


def test_chat_13_a_redirect_without_a_place_to_go_is_an_error() -> None:
    server = Server({"example.org/report.zip": reply(b"", 302)})
    with pytest.raises(FetchError, match="302"):
        Run(server).go("https://example.org/report.zip")


def test_chat_13_a_compressed_answer_is_refused() -> None:
    body = gzip.compress(zip_bytes({"SKILL.md": SKILL_MD.encode()}))
    server = Server(
        {
            "example.org/report.zip": lambda _r: httpx.Response(
                200, content=body, headers={"content-encoding": "gzip"}
            )
        }
    )
    with pytest.raises(FetchError, match="compressed"):
        Run(server).go("https://example.org/report.zip")


def test_chat_13_a_relative_redirect_stays_on_the_host() -> None:
    server = Server(
        {
            "example.org/report.zip": redirect("/files/report.zip"),
            "example.org/files/report.zip": reply(zip_bytes({"SKILL.md": SKILL_MD.encode()})),
        }
    )
    assert Run(server).go("https://example.org/report.zip").commit is None


def test_chat_13_at_most_three_redirects() -> None:
    def hop(n: int) -> Callable[[httpx.Request], httpx.Response]:
        return redirect(f"https://example.org/hop{n}.zip")

    ok = reply(zip_bytes({"SKILL.md": SKILL_MD.encode()}))
    routes = {"example.org/report.zip": hop(1), "example.org/hop1.zip": hop(2)}
    three = Server({**routes, "example.org/hop2.zip": hop(3), "example.org/hop3.zip": ok})
    assert Run(three).go("https://example.org/report.zip").checked.skill.name == "report"
    four = Server(
        {**routes, "example.org/hop2.zip": hop(3), "example.org/hop3.zip": hop(4)}
        | {"example.org/hop4.zip": ok}
    )
    with pytest.raises(FetchError, match="redirect"):
        Run(four).go("https://example.org/report.zip")


@pytest.mark.parametrize(
    "target",
    ["http://example.org/a.zip", "https://example.org:8443/a.zip", "https://u:p@example.org/a.zip"],
)
def test_chat_13_a_redirect_must_stay_on_https_port_443_without_credentials(target: str) -> None:
    server = Server({"example.org/report.zip": redirect(target)})
    with pytest.raises(FetchError):
        Run(server).go("https://example.org/report.zip")
    assert len(server.requests) == 1


def test_chat_13_sends_no_credentials_cookies_or_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secret")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    cookie = httpx.Response(302, headers={"location": "/b.zip", "set-cookie": "sid=abc; Path=/"})
    server = Server(
        {
            "example.org/report.zip": lambda _r: cookie,
            "example.org/b.zip": reply(zip_bytes({"SKILL.md": SKILL_MD.encode()})),
        }
    )
    Run(server).go("https://example.org/report.zip")
    assert len(server.requests) == 2
    for request in server.requests:
        names = {name.lower() for name in request.headers}
        assert not names & {"authorization", "cookie", "proxy-authorization"}
        assert "ghp_secret" not in str(request.headers)
        assert request.headers["accept-encoding"] == "identity"
        assert "agentos" in request.headers["user-agent"]


def test_chat_13_a_download_over_five_mib_is_cut_while_reading() -> None:
    chunk = b"x" * 65536
    sent = 0

    async def body() -> AsyncIterator[bytes]:
        nonlocal sent
        for _ in range(200):  # 12.5 MiB on offer
            sent += 1
            yield chunk

    server = Server({"example.org/report.zip": lambda _r: httpx.Response(200, content=body())})
    with pytest.raises(FetchError, match="5 MiB"):
        Run(server).go("https://example.org/report.zip")
    assert sent * len(chunk) < 6 * 1024 * 1024


def test_chat_13_a_download_of_exactly_five_mib_is_not_cut() -> None:
    server = Server({"example.org/report.zip": reply(b"\0" * MAX_DOWNLOAD)})
    with pytest.raises(FetchError, match="cannot read the skill"):
        Run(server).go("https://example.org/report.zip")


def test_chat_13_a_slow_download_is_cut_at_the_time_limit() -> None:
    async def body() -> AsyncIterator[bytes]:
        yield b"x"
        await asyncio.sleep(5)
        yield b"y"

    server = Server({"example.org/report.zip": lambda _r: httpx.Response(200, content=body())})
    with pytest.raises(FetchError, match="seconds"):
        Run(server).go("https://example.org/report.zip", timeout=0.1)


@pytest.mark.parametrize("status", [404, 403, 500])
def test_chat_13_a_failed_status_is_an_error_naming_the_host(status: int) -> None:
    server = Server({"example.org/report.zip": reply(b"nope", status)})
    with pytest.raises(FetchError, match=r"example\.org.*" + str(status)):
        Run(server).go("https://example.org/report.zip")


def test_chat_17_a_download_is_audited_without_its_content() -> None:
    run = Run(github_server())
    result = run.go("https://github.com/acme/skills")
    (event,) = run.events
    assert (event.kind, event.outcome) == ("skill_fetched", "ok")
    assert isinstance(event.id, uuid.UUID)
    assert event.detail["host"] == "github.com"
    assert event.detail["commit"] == GITHUB_SHA
    assert (
        event.detail["size"]
        == result.size
        == len(fixture("github_commit.json")) + len(repo_archive())
    )
    assert event.user == UserId.local()
    assert event.at == FixedClock().now()
    assert (event.actor.kind, event.actor.name) == ("user", "cli")
    assert "Do the thing" not in str(event.detail)


def test_chat_17_failures_and_stops_are_audited_too() -> None:
    run = Run(Server({"example.org/report.zip": reply(b"not a zip")}))
    with pytest.raises(FetchError):
        run.go("https://example.org/report.zip")
    run.server.routes["example.org/report.zip"] = redirect("https://cdn.example.net/a.zip")
    with pytest.raises(HostNotApproved):
        run.go("https://example.org/report.zip")
    first, second = run.events
    assert (first.kind, first.outcome, first.detail["commit"]) == ("skill_fetched", "error", None)
    assert (second.kind, second.outcome) == ("skill_fetched", "denied")
    assert second.detail["host"] == "example.org"


def test_chat_17_every_download_leaves_a_log_record(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="agentos.events"):
        Run(github_server()).go("https://github.com/acme/skills")
    (record,) = [r for r in caplog.records if getattr(r, "event", "") == "skill_fetched"]
    data = vars(record)["data"]
    assert data["host"] == "github.com"
    assert data["commit"] == GITHUB_SHA
    assert data["outcome"] == "ok"
    assert "Do the thing" not in str(data)
    assert record.levelno == logging.INFO


def test_chat_17_a_failed_download_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger="agentos.events"), pytest.raises(FetchError):
        Run(Server({})).go("https://example.org/report.zip")
    (record,) = [r for r in caplog.records if getattr(r, "event", "") == "skill_fetched"]
    assert record.levelno == logging.WARNING
    assert vars(record)["data"]["outcome"] == "error"


def test_chat_17_a_cancelled_download_is_not_recorded_as_a_success() -> None:
    def cancelled(_request: httpx.Request) -> httpx.Response:
        raise asyncio.CancelledError

    run = Run(Server({"example.org/report.zip": cancelled}))
    with pytest.raises(asyncio.CancelledError):
        run.go("https://example.org/report.zip")
    (event,) = run.events
    assert event.outcome == "error"

"""Acceptance tests for installing and updating skills from git and web addresses in the chat
(docs/PLAN.md, CHAT 13 and 15). Every download goes through a fake transport."""

import asyncio
import io
import tarfile
from pathlib import Path

import httpx
import pytest
from textual.screen import ModalScreen

from agentos.cli.confirm import ConfirmScreen
from agentos.cli.skillscreen import SkillReviewScreen
from agentos.skills.fetch import FetchedSkill, FetchError, HostNotApproved
from agentos.skills.hostask import fetch_approved, update_header
from agentos.skills.lock import read_lock
from agentos.skills.sources import parse_source
from tests.cli.test_app_skills import CONFIG, answer, command, on_screen
from tests.support.chat import Chat, drive, until

OLD = "1" * 40
NEW = "2" * 40
ADDRESS = "https://github.com/acme/skills/tree/main/report"
WEB = "https://skills.example.org/report/SKILL.md"
MIRROR = "mirror.example.net"


def skill_text(body: str) -> str:
    return f"---\nname: report\ndescription: Does a job.\n---\n{body}"


def archive(body: str) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name in ("skills-abc", "skills-abc/report"):
            folder = tarfile.TarInfo(name)
            folder.type = tarfile.DIRTYPE
            tar.addfile(folder)
        data = skill_text(body).encode()
        info = tarfile.TarInfo("skills-abc/report/SKILL.md")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class Internet:
    """A fake internet: answers by host and path and keeps every request."""

    def __init__(self) -> None:
        self.sha = OLD
        self.body = "Do it.\n"
        self.requests: list[str] = []
        self.redirect_archive_to_mirror = False
        self.hang = False

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        self.requests.append(host)
        if self.hang:
            await asyncio.sleep(60)
        if host == "api.github.com":
            return httpx.Response(200, json={"sha": self.sha})
        if host == "codeload.github.com" and self.redirect_archive_to_mirror:
            return httpx.Response(302, headers={"location": f"https://{MIRROR}{path}"})
        if host in ("codeload.github.com", MIRROR):
            return httpx.Response(200, content=archive(self.body))
        if path.endswith("/SKILL.md"):
            return httpx.Response(200, content=skill_text(self.body).encode())
        return httpx.Response(404)

    def connect(self, chat: Chat) -> None:
        chat.runtime.skill_transport = httpx.MockTransport(self)


async def install(chat: Chat, net: Internet, address: str = ADDRESS) -> None:
    net.connect(chat)
    await command(chat, f"/skills install {address}")
    await answer(chat, ConfirmScreen, "1")
    await answer(chat, SkillReviewScreen, "1")
    await until(lambda: bool(read_lock(chat.home)), chat)


def noticed(chat: Chat, text: str) -> bool:
    return any(text in t for t in chat.texts("notice"))


def test_chat_13_a_refused_address_says_why_before_any_connection(tmp_path: Path) -> None:
    net = Internet()

    async def scenario(chat: Chat) -> None:
        net.connect(chat)
        await command(chat, "/skills install http://example.org/a/SKILL.md")
        await until(lambda: noticed(chat, "https"), chat)
        assert not on_screen(chat, ConfirmScreen)
        assert net.requests == []

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_13_the_hosts_are_named_before_any_connection_and_no_answer_is_no(
    tmp_path: Path,
) -> None:
    net = Internet()

    async def scenario(chat: Chat) -> None:
        net.connect(chat)
        for key in ("escape", "2", "enter"):
            await command(chat, f"/skills install {ADDRESS}")
            shown = await answer(chat, ConfirmScreen, key)
            assert "api.github.com" in shown
            assert "codeload.github.com" in shown
            await chat.pilot.pause(0.2)
            assert not isinstance(chat.app.screen, ModalScreen)
            assert net.requests == []
        assert read_lock(chat.home) == ()

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_13_a_web_address_names_its_own_host_and_the_review_shows_the_hash(
    tmp_path: Path,
) -> None:
    net = Internet()

    async def scenario(chat: Chat) -> None:
        net.connect(chat)
        await command(chat, f"/skills install {WEB}")
        assert "skills.example.org" in await answer(chat, ConfirmScreen, "1")
        review = await answer(chat, SkillReviewScreen, "1")
        await until(lambda: bool(read_lock(chat.home)), chat)
        entry = read_lock(chat.home)[0]
        assert entry.hash in review
        assert (entry.commit, entry.source) == (None, WEB)

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_13_the_review_shows_the_exact_commit_and_only_yes_installs_it(
    tmp_path: Path,
) -> None:
    net = Internet()

    async def scenario(chat: Chat) -> None:
        net.connect(chat)
        await command(chat, f"/skills install {ADDRESS}")
        await answer(chat, ConfirmScreen, "1")
        assert OLD in await answer(chat, SkillReviewScreen, "2")
        await chat.pilot.pause(0.2)
        assert read_lock(chat.home) == ()
        await install(chat, net)
        entry = read_lock(chat.home)[0]
        assert (entry.commit, entry.source) == (OLD, ADDRESS)
        assert (chat.home / "skills" / "report" / "SKILL.md").is_file()

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_13_a_redirect_asks_again_and_hosts_are_never_remembered(tmp_path: Path) -> None:
    net = Internet()
    net.redirect_archive_to_mirror = True

    async def scenario(chat: Chat) -> None:
        net.connect(chat)
        await command(chat, f"/skills install {ADDRESS}")
        await answer(chat, ConfirmScreen, "1")
        assert MIRROR in await answer(chat, ConfirmScreen, "2")
        await chat.pilot.pause(0.2)
        assert MIRROR not in net.requests
        assert read_lock(chat.home) == ()
        await command(chat, f"/skills install {ADDRESS}")
        await answer(chat, ConfirmScreen, "1")
        assert MIRROR in await answer(chat, ConfirmScreen, "1")
        await answer(chat, SkillReviewScreen, "1")
        await until(lambda: bool(read_lock(chat.home)), chat)
        assert read_lock(chat.home)[0].commit == OLD

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_13_escape_cancels_a_download_and_keeps_nothing(tmp_path: Path) -> None:
    net = Internet()
    net.hang = True

    async def scenario(chat: Chat) -> None:
        net.connect(chat)
        await command(chat, f"/skills install {ADDRESS}")
        await answer(chat, ConfirmScreen, "1")
        await until(lambda: net.requests != [], chat)
        await chat.press("escape")
        await until(lambda: not isinstance(chat.app.screen, ModalScreen), chat)
        await until(lambda: noticed(chat, "Nothing"), chat)
        assert read_lock(chat.home) == ()

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_13_a_failed_download_gives_a_notice_and_keeps_nothing(tmp_path: Path) -> None:
    net = Internet()

    async def scenario(chat: Chat) -> None:
        net.connect(chat)
        await command(chat, "/skills install https://skills.example.org/missing/a.zip")
        await answer(chat, ConfirmScreen, "1")
        await until(lambda: noticed(chat, "404"), chat)
        assert read_lock(chat.home) == ()

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_15_a_new_commit_shows_old_and_new_ids_and_the_changed_files(
    tmp_path: Path,
) -> None:
    net = Internet()

    async def scenario(chat: Chat) -> None:
        await install(chat, net)
        net.sha, net.body = NEW, "Do it better.\n"
        await command(chat, "/skills update report")
        assert "api.github.com" in await answer(chat, ConfirmScreen, "1")
        review = await answer(chat, SkillReviewScreen, "2")
        assert OLD in review
        assert NEW in review
        assert "SKILL.md was changed" in review
        await chat.pilot.pause(0.2)
        assert read_lock(chat.home)[0].commit == OLD
        await command(chat, "/skills update report")
        await answer(chat, ConfirmScreen, "1")
        await answer(chat, SkillReviewScreen, "1")
        await until(lambda: read_lock(chat.home)[0].commit == NEW, chat)
        assert "Do it better." in (chat.home / "skills" / "report" / "SKILL.md").read_text()

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_15_the_same_commit_says_up_to_date_and_changes_nothing(tmp_path: Path) -> None:
    net = Internet()

    async def scenario(chat: Chat) -> None:
        await install(chat, net)
        before = read_lock(chat.home)
        await command(chat, "/skills update report")
        await answer(chat, ConfirmScreen, "1")
        await until(lambda: noticed(chat, "up to date"), chat)
        assert not on_screen(chat, SkillReviewScreen)
        assert read_lock(chat.home) == before

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_15_a_web_source_is_up_to_date_with_the_same_hash_and_reviewed_when_changed(
    tmp_path: Path,
) -> None:
    net = Internet()

    async def scenario(chat: Chat) -> None:
        await install(chat, net, WEB)
        await command(chat, "/skills update report")
        await answer(chat, ConfirmScreen, "1")
        await until(lambda: noticed(chat, "up to date"), chat)
        net.body = "Changed.\n"
        await command(chat, "/skills update report")
        await answer(chat, ConfirmScreen, "1")
        assert "SKILL.md was changed" in await answer(chat, SkillReviewScreen, "2")

    drive(tmp_path, scenario, config=CONFIG)


def test_chat_15_nothing_is_fetched_when_the_update_host_question_is_refused(
    tmp_path: Path,
) -> None:
    net = Internet()

    async def scenario(chat: Chat) -> None:
        await install(chat, net)
        seen = len(net.requests)
        await command(chat, "/skills update report")
        await answer(chat, ConfirmScreen, "escape")
        await chat.pilot.pause(0.2)
        assert len(net.requests) == seen

    drive(tmp_path, scenario, config=CONFIG)


class Asker:
    """Answers the host questions in order and remembers what was asked."""

    def __init__(self, *answers: bool) -> None:
        self.answers = list(answers)
        self.asked: list[str] = []

    async def __call__(self, _title: str, question: str) -> bool:
        self.asked.append(question)
        return self.answers.pop(0)


def test_chat_13_no_host_is_contacted_until_the_first_question_is_answered_yes() -> None:
    calls: list[frozenset[str]] = []

    async def fetch(hosts: frozenset[str]) -> FetchedSkill | None:
        calls.append(hosts)
        return None

    asker = Asker(False)
    source = parse_source(ADDRESS)
    assert asyncio.run(fetch_approved(source, asker, fetch)) is None
    assert calls == []
    assert "api.github.com" in asker.asked[0]


def test_chat_13_a_refused_redirect_stops_and_an_approved_one_is_retried_with_that_host() -> None:
    calls: list[frozenset[str]] = []

    async def fetch(hosts: frozenset[str]) -> FetchedSkill | None:
        calls.append(hosts)
        if MIRROR not in hosts:
            raise HostNotApproved(MIRROR)
        return None

    source = parse_source(ADDRESS)
    assert asyncio.run(fetch_approved(source, Asker(True, False), fetch)) is None
    assert len(calls) == 1
    asker = Asker(True, True)
    asyncio.run(fetch_approved(source, asker, fetch))
    assert calls[-1] == {"api.github.com", "codeload.github.com", MIRROR}
    assert MIRROR in asker.asked[1]


def test_chat_13_a_download_that_keeps_moving_to_new_hosts_is_stopped() -> None:
    async def fetch(hosts: frozenset[str]) -> FetchedSkill | None:
        raise HostNotApproved(f"h{len(hosts)}.example.org")

    source = parse_source(ADDRESS)
    asker = Asker(True, True, True, True, True)
    with pytest.raises(FetchError):
        asyncio.run(fetch_approved(source, asker, fetch))
    assert len(asker.asked) == 4  # the hosts, then three redirect hosts, then no more questions


def test_chat_15_the_update_review_starts_with_old_and_new_ids() -> None:
    assert update_header(OLD, NEW, "a", "b").splitlines() == [
        f"Update from commit {OLD} to commit {NEW}"
    ]
    assert update_header(None, None, "a", "b").splitlines() == ["Update from hash a to hash b"]

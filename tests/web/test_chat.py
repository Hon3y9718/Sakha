"""Acceptance tests for the web chat: send, follow, cancel, transcript (WEB 11 to 14)."""

import asyncio
import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote

import httpx
import pytest

from agentos.core.ids import TaskId
from agentos.core.models import ModelError, ModelResponse, ToolCall
from tests.server.harness import HANG, KEY, EventStream, Server, serving
from tests.support.model import Streamed, calls, says
from tests.web.test_app import SCRIPT, Page
from tests.web.test_session import (
    HEADERS,
    OPTIONS,
    Forms,
    form_token,
    paired_browser,
    with_cookie,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@dataclass
class Entry:
    classes: list[str]
    who: str = ""
    body: str = ""
    badges: list[str] = field(default_factory=list[str])


class Transcript(HTMLParser):
    """The entries of a task page (classes, who, text, badges) and where its stream is."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.entries: list[Entry] = []
        self.stream: str | None = None
        self.task: str | None = None
        self._part: str | None = None
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        classes = (values.get("class") or "").split()
        if values.get("id") == "transcript":
            self.stream = values.get("data-stream")
            self.task = values.get("data-task")
        if tag == "div" and "entry" in classes:
            self.entries.append(Entry(classes))
        elif self.entries and tag == "p" and "who" in classes:
            self._part = "who"
        elif self.entries and tag == "pre":
            self._part = "body"
        elif self.entries and tag == "span" and "badge" in classes:
            self._part = "badge"
            self.entries[-1].badges.append("")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("p", "pre", "span"):
            self._part = None

    def handle_data(self, data: str) -> None:
        if self._part is None or not self.entries:
            return
        entry = self.entries[-1]
        match self._part:
            case "badge":
                entry.badges[-1] += data
            case "who":
                entry.who += data
            case _:
                entry.body += data

    def text(self) -> str:
        return " ".join(f"{e.who} {e.body} {' '.join(e.badges)}" for e in self.entries)


class Textareas(HTMLParser):
    """The names of the text boxes on a page."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.names: list[str | None] = []
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "textarea":
            self.names.append(dict(attrs).get("name"))


FORM = {"Content-Type": "application/x-www-form-urlencoded"}


async def post(
    server: Server,
    cookie: str,
    url: str,
    fields: dict[str, str],
    *,
    token_page: str = "/chat",
    headers: dict[str, str] | None = None,
    token: str | None = None,
) -> httpx.Response:
    """Posts a form the way the page does: its own form token, the origin and the cookie."""
    page = await server.request("GET", token_page, headers=with_cookie(cookie))
    sent = token if token is not None else form_token(page, url)
    body = "&".join(f"{k}={quote(v)}" for k, v in {**fields, "form_token": sent}.items())
    return await server.request(
        "POST", url, content=body.encode(), headers={**(headers or with_cookie(cookie)), **FORM}
    )


async def send(server: Server, cookie: str, text: str) -> httpx.Response:
    return await post(server, cookie, "/chat", {"text": text})


def task_id_of(response: httpx.Response) -> str:
    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("/task/")
    return location.removeprefix("/task/")


async def task_page(server: Server, cookie: str, task_id: str) -> httpx.Response:
    return await server.request("GET", f"/task/{task_id}", headers=with_cookie(cookie))


def audited(server: Server, task_id: str, kind: str):
    events = server.runtime.audit.for_task(TaskId.parse(task_id))
    return [e for e in events if e.kind == kind]


def deletion(home: Path) -> tuple[Path, tuple[ModelResponse, ModelResponse]]:
    target = home / "work" / "old.txt"
    target.parent.mkdir()
    target.write_text("x")
    return target, (calls(ToolCall("c1", "delete_file", {"path": str(target)})), says("all done"))


async def waiting_request(server: Server, token: str) -> str:
    for _ in range(500):
        found = (await server.request("GET", "/approvals", token)).json()["approvals"]
        if found:
            return str(found[0]["id"])
        await asyncio.sleep(0.01)
    raise AssertionError("nothing was ever asked")


async def web_stream(
    server: Server, cookie: str, task_id: str, query: str = "", last: str | None = None
) -> EventStream:
    return await server.stream(None, last, f"/task/{task_id}/events{query}", with_cookie(cookie))


async def test_web_11_the_chat_page_has_a_form_that_sends_a_task_and_starts_nothing(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("hi"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        chat = await server.request("GET", "/chat", headers=with_cookie(cookie))
        [send_form] = Forms(chat.text).forms
        assert send_form[0] == "/chat"
        assert str(send_form[1]).lower() == "post"
        assert set(send_form[2]) == {"form_token"}
        assert Textareas(chat.text).names == ["text"]
        assert server.runtime.tasks.recent(server.runtime.user, 10) == []


async def test_web_11_a_task_sent_from_a_browser_starts_with_that_device_as_sender(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("done it"), options=OPTIONS) as server:
        cookie = await paired_browser(server, "my-laptop")
        task_id = task_id_of(await send(server, cookie, "tidy up"))
        assert (await server.ended(server.pair_directly("watcher"), task_id))["status"] == (
            "succeeded"
        )
        [task] = server.runtime.tasks.recent(server.runtime.user, 10)
        assert str(task.id) == task_id
        assert task.input == "tidy up"
        assert task.origin.sender is not None
        assert (task.origin.sender.name, task.origin.sender.kind.value) == ("my-laptop", "device")
        [submitted] = audited(server, task_id, "task_submitted")
        assert (submitted.actor.kind, submitted.actor.name) == ("device", "my-laptop")
        assert submitted.detail == {"channel": "web"}


async def test_web_11_reloading_the_task_page_never_sends_the_task_again(tmp_path: Path) -> None:
    async with serving(tmp_path, says("one"), says("two"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, "only once"))
        for _ in range(3):
            assert (await task_page(server, cookie, task_id)).status_code == 200
        await server.ended(server.pair_directly("watcher"), task_id)
        assert len(server.runtime.tasks.recent(server.runtime.user, 10)) == 1


async def test_web_11_a_forged_or_signed_out_send_starts_nothing(tmp_path: Path) -> None:
    async with serving(tmp_path, says("hi"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        wrong_token = await post(server, cookie, "/chat", {"text": "x"}, token="0" * 64)
        other_site = await post(
            server,
            cookie,
            "/chat",
            {"text": "x"},
            headers={**with_cookie(cookie), "Origin": "http://evil.example"},
        )
        no_session = await server.request(
            "POST",
            "/chat",
            content=b"text=x&form_token=abc",
            headers={**HEADERS, **FORM},
        )
        assert [wrong_token.status_code, other_site.status_code] == [403, 403]
        assert (no_session.status_code, no_session.headers["location"]) == (303, "/")
        assert server.runtime.tasks.recent(server.runtime.user, 10) == []


async def test_web_11_a_blank_task_or_one_with_control_characters_is_refused(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("hi"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        blank = await send(server, cookie, "   ")
        hiding = await send(server, cookie, "do it\u202e now")
        assert (blank.status_code, hiding.status_code) == (400, 400)
        assert server.runtime.tasks.recent(server.runtime.user, 10) == []


async def test_web_11_a_form_over_the_body_limit_starts_nothing(tmp_path: Path) -> None:
    async with serving(tmp_path, says("hi"), max_body=300, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        big = await send(server, cookie, "x" * 1000)
        assert big.status_code >= 400
        assert server.runtime.tasks.recent(server.runtime.user, 10) == []


async def test_web_11_browser_and_api_tasks_share_one_limit_on_running_tasks(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, HANG, HANG, max_running=1, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        api = server.pair_directly("script")
        first = await server.send(api, "from the api")
        busy = await send(server, cookie, "from the browser")
        assert busy.status_code == 503
        assert "busy" in busy.text
        assert [str(t.id) for t in server.runtime.tasks.recent(server.runtime.user, 10)] == [first]
        await server.request("POST", f"/tasks/{first}/cancel", api)
        again = await send(server, cookie, "from the browser")
        assert again.status_code == 303
        await server.request("POST", f"/tasks/{task_id_of(again)}/cancel", api)


async def test_web_14_the_transcript_shows_the_request_the_tools_the_approval_and_the_outcome(
    tmp_path: Path,
) -> None:
    target, script = deletion(tmp_path)
    async with serving(
        tmp_path / "home",
        *script,
        approvals=True,
        allowed=target.parent,
        options=OPTIONS,
    ) as server:
        cookie = await paired_browser(server, "laptop")
        phone = server.pair_directly("my-phone")
        task_id = task_id_of(await send(server, cookie, "clean up the old file"))
        request_id = await waiting_request(server, phone)
        running = Transcript((await task_page(server, cookie, task_id)).text)
        [asked] = [e for e in running.entries if "approval" in e.who.lower()]
        assert str(target) in asked.body
        await server.request(
            "POST",
            f"/approvals/{request_id}",
            phone,
            json={"answer": "approve", "channel": "phone"},
        )
        await server.ended(phone, task_id)
        page = Transcript((await task_page(server, cookie, task_id)).text)
        text = page.text()
        assert "clean up the old file" in text
        assert "delete_file" in text
        assert "my-phone on phone" in text
        assert "approved" in text.lower()
        assert "all done" in text
        assert not target.exists()
        assert ["entry", "tool"] in [e.classes for e in page.entries]
        assert not page.stream


async def test_web_14_a_refused_approval_shows_who_refused_and_what_they_said(
    tmp_path: Path,
) -> None:
    target, script = deletion(tmp_path)
    async with serving(
        tmp_path / "home",
        *script,
        approvals=True,
        allowed=target.parent,
        options=OPTIONS,
    ) as server:
        cookie = await paired_browser(server)
        desk = server.pair_directly("desk")
        task_id = task_id_of(await send(server, cookie, "clean up"))
        request_id = await waiting_request(server, desk)
        await server.request(
            "POST",
            f"/approvals/{request_id}",
            desk,
            json={"answer": "deny", "channel": "desktop", "comment": "keep it please"},
        )
        await server.ended(desk, task_id)
        text = Transcript((await task_page(server, cookie, task_id)).text).text()
        assert "desk on desktop" in text
        assert "keep it please" in text
        assert "denied" in text.lower()
        assert target.exists()


async def test_web_14_the_transcript_is_the_redacted_record_and_never_shows_a_key(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("noted"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, f"my key is {KEY}"))
        await server.ended(server.pair_directly("watcher"), task_id)
        page = (await task_page(server, cookie, task_id)).text
        assert KEY not in page
        assert "[REDACTED]" in page


async def test_web_8_text_in_a_transcript_is_only_ever_text(tmp_path: Path) -> None:
    hostile = '<script>alert(1)</script><img src=x onerror=y> <a href="http://evil.example">x</a>'
    async with serving(tmp_path, says(hostile), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, hostile))
        await server.ended(server.pair_directly("watcher"), task_id)
        page = (await task_page(server, cookie, task_id)).text
        assert Page(page).problems == []
        assert all(a.startswith("/") and not a.startswith("//") for a in Page(page).addresses)
        assert hostile in Transcript(page).text()


async def test_web_12_a_running_task_page_points_at_its_stream_and_a_finished_one_does_not(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, HANG, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        api = server.pair_directly("script")
        task_id = task_id_of(await send(server, cookie, "wait"))
        running = Transcript((await task_page(server, cookie, task_id)).text)
        assert running.stream
        assert running.stream.startswith(f"/task/{task_id}/events")
        assert Page((await task_page(server, cookie, task_id)).text).problems == []
        await server.request("POST", f"/tasks/{task_id}/cancel", api)
        assert not Transcript((await task_page(server, cookie, task_id)).text).stream


async def test_web_12_a_browser_follows_the_task_live_from_the_same_events(
    tmp_path: Path,
) -> None:
    target, script = deletion(tmp_path)
    async with serving(
        tmp_path / "home",
        *script,
        approvals=True,
        allowed=target.parent,
        options=OPTIONS,
    ) as server:
        cookie = await paired_browser(server)
        phone = server.pair_directly("my-phone")
        task_id = task_id_of(await send(server, cookie, "clean up"))
        stream = await web_stream(server, cookie, task_id, "?after=0")
        assert stream.status == 200
        assert stream.headers["content-type"].startswith("text/event-stream")
        request_id = await waiting_request(server, phone)
        await server.request(
            "POST",
            f"/approvals/{request_id}",
            phone,
            json={"answer": "approve", "channel": "phone"},
        )
        seen: list[str] = []
        while not seen or seen[-1] != "task_finished":
            seen.append(str((await stream.next_event())["event"]))
        assert seen[0] == "task_started"
        order = [k for k in seen if k in ("approval_asked", "approval_answered", "tool_finished")]
        assert order == ["approval_asked", "approval_answered", "tool_finished"]
        assert "tool_started" in seen
        assert "model_text" in seen
        await stream.close()


async def test_web_12_a_dropped_stream_resumes_after_the_last_event_it_got(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("all done"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, "go"))
        await server.ended(server.pair_directly("watcher"), task_id)
        first = await web_stream(server, cookie, task_id, "?after=0")
        started = await first.next_event()
        await first.close()
        resumed = await web_stream(server, cookie, task_id, "?after=0", last=str(started["id"]))
        assert [(await resumed.next_event())["event"] for _ in range(2)] == [
            "model_text",
            "task_finished",
        ]
        await resumed.close()


async def test_web_12_a_stream_that_cannot_resume_is_told_to_reload_the_transcript(
    tmp_path: Path,
) -> None:
    options = {**OPTIONS, "event_buffer": 2}
    async with serving(tmp_path, says("all done"), options=options) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, "go"))
        await server.ended(server.pair_directly("watcher"), task_id)
        stream = await web_stream(server, cookie, task_id, "?after=0")
        assert (await stream.next_event())["event"] == "reload"
        await stream.close()


async def test_web_12_the_stream_closes_when_the_device_is_revoked(tmp_path: Path) -> None:
    async with serving(tmp_path, HANG, options=OPTIONS) as server:
        cookie = await paired_browser(server, "laptop")
        api = server.pair_directly("script")
        task_id = task_id_of(await send(server, cookie, "wait"))
        stream = await web_stream(server, cookie, task_id)
        server.devices.revoke("laptop")
        server.ticks.put_nowait(None)
        assert await stream.closed()
        await server.request("POST", f"/tasks/{task_id}/cancel", api)


async def test_web_12_without_a_session_or_for_an_unknown_task_there_is_no_stream(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("hi"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, "go"))
        await server.ended(server.pair_directly("watcher"), task_id)
        signed_out = await server.request("GET", f"/task/{task_id}/events", headers=HEADERS)
        assert (signed_out.status_code, signed_out.headers["location"]) == (303, "/")
        assert (await server.request("GET", f"/task/{task_id}", headers=HEADERS)).status_code == 303
        for unknown in ("not-an-id", str(TaskId.new())):
            page = await task_page(server, cookie, unknown)
            assert page.status_code == 404
            events = await server.request(
                "GET", f"/task/{unknown}/events", headers=with_cookie(cookie)
            )
            assert events.status_code == 404


async def test_web_13_a_running_task_is_cancelled_from_its_page_and_audited_with_the_device(
    tmp_path: Path,
) -> None:
    target, script = deletion(tmp_path)
    async with serving(
        tmp_path / "home",
        *script,
        approvals=True,
        allowed=target.parent,
        options=OPTIONS,
    ) as server:
        cookie = await paired_browser(server, "my-laptop")
        phone = server.pair_directly("my-phone")
        task_id = task_id_of(await send(server, cookie, "clean up"))
        await waiting_request(server, phone)
        assert server.pending is not None
        assert len(server.pending.pending()) == 1
        cancelled = await post(
            server, cookie, f"/task/{task_id}/cancel", {}, token_page=f"/task/{task_id}"
        )
        assert (cancelled.status_code, cancelled.headers["location"]) == (303, f"/task/{task_id}")
        assert (await server.ended(phone, task_id))["status"] == "cancelled"
        assert server.pending.pending() == ()
        assert target.exists()
        [event] = audited(server, task_id, "task_cancelled")
        assert (event.actor.kind, event.actor.name) == ("device", "my-laptop")
        assert event.detail == {"channel": "web"}
        page = Transcript((await task_page(server, cookie, task_id)).text)
        assert "cancelled" in page.text().lower()


async def test_web_13_a_forged_cancel_changes_nothing_and_a_finished_task_has_no_cancel(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, HANG, says("quick"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        api = server.pair_directly("script")
        task_id = task_id_of(await send(server, cookie, "wait"))
        url = f"/task/{task_id}/cancel"
        forged = await post(
            server,
            cookie,
            url,
            {},
            token_page=f"/task/{task_id}",
            headers={**with_cookie(cookie), "Origin": "http://evil.example"},
        )
        wrong = await post(server, cookie, url, {}, token_page=f"/task/{task_id}", token="1" * 64)
        assert (forged.status_code, wrong.status_code) == (403, 403)
        assert (await server.request("GET", f"/tasks/{task_id}", api)).json()["status"] == "running"
        assert audited(server, task_id, "task_cancelled") == []
        got = await server.request("GET", url, headers=with_cookie(cookie))
        assert got.status_code in (404, 405)
        running_page = await task_page(server, cookie, task_id)
        assert url in Forms(running_page.text).actions
        token = form_token(running_page, url)
        await post(server, cookie, url, {}, token_page=f"/task/{task_id}")
        await server.ended(api, task_id)
        assert url not in Forms((await task_page(server, cookie, task_id)).text).actions
        late = await post(server, cookie, url, {}, token=token)
        assert (late.status_code, late.headers["location"]) == (303, f"/task/{task_id}")
        assert len(audited(server, task_id, "task_cancelled")) == 1


def test_web_9_the_script_follows_the_task_with_the_event_stream_and_only_writes_text() -> None:
    source = SCRIPT.read_text()
    assert "new EventSource(" in source
    assert "textContent" in source
    for kind in (
        "model_text",
        "tool_started",
        "tool_finished",
        "approval_asked",
        "approval_answered",
        "task_finished",
        "reload",
    ):
        assert f'"{kind}"' in source


async def test_web_11_a_form_with_no_text_starts_nothing(tmp_path: Path) -> None:
    async with serving(tmp_path, says("hi"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        assert (await post(server, cookie, "/chat", {})).status_code == 400
        assert server.runtime.tasks.recent(server.runtime.user, 10) == []


async def test_web_11_without_a_session_every_chat_page_goes_back_to_the_start(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("hi"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, "go"))
        await server.ended(server.pair_directly("watcher"), task_id)
        for method, url in (
            ("GET", "/chat"),
            ("GET", f"/task/{task_id}"),
            ("GET", f"/task/{task_id}/events"),
            ("POST", f"/task/{task_id}/cancel"),
        ):
            gone = await server.request(method, url, headers=HEADERS)
            assert (gone.status_code, gone.headers["location"]) == (303, "/")


async def test_web_12_the_page_streams_from_the_last_event_it_already_shows(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, HANG, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        api = server.pair_directly("script")
        task_id = task_id_of(await send(server, cookie, "wait"))
        page = Transcript((await task_page(server, cookie, task_id)).text)
        assert page.task == task_id
        assert page.stream == f"/task/{task_id}/events?after=1"
        await server.request("POST", f"/tasks/{task_id}/cancel", api)


async def test_web_12_a_stream_address_that_is_no_number_is_ignored(tmp_path: Path) -> None:
    async with serving(tmp_path, says("done"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, "go"))
        await server.ended(server.pair_directly("watcher"), task_id)
        stream = await web_stream(server, cookie, task_id, "?after=abc")
        server.ticks.put_nowait(None)
        assert (await stream.next()).startswith(":")
        await stream.close()


async def test_web_14_a_refused_failed_and_cancelled_step_is_shown_as_such(
    tmp_path: Path,
) -> None:
    (tmp_path / "work").mkdir()
    async with serving(
        tmp_path / "home",
        calls(ToolCall("c1", "no_such_tool", {"a": 1})),
        says("gave up"),
        calls(ToolCall("c2", "read_file", {"path": str(tmp_path / "work" / "missing.txt")})),
        says("failed read"),
        HANG,
        allowed=tmp_path / "work",
        options=OPTIONS,
    ) as server:
        cookie = await paired_browser(server)
        api = server.pair_directly("script")
        refused_id = task_id_of(await send(server, cookie, "one"))
        await server.ended(api, refused_id)
        refused = Transcript((await task_page(server, cookie, refused_id)).text)
        [rejected] = [e for e in refused.entries if "refused" in e.who]
        assert rejected.badges == ["Refused"]
        assert rejected.body
        failed_id = task_id_of(await send(server, cookie, "two"))
        await server.ended(api, failed_id)
        failed = Transcript((await task_page(server, cookie, failed_id)).text)
        [result] = [e for e in failed.entries if e.who.strip().endswith("result")]
        assert (result.badges, result.classes) == (["Error"], ["entry", "tool"])
        assert result.body
        hung_id = task_id_of(await send(server, cookie, "three"))
        await post(server, cookie, f"/task/{hung_id}/cancel", {}, token_page=f"/task/{hung_id}")
        await server.ended(api, hung_id)
        cancelled = Transcript((await task_page(server, cookie, hung_id)).text)
        assert [e.who for e in cancelled.entries if e.badges == ["Cancelled"]] == [
            "Cancelled by laptop ",
            "AgentOS ",
        ]


async def test_web_12_the_task_page_says_whether_the_task_is_running(tmp_path: Path) -> None:
    async with serving(tmp_path, HANG, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        api = server.pair_directly("script")
        task_id = task_id_of(await send(server, cookie, "wait"))
        assert "Running" in (await task_page(server, cookie, task_id)).text
        await server.request("POST", f"/tasks/{task_id}/cancel", api)
        text = (await task_page(server, cookie, task_id)).text
        assert "Running" not in text
        assert "Cancelled" in text


async def test_web_14_the_whole_transcript_of_an_approved_action_reads_in_order(
    tmp_path: Path,
) -> None:
    target, script = deletion(tmp_path)
    async with serving(
        tmp_path / "home", *script, approvals=True, allowed=target.parent, options=OPTIONS
    ) as server:
        cookie = await paired_browser(server, "laptop")
        phone = server.pair_directly("my-phone")
        task_id = task_id_of(await send(server, cookie, "clean up the old file"))
        request_id = await waiting_request(server, phone)
        body = {"answer": "approve", "channel": "phone"}
        await server.request("POST", f"/approvals/{request_id}", phone, json=body)
        await server.ended(phone, task_id)
        entries = Transcript((await task_page(server, cookie, task_id)).text).entries
        assert [(e.who.strip(), e.badges, "tool" in e.classes) for e in entries] == [
            ("laptop asked", [], False),
            ("Approval needed for delete_file", ["Waiting"], False),
            ("Answered by my-phone on phone", ["approved"], False),
            ("Tool delete_file", [], True),
            ("delete_file result", ["OK"], True),
            ("AgentOS", ["Done"], False),
        ]
        assert entries[0].body.strip() == "clean up the old file"
        assert str(target) in entries[1].body
        assert entries[3].body.strip() == json.dumps({"path": str(target)})
        assert entries[5].body.strip() == "all done"


async def test_web_14_a_refusal_with_a_reason_is_shown_as_denied(tmp_path: Path) -> None:
    target, script = deletion(tmp_path)
    async with serving(
        tmp_path / "home", *script, approvals=True, allowed=target.parent, options=OPTIONS
    ) as server:
        cookie = await paired_browser(server)
        desk = server.pair_directly("desk")
        task_id = task_id_of(await send(server, cookie, "clean up"))
        request_id = await waiting_request(server, desk)
        body = {"answer": "deny", "channel": "desktop", "comment": "keep it"}
        await server.request("POST", f"/approvals/{request_id}", desk, json=body)
        await server.ended(desk, task_id)
        entries = Transcript((await task_page(server, cookie, task_id)).text).entries
        [answer] = [e for e in entries if e.who.startswith("Answered")]
        assert (answer.badges, answer.body.strip()) == (["denied"], "keep it")


async def test_web_14_a_task_that_failed_shows_why(tmp_path: Path) -> None:
    async with serving(
        tmp_path, Streamed(says(""), (), fail=ModelError("auth")), options=OPTIONS
    ) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, "go"))
        await server.ended(server.pair_directly("watcher"), task_id)
        entries = Transcript((await task_page(server, cookie, task_id)).text).entries
        failed = entries[-1]
        assert (failed.who.strip(), failed.badges) == ("AgentOS", ["Failed"])
        assert "auth" in failed.body


async def test_web_14_a_reply_keeps_its_line_breaks_and_hiding_characters_are_still_written_out(
    tmp_path: Path,
) -> None:
    reply = "first line\nsecond\tcolumn \u202eevil"
    async with serving(tmp_path, says(reply), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, "talk"))
        await server.ended(server.pair_directly("watcher"), task_id)
        body = Transcript((await task_page(server, cookie, task_id)).text).entries[-1].body
        assert body == "first line\nsecond\tcolumn \\u{202E}evil"


def test_web_14_the_live_script_keeps_line_breaks_in_entries_too() -> None:
    source = SCRIPT.read_text()
    assert 'layout && (c === "\\n" || c === "\\t"' in source


async def test_web_14_the_transcript_is_a_log_region(tmp_path: Path) -> None:
    async with serving(tmp_path, says("ok"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, "hi"))
        assert 'id="transcript" role="log"' in (await task_page(server, cookie, task_id)).text


async def test_web_14_a_waiting_approval_in_the_running_transcript_links_to_the_approvals(
    tmp_path: Path,
) -> None:
    target, script = deletion(tmp_path)
    async with serving(
        tmp_path / "home", *script, approvals=True, allowed=target.parent, options=OPTIONS
    ) as server:
        cookie = await paired_browser(server)
        phone = server.pair_directly("my-phone")
        task_id = task_id_of(await send(server, cookie, "clean up"))
        await waiting_request(server, phone)
        page = (await task_page(server, cookie, task_id)).text
        [asked] = re.findall(r'<p class="who">Approval needed.*?</div>', page, re.S)
        assert '<a href="/approve">Review in Approvals</a>' in asked


async def test_web_14_a_task_with_no_approval_has_no_approvals_link_in_its_transcript(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, HANG, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, "wait"))
        page = (await task_page(server, cookie, task_id)).text
        assert "Approval needed" not in page
        assert '<template id="review-link">' in page
        await server.request("POST", f"/tasks/{task_id}/cancel", server.pair_directly("script"))


async def test_web_12_a_running_task_page_tells_a_browser_without_script_to_reload(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, HANG, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, "wait"))
        page = (await task_page(server, cookie, task_id)).text
        assert "<noscript>" in page
        assert "Reload to see new steps." in page
        await server.request("POST", f"/tasks/{task_id}/cancel", server.pair_directly("script"))
        assert "<noscript>" not in (await task_page(server, cookie, task_id)).text

"""Acceptance tests for the devices, status and history pages (WEB 19, 20, 21; 23 for revoke)."""

import asyncio
import logging
from datetime import UTC, datetime
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest

from agentos.core.approval import ApprovalRequest
from agentos.core.devices import DeviceKind
from agentos.core.ids import TaskId
from agentos.core.task import Channel, Sender, Task, UserCommand
from agentos.web.guard import WebSettings
from agentos.web.pages import StatusInfo
from tests.server.harness import KEY, T0, Server, serving
from tests.support.logs import capturing, data
from tests.support.model import says
from tests.web.test_session import (
    COOKIE,
    HEADERS,
    form_token,
    paired_browser,
    with_cookie,
)

pytestmark = pytest.mark.anyio

FORM = {"Content-Type": "application/x-www-form-urlencoded"}
STATUS = StatusInfo(
    model="openai:gpt-test",
    folders=("/work/notes",),
    trusted=("git status", "ls"),
    daily_limit=Decimal("1.00"),
)
SETTINGS = {"web": WebSettings("127.0.0.1", 8765), "status": STATUS, "sandbox_works": True}
PAGES = ["/devices", "/status", "/history", "/logs"]
DAY = 86_400_000


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Read(HTMLParser):
    """What a page holds: its text, links, forms with their fields, table rows, and any script."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.text: list[str] = []
        self.links: list[str] = []
        self.forms: list[tuple[str | None, str | None, dict[str | None, str | None]]] = []
        self.rows: list[list[str]] = []
        self.unsafe: list[str] = []
        self._cell: list[str] | None = None
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "a" and values.get("href"):
            self.links.append(values["href"] or "")
        if tag == "form":
            self.forms.append((values.get("action"), values.get("method"), {}))
        if tag in ("input", "select") and self.forms:
            self.forms[-1][2][values.get("name")] = values.get("value")
        if tag == "tr":
            self.rows.append([])
        if tag in ("td", "th"):
            self._cell = []
        if (tag in ("style", "script") and not values.get("src")) or tag == "iframe":
            self.unsafe.append(tag)
        self.unsafe += [name for name in values if name.startswith("on") or name == "style"]

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None:
            self.rows[-1].append("".join(self._cell).strip())
            self._cell = None

    def handle_data(self, data: str) -> None:
        self.text.append(data)
        if self._cell is not None:
            self._cell.append(data)

    @property
    def shown(self) -> str:
        return " ".join(" ".join(self.text).split())

    def table(self) -> dict[str, str]:
        """A two-column table as label to value."""
        return {row[0]: row[1] for row in self.rows if len(row) == 2}


async def get(server: Server, path: str, cookie: str | None) -> httpx.Response:
    headers = with_cookie(cookie) if cookie else HEADERS
    return await server.request("GET", path, headers=headers)


async def post(
    server: Server, path: str, cookie: str, body: str, *, token: str | None = None
) -> httpx.Response:
    if token is None:
        token = form_token(await get(server, "/devices", cookie), "/devices/revoke")
    return await server.request(
        "POST",
        path,
        content=f"{body}&form_token={token}".encode(),
        headers={**with_cookie(cookie), **FORM},
    )


async def revoke_form_token(server: Server, cookie: str, name: str) -> str:
    page = await get(server, f"/devices/revoke?name={name}", cookie)
    return form_token(page, "/devices/revoke")


def put_log(server: Server, at: int, event: str, task: str | None = None, **data: object) -> None:
    record = logging.LogRecord("agentos.test", logging.INFO, __file__, 1, event, None, None)
    record.created = at / 1000
    record.event = event
    record.data = data
    if task:
        record.task_id = task
    assert server.runtime.logs is not None
    server.runtime.logs.handler.emit(record)


def put_task(server: Server, text: str) -> Task:
    task = Task.new(
        server.runtime.user,
        UserCommand(Channel.API, Sender("phone", DeviceKind.DEVICE)),
        text,
        server.clock,
    )
    server.runtime.tasks.insert(task)
    return task


@pytest.mark.parametrize("path", [*PAGES, "/devices/revoke?name=laptop"])
async def test_web_19_a_visitor_without_a_session_is_sent_to_the_pairing_page(
    tmp_path: Path, path: str
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        response = await get(server, path, None)
        assert (response.status_code, response.headers["location"]) == (303, "/")
        assert response.headers["cache-control"] == "no-store"
        gone = await get(server, path, "not-a-real-session")
        assert (gone.status_code, gone.headers["location"]) == (303, "/")


async def test_web_19_a_client_token_in_the_cookie_sees_nothing(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        token = server.pair_directly("bot", DeviceKind.CLIENT)
        response = await get(server, "/devices", token)
        assert response.status_code == 303


async def test_web_19_the_devices_view_lists_every_device_and_marks_this_browser(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server, "laptop")
        server.pair_directly("phone")
        server.pair_directly("script", DeviceKind.CLIENT)
        server.clock.advance(5_000)
        page = Read((await get(server, "/devices", cookie)).text)
        rows = {row[0].split()[0]: row for row in page.rows[1:]}
        assert set(rows) == {"laptop", "phone", "script"}
        assert page.rows[0][:4] == ["Name", "Kind", "Paired", "Last seen"]
        assert "device" in rows["phone"][1]
        assert "client" in rows["script"][1]
        assert "2025-12-17" in rows["phone"][2]
        assert "this browser" in " ".join(rows["laptop"])
        assert all("this browser" not in " ".join(rows[n]) for n in ("phone", "script"))
        assert rows["phone"][3] == "never"
        assert "2025-12-17" in rows["laptop"][3]


async def test_web_19_the_browser_has_no_way_to_make_a_pairing_code(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        page = Read((await get(server, "/devices", cookie)).text)
        assert {action for action, _, _ in page.forms} <= {"/devices/revoke"}
        token = form_token(await get(server, "/signout", cookie), "/signout")
        for path in ("/devices", "/devices/add", "/pairing", "/devices/code"):
            made = await post(server, path, cookie, "name=new&kind=device", token=token)
            assert made.status_code in (404, 405)
        assert server.devices.redeem_code("anything") is None


async def test_web_19_revoke_asks_first_and_a_get_changes_nothing(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        server.pair_directly("phone")
        page = Read((await get(server, "/devices", cookie)).text)
        revoke = [f for f in page.forms if f[0] == "/devices/revoke" and "phone" in f[2].values()]
        assert [method for _, method, _ in revoke] == ["get"]
        confirm = await get(server, "/devices/revoke?name=phone", cookie)
        assert "phone" in Read(confirm.text).shown
        [(action, method, fields)] = Read(confirm.text).forms
        assert (action, method) == ("/devices/revoke", "post")
        assert fields["name"] == "phone"
        assert {d.name for d in server.devices.list_devices()} == {"laptop", "phone"}
        assert not [e for e in server.runtime.audit.without_task() if e.kind == "device_revoked"]


async def test_web_19_a_confirmed_revoke_ends_that_device_and_is_audited(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server, "laptop")
        phone = server.pair_directly("phone")
        token = await revoke_form_token(server, cookie, "phone")
        done = await post(server, "/devices/revoke", cookie, "name=phone", token=token)
        assert (done.status_code, done.headers["location"]) == (303, "/devices")
        assert server.devices.lookup(phone) is None
        assert [d.name for d in server.devices.list_devices()] == ["laptop"]
        still = await get(server, "/devices", cookie)
        assert still.status_code == 200
        [event] = [e for e in server.runtime.audit.without_task() if e.kind == "device_revoked"]
        assert (event.actor.name, event.actor.kind, event.outcome) == ("laptop", "device", "ok")
        assert event.detail["channel"] == "web"
        assert event.detail["revoked"] == "phone"
        assert phone not in str(event)
        assert cookie not in str(event)


async def test_web_19_a_revoke_without_the_form_token_or_origin_is_refused(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        server.pair_directly("phone")
        token = await revoke_form_token(server, cookie, "phone")
        wrong = await post(server, "/devices/revoke", cookie, "name=phone", token="0" * 64)
        assert wrong.status_code == 403
        foreign = await server.request(
            "POST",
            "/devices/revoke",
            content=f"name=phone&form_token={token}".encode(),
            headers={**with_cookie(cookie), **FORM, "Origin": "http://evil.example"},
        )
        assert foreign.status_code == 403
        nobody = await server.request(
            "POST",
            "/devices/revoke",
            content=f"name=phone&form_token={token}".encode(),
            headers={**HEADERS, **FORM},
        )
        assert nobody.status_code == 403
        assert {d.name for d in server.devices.list_devices()} == {"laptop", "phone"}


async def test_web_19_revoking_this_browsers_own_device_ends_its_session(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server, "laptop")
        token = await revoke_form_token(server, cookie, "laptop")
        done = await post(server, "/devices/revoke", cookie, "name=laptop", token=token)
        assert (done.status_code, done.headers["location"]) == (303, "/")
        assert COOKIE in done.headers["set-cookie"]
        assert "Max-Age=0" in done.headers["set-cookie"]
        assert server.devices.list_devices() == []
        assert (await get(server, "/devices", cookie)).status_code == 303


async def test_web_19_revoking_an_unknown_name_changes_and_audits_nothing(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        token = await revoke_form_token(server, cookie, "laptop")
        done = await post(server, "/devices/revoke", cookie, "name=ghost", token=token)
        assert done.status_code == 303
        missing = await get(server, "/devices/revoke?name=ghost", cookie)
        assert missing.status_code == 303
        assert missing.headers["location"] == "/devices"
        assert not [e for e in server.runtime.audit.without_task() if e.kind == "device_revoked"]


async def test_web_20_the_status_view_shows_what_status_shows_in_the_chat(tmp_path: Path) -> None:
    async with serving(tmp_path, approvals=True, options=SETTINGS, with_logs=True) as server:
        cookie = await paired_browser(server)
        put_log(server, T0 - 1000, "model_call", cost=0.25)
        put_log(server, T0 - 3 * DAY, "model_call", cost=0.5)
        assert server.pending is not None
        request = ApprovalRequest(uuid4(), TaskId.new(), server.runtime.user, "shell", "ls", "r")
        waiting = asyncio.create_task(server.pending.request(request))
        await asyncio.sleep(0)
        put_task(server, "still going")
        response = await get(server, "/status", cookie)
        shown = Read(response.text)
        figures = shown.table()
        waiting.cancel()
        assert figures["Model"] == "openai:gpt-test"
        assert figures["Folders"] == "/work/notes"
        assert figures["Trusted commands"] == "2 shell commands: git status, ls"
        assert figures["Shell sandbox"] == "works"
        assert figures["Spend today"] == "$0.25 of $1.00"
        assert figures["Spend this month"] == "$0.75"
        assert figures["Running tasks"] == "1"
        assert figures["Pending approvals"] == "1"


async def test_web_20_a_broken_sandbox_and_no_folders_are_said_plainly(tmp_path: Path) -> None:
    options = {**SETTINGS, "sandbox_works": False, "status": StatusInfo(model="m")}
    async with serving(tmp_path, options=options) as server:
        cookie = await paired_browser(server)
        figures = Read((await get(server, "/status", cookie)).text).table()
        assert figures["Shell sandbox"] == "unavailable"
        assert figures["Folders"] == "no folder is allowed"
        assert figures["Trusted commands"] == "none"
        assert figures["Spend today"] == "$0.00"


async def test_web_20_no_page_shows_a_key_value_or_any_part_of_one(tmp_path: Path) -> None:
    async with serving(tmp_path, says("ok"), options=SETTINGS, with_logs=True) as server:
        cookie = await paired_browser(server)
        task = put_task(server, "use the key")
        put_log(server, T0, "plant", str(task.id), note=KEY)
        for path in ["/status", "/devices", "/history", f"/logs?task={task.id}"]:
            text = (await get(server, path, cookie)).text
            assert KEY not in text
            assert KEY[:12] not in text
            assert KEY[-12:] not in text


async def test_web_21_history_lists_past_tasks_newest_first_paged_with_links(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        tasks = [put_task(server, f"job {n} <b>x</b>") for n in range(25)]
        first = Read((await get(server, "/history", cookie)).text)
        rows = [row for row in first.rows if len(row) >= 3 and row[0] != "Task"]
        assert len(rows) == 20
        assert "job 24" in " ".join(rows[0])
        assert "job 5" in " ".join(rows[-1])
        assert "<b>x</b>" in first.shown  # shown as text; no element was made
        assert f"/task/{tasks[24].id}" in first.links
        assert not any(link.startswith("/task/") and "job" in link for link in first.links)
        assert "/history?page=2" in first.links
        assert "/history?page=0" not in first.links
        second = Read((await get(server, "/history?page=2", cookie)).text)
        later = [row for row in second.rows if len(row) >= 3 and row[0] != "Task"]
        assert len(later) == 5
        assert "job 4" in " ".join(later[0])
        assert "job 0" in " ".join(later[-1])
        assert "/history?page=1" in second.links
        assert "/history?page=3" not in second.links


@pytest.mark.parametrize("page", ["0", "-3", "abc", "", "9" * 30])
async def test_web_21_a_bad_page_number_shows_the_first_page(tmp_path: Path, page: str) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        put_task(server, "only job")
        response = await get(server, f"/history?page={page}", cookie)
        assert response.status_code == 200
        assert "only job" in Read(response.text).shown


async def test_web_21_the_logs_of_one_task_are_paged_and_redacted_like_the_terminal(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS, with_logs=True) as server:
        cookie = await paired_browser(server)
        mine, other = str(TaskId.new()), str(TaskId.new())
        for n in range(60):
            put_log(server, T0 + n * 1000, f"step_{n:02d}", mine)
        put_log(server, T0, "not_mine", other)
        put_log(server, T0 + 70_000, "leaky", mine, token=KEY)
        first = Read((await get(server, f"/logs?task={mine}", cookie)).text).shown
        assert "leaky" in first
        assert "step_11" in first
        assert "step_10" not in first
        assert "not_mine" not in first
        assert KEY not in first
        assert first.index("leaky") < first.index("step_59")  # newest first
        second = Read((await get(server, f"/logs?task={mine}&page=2", cookie)).text).shown
        assert "step_10" in second
        assert "step_00" in second
        assert "step_11" not in second


async def test_web_21_the_logs_of_a_time_range_and_a_bad_filter(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS, with_logs=True) as server:
        cookie = await paired_browser(server)
        start = T0 - T0 % DAY  # a UTC midnight
        for hour in (1, 5, 9):
            put_log(server, start + hour * 3_600_000, f"at_hour_{hour}")
        page = await get(server, "/logs?since=1970-01-01T00:00&until=2999-01-01T00:00", cookie)
        assert all(f"at_hour_{h}" in page.text for h in (1, 5, 9))
        day = datetime.fromtimestamp(start / 1000, UTC).date()
        window = (await get(server, f"/logs?since={day}T03:00&until={day}T06:00", cookie)).text
        assert "at_hour_5" in window
        assert "at_hour_1" not in window
        assert "at_hour_9" not in window
        for bad in ("task=nope", "since=yesterday", "until=2026-13-45T00:00", "task=../../etc"):
            response = await get(server, f"/logs?{bad}", cookie)
            assert response.status_code == 400
            assert "at_hour" not in response.text
        blank = await get(server, "/logs?task=&since=&until=", cookie)
        assert blank.status_code == 200
        assert "at_hour_5" in blank.text


@pytest.mark.parametrize("path", ["/devices", "/status", "/history", "/logs"])
async def test_web_19_every_page_is_not_cached_and_has_no_inline_script_or_style(
    tmp_path: Path, path: str
) -> None:
    async with serving(tmp_path, options=SETTINGS, with_logs=True) as server:
        cookie = await paired_browser(server)
        put_task(server, "x")
        response = await get(server, path, cookie)
        assert response.headers["cache-control"] == "no-store"
        assert Read(response.text).unsafe == []


async def test_web_21_a_device_name_or_task_text_never_becomes_markup(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        put_task(server, '<img src=x onerror="boom()"><script>boom()</script>')
        history = Read((await get(server, "/history", cookie)).text)
        assert history.unsafe == []
        assert "<script>boom()</script>" in history.shown


async def test_web_19_the_confirm_view_warns_only_when_it_is_this_browser(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server, "laptop")
        server.pair_directly("phone")
        own = Read((await get(server, "/devices/revoke?name=laptop", cookie)).text).shown
        other = Read((await get(server, "/devices/revoke?name=phone", cookie)).text).shown
        assert "signed out" in own
        assert "this is the browser you are using" in own.lower()
        assert "browser you are using" not in other


async def test_web_19_a_revoke_with_no_session_is_refused_and_logged_with_address_and_reason(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        server.pair_directly("phone")
        with capturing() as logs:
            refused = await server.request(
                "POST",
                "/devices/revoke",
                content=b"name=phone&form_token=x",
                headers={**HEADERS, **FORM},
                address="10.0.0.9",
            )
        assert refused.status_code == 403
        [event] = logs.named("web_refused")
        assert data(event) == {"address": "10.0.0.9", "reason": "session"}
        assert event.levelno == logging.WARNING


async def test_web_19_revoking_ones_own_device_clears_the_cookie_for_the_whole_site(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server, "laptop")
        token = await revoke_form_token(server, cookie, "laptop")
        done = await post(server, "/devices/revoke", cookie, "name=laptop", token=token)
        cleared = done.headers["set-cookie"].lower()
        assert "path=/" in cleared
        assert "httponly" in cleared
        assert "samesite=strict" in cleared


async def test_web_19_an_unknown_name_goes_back_to_the_devices_view(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        token = await revoke_form_token(server, cookie, "laptop")
        done = await post(server, "/devices/revoke", cookie, "name=ghost", token=token)
        assert done.headers["location"] == "/devices"


@pytest.mark.parametrize(
    ("path", "title"),
    [("/devices", "Devices"), ("/status", "Status"), ("/history", "History"), ("/logs", "Logs")],
)
async def test_web_19_each_page_says_what_it_is(tmp_path: Path, path: str, title: str) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        text = (await get(server, path, cookie)).text
        assert f"<title>{title} - AgentOS</title>" in text
        assert f'data-page="{title.lower()}"' in text


async def test_web_21_a_history_of_exactly_one_page_has_no_older_link(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        for n in range(20):
            put_task(server, f"job {n}")
        page = Read((await get(server, "/history", cookie)).text)
        assert not [link for link in page.links if link.startswith("/history?")]


async def test_web_21_the_last_allowed_page_number_works_and_a_larger_one_shows_the_first(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        put_task(server, "only job")
        last = Read((await get(server, "/history?page=1000", cookie)).text)
        assert "/history?page=999" in last.links
        beyond = Read((await get(server, "/history?page=1001", cookie)).text)
        assert "only job" in beyond.shown


async def test_web_21_each_task_row_names_its_id_and_links_to_its_logs(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        task = put_task(server, "one job")
        page = Read((await get(server, "/history", cookie)).text)
        [row] = page.rows[1:]
        assert row[0] == str(task.id)
        assert row[1] == "2025-12-17 19:33:20"
        assert row[2] == "running"
        assert row[3] == "one job"
        assert f"/logs?task={task.id}" in page.links


async def test_web_21_the_log_filters_stay_in_the_form_and_the_page_links(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS, with_logs=True) as server:
        cookie = await paired_browser(server)
        mine = str(TaskId.new())
        for n in range(51):
            put_log(server, T0 + n * 1000, f"step_{n:02d}", mine)
        query = f"task={mine}&since=2025-12-17T00:00&until=2025-12-18T00:00"
        page = Read((await get(server, f"/logs?{query}", cookie)).text)
        [(_, _, fields)] = [f for f in page.forms if f[0] == "/logs"]
        assert fields == {
            "task": mine,
            "since": "2025-12-17T00:00:00",
            "until": "2025-12-18T00:00:00",
        }
        [older] = [link for link in page.links if link.startswith("/logs?")]
        assert parse_qs(urlsplit(older).query) == {
            "task": [mine],
            "since": ["2025-12-17T00:00:00"],
            "until": ["2025-12-18T00:00:00"],
            "page": ["2"],
        }
        exact = Read(
            (await get(server, f"/logs?task={mine}&until=2025-12-17T19:34:09", cookie)).text
        )
        assert not [link for link in exact.links if link.startswith("/logs?")]


async def test_web_21_a_bad_filter_says_what_was_wrong_and_shows_no_records(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS, with_logs=True) as server:
        cookie = await paired_browser(server)
        put_log(server, T0, "something")
        bad_task = Read((await get(server, "/logs?task=nope", cookie)).text).shown
        assert "not a task id" in bad_task
        bad_time = Read((await get(server, "/logs?since=yesterday", cookie)).text).shown
        assert "yesterday" in bad_time
        for shown in (bad_task, bad_time):
            assert "no log records" not in shown
            assert "something" not in shown


async def test_web_21_without_a_log_table_the_logs_view_says_there_are_no_records(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        response = await get(server, "/logs", cookie)
        assert response.status_code == 200
        assert "no log records" in Read(response.text).shown


async def test_web_21_an_empty_history_says_so_instead_of_showing_an_empty_table(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        text = (await get(server, "/history", cookie)).text
        assert "No tasks yet." in text
        assert "<table" not in text


async def test_web_21_a_history_with_tasks_has_no_empty_message(tmp_path: Path) -> None:
    async with serving(tmp_path, says("ok"), options=SETTINGS) as server:
        cookie = await paired_browser(server)
        put_task(server, "something")
        text = (await get(server, "/history", cookie)).text
        assert "No tasks yet." not in text
        assert "<table" in text


@pytest.mark.parametrize(
    ("path", "current"),
    [("/devices", "/devices"), ("/status", "/status"), ("/history", "/history")],
)
async def test_web_19_the_nav_marks_only_the_page_you_are_on(
    tmp_path: Path, path: str, current: str
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        text = (await get(server, path, cookie)).text
        assert text.count('aria-current="page"') == 1
        assert f'<a href="{current}" aria-current="page">' in text

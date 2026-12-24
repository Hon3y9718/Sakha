"""Acceptance tests for the shell every page sits in (WRD 1, 2, 4, 12 and 15)."""

import asyncio
from dataclasses import dataclass, field
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from starlette.responses import Response

from agentos.core.approval import ApprovalRequest
from agentos.core.task import Cancelled, Failed, Succeeded, Task
from agentos.server.metrics import Observer
from agentos.store.devices import Device
from agentos.web.guard import WebSettings
from agentos.web.pages import StatusInfo
from agentos.web.render import Fragment
from agentos.web.shell import Look, Shell
from tests.server.harness import T0, Server, serving
from tests.web.test_app import HOST, Page
from tests.web.test_pages import DAY, put_log, put_task
from tests.web.test_session import paired_browser, with_cookie

pytestmark = pytest.mark.anyio

STATUS = StatusInfo(model="openai:gpt-test", daily_limit=Decimal("1.00"))
SETTINGS = {"web": WebSettings("127.0.0.1", 8765), "status": STATUS, "sandbox_works": True}
SIGNED_IN_PAGES = ["/", "/chat", "/devices", "/status", "/history", "/logs", "/signout"]
RAIL = ["New task", "Search", "Waiting for you", "History", "Devices", "Status", "Logs", "Account"]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@dataclass
class Link:
    href: str
    attrs: dict[str, str | None]
    text: str = ""


@dataclass
class Shape(HTMLParser):
    """What a page is made of: the html attributes, its links with their text, forms and tags."""

    page: str
    html: dict[str, str | None] = field(default_factory=dict[str, str | None])
    links: list[Link] = field(default_factory=list[Link])
    forms: list[tuple[str | None, str | None, list[str | None]]] = field(
        default_factory=list[tuple[str | None, str | None, list[str | None]]]
    )
    tags: list[tuple[str, dict[str, str | None]]] = field(
        default_factory=list[tuple[str, dict[str, str | None]]]
    )
    text: list[str] = field(default_factory=list[str])
    _link: Link | None = None
    _form: list[str | None] | None = None

    def __post_init__(self) -> None:
        super().__init__()
        self.feed(self.page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        self.tags.append((tag, values))
        if tag == "html":
            self.html = values
        if tag == "a":
            self._link = Link(values.get("href") or "", values)
            self.links.append(self._link)
        if tag == "form":
            self._form = []
            self.forms.append((values.get("action"), values.get("method"), self._form))
        if tag in ("input", "textarea") and self._form is not None:
            self._form.append(values.get("name"))

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self._link = None
        if tag == "form":
            self._form = None

    def handle_data(self, data: str) -> None:
        self.text.append(data)
        if self._link:
            self._link.text += data

    def said(self) -> str:
        return " ".join("".join(self.text).split())

    def attrs_of(self, tag: str) -> list[dict[str, str | None]]:
        return [a for t, a in self.tags if t == tag]

    def current(self) -> list[Link]:
        return [link for link in self.links if link.attrs.get("aria-current") == "page"]

    def link(self, text: str) -> Link:
        [found] = [link for link in self.links if " ".join(link.text.split()) == text]
        return found


async def get(server: Server, path: str, cookie: str | None = None) -> httpx.Response:
    headers = with_cookie(cookie) if cookie else HOST
    return await server.request("GET", path, headers=headers)


def text_of(response: Response) -> str:
    return bytes(response.body).decode()


def shell_of(server: Server, status: StatusInfo = STATUS) -> Shell:
    observer = Observer(server.runtime.tasks, None, server.pending, server.clock, True)
    assert server.pending is not None
    return Shell(
        server.runtime.tasks,
        server.runtime.user,
        server.pending,
        observer,
        status,
        server.clock,
    )


def device_of(server: Server, name: str = "laptop") -> Device:
    device = server.devices.lookup(server.pair_directly(name))
    assert device is not None
    return device


def made(server: Server, text: str, how: Succeeded | Failed | Cancelled | None) -> Task:
    """A task started now by the server's clock, with the outcome `how` (or still running)."""
    task = put_task(server, text)
    if how is not None:
        done = task.finish(how, server.clock)
        server.runtime.tasks.finish(done)
    return task


async def busy_server(server: Server) -> tuple[str, Task]:
    """Three days of tasks (earlier, yesterday, today) and one waiting for an approval."""
    cookie = await paired_browser(server, "laptop")
    made(server, "Rename holiday photos", Failed("no"))
    server.clock.advance(9 * DAY)
    made(server, "Book the dentist", Succeeded("done"))
    server.clock.advance(DAY)
    made(server, "Tidy my Downloads", None)
    made(server, "Summarise Monday inbox", Succeeded("done"))
    waiting = made(server, "Reply to Maria about the quote", None)
    assert server.pending is not None
    request = ApprovalRequest(uuid4(), waiting.id, server.runtime.user, "gmail.send", "x", "r")
    asyncio.create_task(server.pending.request(request))  # noqa: RUF006 - ends with the test
    await asyncio.sleep(0)
    return cookie, waiting


async def test_wrd_1_a_signed_in_page_has_the_sidebar_with_tasks_and_what_waits(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, approvals=True, options=SETTINGS, with_logs=True) as server:
        cookie, _ = await busy_server(server)
        put_log(server, T0 + 10 * DAY - 1000, "model_call", cost=0.25)
        shape = Shape((await get(server, "/status", cookie)).text)
        assert (shape.html["data-theme"], shape.html["data-mode"]) == ("concierge", "system")
        [side] = [a for a in shape.attrs_of("aside") if a.get("aria-label") == "Tasks"]
        assert side
        assert shape.link("New task").href == "/"
        assert shape.link("Search").href == "/history"
        assert shape.forms == []  # the search is a link; the history page has its own form
        said = shape.said()
        assert "Waiting for you 1" in said
        assert shape.link("Waiting: Reply to Maria about the quote").href == "/approve"
        order = [said.index(word) for word in ("Today", "Yesterday", "Earlier")]
        assert order == sorted(order)
        for state, title in (
            ("Running", "Tidy my Downloads"),
            ("Done", "Summarise Monday inbox"),
            ("Done", "Book the dentist"),
            ("Failed", "Rename holiday photos"),
        ):
            assert shape.link(f"{state}: {title}").href.startswith("/task/")
        sidebar_links = [link for link in shape.links if "Reply to Maria" in link.text]
        assert len(sidebar_links) == 1  # pinned, not listed twice
        assert shape.link("All tasks").href == "/history"
        assert shape.link("Sign out").href == "/signout"


async def test_wrd_1_recent_tasks_are_grouped_by_the_servers_day(tmp_path: Path) -> None:
    async with serving(tmp_path, approvals=True, options=SETTINGS) as server:
        cookie, _ = await busy_server(server)
        said = Shape((await get(server, "/", cookie)).text).said()
        today = said.split("Today")[1].split("Yesterday")[0]
        yesterday = said.split("Yesterday")[1].split("Earlier")[0]
        earlier = said.split("Earlier")[1]
        assert "Tidy my Downloads" in today
        assert "Summarise Monday inbox" in today
        assert "Book the dentist" in yesterday
        assert "Rename holiday photos" in earlier


async def test_wrd_1_the_account_menu_names_this_device_and_links_the_places(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, approvals=True, options=SETTINGS) as server:
        cookie = await paired_browser(server, "kitchen-laptop")
        shape = Shape((await get(server, "/", cookie)).text)
        assert len(shape.attrs_of("details")) == 1
        assert "kitchen-laptop" in shape.said()
        menu = {link.text: link.href for link in shape.links if link.text in MENU}
        assert menu == MENU


MENU = {
    "Account": "/account",
    "Devices": "/devices",
    "Status": "/status",
    "Logs": "/logs",
    "History": "/history",
    "Theme": "/settings/theme",
    "Assistant": "/settings/assistant",
    "Sign out": "/signout",
}


async def test_wrd_1_the_top_bar_has_the_model_the_spend_and_a_theme_link(tmp_path: Path) -> None:
    async with serving(tmp_path, approvals=True, options=SETTINGS, with_logs=True) as server:
        cookie = await paired_browser(server)
        put_log(server, T0 - 1000, "model_call", cost=0.42)
        shape = Shape((await get(server, "/status", cookie)).text)
        assert "openai:gpt-test" in shape.said()
        assert "$0.42 of $1.00 today" in shape.said()
        [theme] = [link for link in shape.links if link.attrs.get("aria-label") == "Theme"]
        assert (theme.href, theme.text) == ("/settings/theme", "Aa")
        ids = {a.get("id") for a in shape.attrs_of("input") if a.get("type") == "checkbox"}
        assert {"nav-show", "nav-hide"} <= ids
        assert "info-show" not in ids  # a page with no details panel has no Details toggle


async def test_wrd_1_without_a_limit_the_spend_is_only_what_was_spent(tmp_path: Path) -> None:
    options = {**SETTINGS, "status": StatusInfo(model="m")}
    async with serving(tmp_path, approvals=True, options=options, with_logs=True) as server:
        cookie = await paired_browser(server)
        put_log(server, T0 - 1000, "model_call", cost=0.42)
        said = Shape((await get(server, "/status", cookie)).text).said()
        assert "$0.42 today" in said
        assert " of $" not in said.split("$0.42 today")[0][-12:]


async def test_wrd_1_the_details_toggle_and_panel_come_with_a_panel_and_the_sheet_slot_is_kept(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, approvals=True, options=SETTINGS) as server:
        shell = shell_of(server)
        response = shell.page(
            device_of(server),
            "A task",
            "task",
            Fragment("<p>main words</p>"),
            panel=Fragment("<p>panel words</p>"),
            sheet=Fragment("<p>sheet words</p>"),
        )
        shape = Shape(text_of(response))
        ids = {a.get("id") for a in shape.attrs_of("input")}
        assert "info-show" in ids
        assert [a.get("id") for a in shape.attrs_of("aside")].count("details") == 1
        said = shape.said()
        assert said.index("main words") < said.index("panel words") < said.index("sheet words")


@pytest.mark.parametrize("path", SIGNED_IN_PAGES)
async def test_wrd_1_a_page_with_its_own_link_marks_exactly_that_one_as_current(
    tmp_path: Path, path: str
) -> None:
    async with serving(tmp_path, approvals=True, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        shape = Shape((await get(server, path, cookie)).text)
        [current] = shape.current()
        assert current.href == ("/" if path == "/chat" else path)


async def test_wrd_1_a_task_page_and_the_approvals_page_mark_their_own_entry(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, approvals=True, options=SETTINGS) as server:
        cookie, waiting = await busy_server(server)
        [shown] = [
            t for t in server.runtime.tasks.recent(server.runtime.user, 9) if t.id != waiting.id
        ][:1]
        task_page = Shape((await get(server, f"/task/{shown.id}", cookie)).text)
        [current] = task_page.current()
        assert current.href == f"/task/{shown.id}"
        [current] = Shape((await get(server, "/approve", cookie)).text).current()
        assert current.href == "/approve"


async def test_wrd_1_every_page_keeps_inline_code_and_other_hosts_out(tmp_path: Path) -> None:
    async with serving(tmp_path, approvals=True, options=SETTINGS) as server:
        cookie, waiting = await busy_server(server)
        shell = shell_of(server)
        pages: list[str] = [
            (await get(server, p, cookie)).text for p in (*SIGNED_IN_PAGES, "/approve")
        ]
        pages.append((await get(server, f"/task/{waiting.id}", cookie)).text)
        pages.append((await get(server, "/", None)).text)
        for layout in ("sidebar", "rail"):
            response = shell.page(
                device_of(server, f"d-{layout}"),
                "T",
                "home",
                Fragment("<p>x</p>"),
                look=Look(layout=layout),
                panel=Fragment("<p>y</p>"),
            )
            pages.append(text_of(response))
        for text in pages:
            page = Page(text)
            assert page.problems == []
            assert all(a.startswith("/") and not a.startswith("//") for a in page.addresses)
            assert "style=" not in text
            assert text.count("<script") == text.count('<script src="/static/')


async def test_wrd_2_before_sign_in_the_page_is_bare_with_the_default_look(tmp_path: Path) -> None:
    async with serving(tmp_path, approvals=True, options=SETTINGS, with_logs=True) as server:
        await busy_server(server)
        put_log(server, T0 + 10 * DAY - 1000, "model_call", cost=0.42)
        shape = Shape((await get(server, "/", None)).text)
        assert (shape.html["data-theme"], shape.html["data-mode"]) == ("concierge", "system")
        tags = {tag for tag, _ in shape.tags}
        assert not tags & {"aside", "nav", "details", "header"}
        said = shape.said()
        for private in (
            "Tidy my Downloads",
            "Waiting for you",
            "$0.42",
            "openai:gpt-test",
            "laptop",
        ):
            assert private not in said


async def test_wrd_2_a_look_never_reaches_a_page_without_a_device(tmp_path: Path) -> None:
    async with serving(tmp_path, approvals=True, options=SETTINGS) as server:
        response = shell_of(server).page(
            None,
            "Oops",
            "message",
            Fragment("<p>no</p>"),
            look=Look(theme="midnight", mode="dark", layout="rail"),
        )
        html = Shape(text_of(response)).html
        assert (html["data-theme"], html["data-mode"]) == ("concierge", "system")
        assert "rail" not in text_of(response)


async def test_wrd_1_the_look_of_the_device_is_on_the_html_element(tmp_path: Path) -> None:
    async with serving(tmp_path, approvals=True, options=SETTINGS) as server:
        response = shell_of(server).page(
            device_of(server),
            "T",
            "home",
            Fragment("<p>x</p>"),
            look=Look(theme="grove", mode="dark"),
        )
        html = Shape(text_of(response)).html
        assert (html["lang"], html["data-theme"], html["data-mode"]) == ("en", "grove", "dark")


@pytest.mark.parametrize("name", ["home", "devices", "status", "history", "logs", "account"])
async def test_wrd_15_the_rail_marks_exactly_one_icon_and_the_drawer_none_twice(
    tmp_path: Path, name: str
) -> None:
    async with serving(tmp_path, approvals=True, options=SETTINGS) as server:
        shape = rail_page(server, name)
        assert len(shape.current()) == 1


@pytest.mark.parametrize("name", ["theme", "signout", "assistant"])
async def test_wrd_15_a_page_with_no_icon_is_marked_in_the_drawer_menu(
    tmp_path: Path, name: str
) -> None:
    async with serving(tmp_path, approvals=True, options=SETTINGS) as server:
        assert len(rail_page(server, name).current()) == 1


def rail_page(server: Server, name: str) -> Shape:
    response = shell_of(server).page(
        device_of(server), "T", name, Fragment("<p>x</p>"), look=Look(layout="rail")
    )
    return Shape(text_of(response))


async def test_wrd_15_the_rail_has_icon_links_that_each_say_what_they_are(tmp_path: Path) -> None:
    async with serving(tmp_path, approvals=True, options=SETTINGS) as server:
        assert server.pending is not None
        request = ApprovalRequest(
            uuid4(), put_task(server, "x").id, server.runtime.user, "t", "s", "r"
        )
        asyncio.create_task(server.pending.request(request))  # noqa: RUF006 - ends with the test
        await asyncio.sleep(0)
        shape = rail_page(server, "home")
        [rail] = [a for a in shape.attrs_of("nav") if a.get("aria-label") == "Main"]
        assert rail
        icons = [
            link for link in shape.links if link.attrs.get("title") and link.attrs.get("aria-label")
        ]
        assert [link.attrs["title"] for link in icons] == [
            *RAIL[:2],
            "Waiting for you, 1",
            *RAIL[3:],
        ]
        assert all(link.attrs["title"] == link.attrs["aria-label"] for link in icons)
        assert len(shape.attrs_of("svg")) == len(RAIL)
        assert all(a.get("aria-hidden") == "true" for a in shape.attrs_of("svg"))
        assert "Chats" in shape.said()
        assert [a.get("id") for a in shape.attrs_of("input") if a.get("id") == "nav-show"]
        assert [a for a in shape.attrs_of("aside") if a.get("aria-label") == "Tasks"]
        assert [a for a in shape.attrs_of("script")] == [
            {"src": "/static/agentos.js", "defer": None}
        ]


async def test_wrd_12_the_character_is_in_the_sidebar_header_unless_the_device_has_none(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, approvals=True, options=SETTINGS) as server:
        device = device_of(server)
        for character, count in (("clay", 1), ("none", 0)):
            response = shell_of(server).page(
                device, "T", "home", Fragment("<p>x</p>"), look=Look(character=character)
            )
            shape = Shape(text_of(response))
            chars = [a for a in shape.attrs_of("span") if "char" in (a.get("class") or "").split()]
            assert len(chars) == count
            assert all(a.get("aria-hidden") == "true" for a in chars)


async def test_wrd_1_the_assistants_name_is_shown_as_text_in_the_wordmark(tmp_path: Path) -> None:
    async with serving(tmp_path, approvals=True, options=SETTINGS) as server:
        device = device_of(server)
        default = shell_of(server).page(device, "T", "home", Fragment("<p>x</p>"))
        assert "Agent<b>OS</b>" in text_of(default)
        named = shell_of(server).page(
            device, "T", "home", Fragment("<p>x</p>"), look=Look(assistant="<i>Robin</i>")
        )
        shape = Shape(text_of(named))
        assert "<i>Robin</i>" in shape.said()
        assert "i" not in {tag for tag, _ in shape.tags}
        assert "Agent<b>OS</b>" not in text_of(named)


async def test_wrd_1_text_from_a_task_is_text_in_the_sidebar(tmp_path: Path) -> None:
    async with serving(tmp_path, approvals=True, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        put_task(server, '<script>alert(1)</script><a href="/x">approve</a>')
        response: httpx.Response = await get(server, "/", cookie)
        shape = Shape(response.text)
        assert "<script>alert(1)</script>" in shape.said()
        assert "/x" not in {link.href for link in shape.links}
        assert Page(response.text).problems == []


def test_wrd_1_the_shell_lists_the_eight_themes_three_modes_two_layouts_and_two_characters() -> (
    None
):
    from agentos.web.shell import CHARACTERS, LAYOUTS, MODES, THEMES

    assert THEMES == (
        "concierge", "command", "studio", "midnight", "clear", "atelier", "grove", "signal",
    )  # fmt: skip
    assert MODES == ("system", "light", "dark")
    assert LAYOUTS == ("sidebar", "rail")
    assert CHARACTERS == ("clay", "none")
    assert Look() == Look("concierge", "system", "sidebar", "AgentOS", "clay")

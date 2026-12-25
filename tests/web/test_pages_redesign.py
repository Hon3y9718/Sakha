"""Acceptance tests for the redesigned pages and the error and account pages (WRD 10, 12, 16)."""

from pathlib import Path

import httpx
import pytest

from agentos.core.devices import DeviceKind
from agentos.web.guard import WebSettings
from agentos.web.pages import StatusInfo
from tests.server.harness import Server, serving
from tests.web.test_pages import FORM, put_task
from tests.web.test_session import HEADERS, paired_browser, with_cookie
from tests.web.test_shell import HOST, Shape

pytestmark = pytest.mark.anyio

SETTINGS = {
    "web": WebSettings("127.0.0.1", 8765),
    "status": StatusInfo(model="openai:gpt-test"),
    "sandbox_works": True,
}
BROWSER = {"Accept": "text/html"}
POSES = ("idle", "thinking", "waiting", "done", "refused", "lost")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def get(server: Server, path: str, cookie: str | None = None) -> httpx.Response:
    headers = with_cookie(cookie) if cookie else HEADERS
    return await server.request("GET", path, headers={**headers, **BROWSER})


def classes(page: Shape, tag: str | None = None) -> list[set[str]]:
    return [
        set((attrs.get("class") or "").split()) for name, attrs in page.tags if tag in (None, name)
    ]


def poses(page: Shape) -> list[str]:
    """The character poses a page shows: `idle` for a bare `char`, else its pose class."""
    found: list[str] = []
    for names in classes(page, "span"):
        if "char" in names:
            found += [name for name in POSES if name in names] or ["idle"]
    return found


def main_of(html: str) -> Shape:
    """Only the page's own content, not the sidebar that lists recent tasks."""
    start = html.index('<main class="page">')
    return Shape(html[start : html.index("</main>", start)])


def titled(page: Shape) -> str:
    start = page.page.index("<h1>") + 4
    return page.page[start : page.page.index("</h1>")]


def has_shell(page: Shape) -> bool:
    return any("app" in names for names in classes(page, "div"))


# WRD 10: the lists and the forms keep their data and routes


async def test_wrd_10_devices_keep_their_data_and_forms_in_the_shell(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server, "laptop")
        server.pair_directly("phone")
        page = Shape((await get(server, "/devices", cookie)).text)
        assert has_shell(page)
        assert [f for f in page.forms if f[0] == "/devices/revoke"] == [
            ("/devices/revoke", "get", ["name"]),
            ("/devices/revoke", "get", ["name"]),
        ]
        revoke = [a for t, a in page.tags if t == "button" and "refuse" in (a["class"] or "")]
        assert len(revoke) == 2
        assert any("chip" in names for names in classes(page, "span"))
        assert "this browser" in page.said()


async def test_wrd_10_the_revoke_confirm_keeps_its_form_and_a_plain_danger_button(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server, "laptop")
        server.pair_directly("phone")
        page = Shape((await get(server, "/devices/revoke?name=phone", cookie)).text)
        assert has_shell(page)
        [form] = [f for f in page.forms if f[0] == "/devices/revoke"]
        assert form[1] == "post"
        assert set(form[2]) == {"name", "form_token"}
        [button] = [a for t, a in page.tags if t == "button"]
        assert "refuse" in (button["class"] or "")
        assert "Cancel" in [link.text for link in page.links]


async def test_wrd_10_the_sign_out_confirm_keeps_its_form_and_a_plain_danger_button(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        page = Shape((await get(server, "/signout", cookie)).text)
        assert has_shell(page)
        [form] = [f for f in page.forms if f[0] == "/signout"]
        assert form[1] == "post"
        assert "form_token" in form[2]
        [button] = [a for t, a in page.tags if t == "button"]
        assert "refuse" in (button["class"] or "")


async def test_wrd_10_status_shows_its_figures_as_cards_with_a_word_for_the_sandbox(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        page = Shape((await get(server, "/status", cookie)).text)
        assert has_shell(page)
        assert len([names for names in classes(page, "section") if "card" in names]) >= 2
        said = page.said()
        assert "openai:gpt-test" in said
        assert "works" in said


async def test_wrd_10_history_has_a_search_form_and_states_as_chips_with_words(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        put_task(server, "plan the trip")
        page = Shape((await get(server, "/history", cookie)).text)
        assert has_shell(page)
        assert ("/history", "get", ["q"]) in page.forms
        chips = [names for names in classes(page, "span") if "chip" in names or "badge" in names]
        assert chips
        assert "running" in page.said().lower()


async def test_wrd_10_logs_keep_their_filter_form_in_the_shell(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS, with_logs=True) as server:
        cookie = await paired_browser(server)
        page = Shape((await get(server, "/logs", cookie)).text)
        assert has_shell(page)
        assert ("/logs", "get", ["task", "since", "until"]) in page.forms
        assert any("log" in names for names in classes(page, "pre"))


async def test_wrd_10_pairing_is_bare_with_the_idle_character_and_one_code_field(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        page = Shape((await get(server, "/")).text)
        assert not has_shell(page)
        assert page.html["data-theme"] == "concierge"
        assert poses(page) == ["idle"]
        [form] = [f for f in page.forms if f[0] == "/session"]
        assert form[1] == "post"
        assert form[2] == ["code", "form_token"]
        [code] = [a for t, a in page.tags if t == "input" and a.get("name") == "code"]
        assert code.get("type") == "text"


# WRD 10: the q filter on history


async def test_wrd_10_history_lists_only_tasks_whose_request_has_the_text_in_any_case(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        put_task(server, "Book the Dentist")
        put_task(server, "tidy downloads")
        found = main_of((await get(server, "/history?q=dentist", cookie)).text)
        assert "Book the Dentist" in found.said()
        assert "tidy downloads" not in found.said()


async def test_wrd_10_history_with_no_match_says_so_and_keeps_the_search_text(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        put_task(server, "tidy downloads")
        response = await get(server, "/history?q=zebra", cookie)
        page = main_of(response.text)
        assert response.status_code == 200
        assert "tidy downloads" not in page.said()
        assert "No tasks match" in page.said()
        assert any(a.get("name") == "q" and a.get("value") == "zebra" for _, a in page.tags)


async def test_wrd_10_the_pager_keeps_the_search_across_pages(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        for number in range(25):
            put_task(server, f"report {number}")
        put_task(server, "something else")
        first = main_of((await get(server, "/history?q=REPORT", cookie)).text)
        assert "something else" not in first.said()
        assert "/history?q=REPORT&page=2" in [link.href for link in first.links]
        second = main_of((await get(server, "/history?q=REPORT&page=2", cookie)).text)
        assert "report 0" in second.said()
        assert "report 24" not in second.said()
        assert "/history?q=REPORT&page=1" in [link.href for link in second.links]


async def test_wrd_10_the_search_text_is_shown_as_text_never_as_markup(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        put_task(server, "plain")
        text = (await get(server, '/history?q="><script>x</script>', cookie)).text
        assert "<script>x" not in text
        assert "&lt;script&gt;" in text


# WRD 16: the account page


async def test_wrd_16_the_account_page_shows_this_device_and_its_links(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server, "laptop")
        server.pair_directly("secret-phone")
        server.clock.advance(5_000)
        response = await get(server, "/account", cookie)
        page = Shape(response.text)
        assert response.status_code == 200
        assert has_shell(page)
        said = page.said()
        assert "laptop" in said
        assert "device" in said
        assert "2025-12-17" in said  # paired and last seen
        assert "secret-phone" not in response.text
        hrefs = [link.href for link in page.links]
        for href in ("/settings/theme", "/settings/assistant", "/signout"):
            assert href in hrefs


async def test_wrd_16_the_account_page_needs_a_session(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        response = await get(server, "/account")
        assert (response.status_code, response.headers["location"]) == (303, "/")


# WRD 16 and 12: error pages


async def test_wrd_16_an_unknown_page_is_a_not_found_page_in_the_shell(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        response = await get(server, "/nowhere", cookie)
        page = Shape(response.text)
        assert response.status_code == 404
        assert has_shell(page)
        assert titled(page) == "Page not found"
        assert poses(page).count("lost") == 1
        assert "/" in [link.href for link in page.links]


async def test_wrd_16_an_unknown_task_is_a_not_found_page_with_the_lost_pose(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        response = await get(server, "/task/not-a-task", cookie)
        page = Shape(response.text)
        assert response.status_code == 404
        assert has_shell(page)
        assert poses(page).count("lost") == 1


async def test_wrd_12_a_device_that_chose_no_character_sees_none_on_error_pages(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server, "laptop")
        assert server.devices.set_assistant("laptop", "AgentOS", "none")
        for path in ("/nowhere", "/task/not-a-task"):
            response = await get(server, path, cookie)
            assert response.status_code == 404
            assert "lost" not in poses(Shape(response.text))


async def test_wrd_16_signed_out_visitors_get_the_same_error_page_bare(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        server.pair_directly("laptop")
        response = await get(server, "/nowhere")
        page = Shape(response.text)
        assert response.status_code == 404
        assert not has_shell(page)
        assert titled(page) == "Page not found"
        assert poses(page).count("lost") == 1
        assert "laptop" not in response.text
        assert page.html["data-theme"] == "concierge"


async def test_wrd_16_a_refused_form_check_shows_a_forbidden_page_in_the_shell(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        server.pair_directly("phone")
        response = await server.request(
            "POST",
            "/devices/revoke",
            content=b"name=phone&form_token=wrong",
            headers={**with_cookie(cookie), **FORM, **BROWSER},
        )
        page = Shape(response.text)
        assert response.status_code == 403
        assert has_shell(page)
        assert titled(page) == "Not allowed"
        assert poses(page).count("lost") == 1
        assert {d.name for d in server.devices.list_devices()} == {"laptop", "phone"}


async def test_wrd_16_a_server_error_shows_no_details_and_never_a_blank_page(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        server.runtime.tasks.close()  # the task store fails under every page
        transport = httpx.ASGITransport(
            app=server._app,  # pyright: ignore[reportPrivateUsage]
            raise_app_exceptions=False,
            client=("10.0.0.5", 4000),
        )
        async with httpx.AsyncClient(transport=transport, base_url="http://server") as client:
            signed_in = await client.get("/history", headers={**with_cookie(cookie), **BROWSER})
            signed_out = await client.get("/", headers={**HOST, **BROWSER})
            failing = await client.get("/history", headers=with_cookie(cookie))
        assert signed_in.status_code == 500
        page = Shape(signed_in.text)
        assert titled(page) == "Something went wrong"
        assert poses(page).count("lost") == 1
        for shown in (signed_in.text, failing.text):
            assert "Traceback" not in shown
            assert "ProgrammingError" not in shown
            assert str(tmp_path) not in shown
        assert signed_out.status_code == 200  # the pairing page needs no task store
        assert failing.status_code == 500
        assert "<html" not in failing.text


async def test_wrd_16_the_server_error_page_carries_the_security_headers(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        server.runtime.tasks.close()
        transport = httpx.ASGITransport(
            app=server._app,  # pyright: ignore[reportPrivateUsage]
            raise_app_exceptions=False,
        )
        async with httpx.AsyncClient(transport=transport, base_url="http://server") as client:
            fine = await client.get("/", headers={**HOST, **BROWSER})
            broken = await client.get("/history", headers={**with_cookie(cookie), **BROWSER})
            plain = await client.get("/history", headers=with_cookie(cookie))
        assert broken.status_code == plain.status_code == 500
        for response in (broken, plain):
            for name in (
                "content-security-policy",
                "x-frame-options",
                "x-content-type-options",
                "referrer-policy",
                "cross-origin-opener-policy",
                "cross-origin-resource-policy",
                "permissions-policy",
            ):
                assert response.headers[name] == fine.headers[name]
            assert response.headers["cache-control"] == "no-store"


async def test_wrd_16_a_revoked_or_unknown_cookie_lands_on_pairing_with_a_notice(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        fresh = await get(server, "/")
        assert "session ended" not in fresh.text.lower()
        for cookie in ("unknown-cookie", await paired_browser(server, "laptop")):
            server.devices.revoke("laptop")
            response = await get(server, "/", cookie)
            page = Shape(response.text)
            assert "Your session ended" in page.said()
            assert ("/session", "post", ["code", "form_token"]) in page.forms
            assert "agentos_session=" in response.headers["set-cookie"]


async def test_wrd_16_an_api_client_still_gets_a_plain_not_found(tmp_path: Path) -> None:
    async with serving(tmp_path, options=SETTINGS) as server:
        token = server.pair_directly("script", DeviceKind.CLIENT)
        response = await server.request("GET", "/nowhere", token)
        assert response.status_code == 404
        assert "<html" not in response.text

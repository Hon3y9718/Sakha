"""Acceptance tests for the chat home: the empty state, its one form and the suggestions (WRD 6)."""

import re
from pathlib import Path

import pytest

from tests.server.harness import serving
from tests.support.model import says
from tests.web.test_chat import Textareas, post, task_id_of
from tests.web.test_session import OPTIONS, Forms, paired_browser, with_cookie
from tests.web.test_shell import Shape, get

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def main_of(page: str) -> str:
    [main] = re.findall(r'<main class="page">(.*?)</main>', page, re.S)
    return main


def classes_in(markup: str) -> list[list[str]]:
    return [c.split() for c in re.findall(r'class="([^"]*)"', markup)]


@pytest.mark.parametrize("path", ["/", "/chat"])
async def test_wrd_6_the_chat_home_is_the_empty_state_with_a_greeting_and_a_line_under_it(
    tmp_path: Path, path: str
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        page = (await get(server, path, cookie)).text
        main = main_of(page)
        assert "Hello there." in main
        assert re.search(r"<h1>.*<em>[^<]+</em>.*</h1>", main, re.S)
        assert re.search(r'<p class="lede">[^<]+</p>', main)
        assert ["char", "bob"] in classes_in(main)
        assert re.search(r'<p class="foot">[^<]+</p>', main)


async def test_wrd_6_the_home_has_one_form_that_posts_the_text_with_its_form_token(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("hi"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        home = (await get(server, "/", cookie)).text
        [(action, method, fields)] = Forms(home).forms
        assert (action, str(method).lower()) == ("/chat", "post")
        assert set(fields) == {"form_token"}
        assert Textareas(home).names == ["text"]
        sent = await post(server, cookie, "/chat", {"text": "tidy up"}, token_page="/")
        assert task_id_of(sent)
        [task] = server.runtime.tasks.recent(server.runtime.user, 10)
        assert task.input == "tidy up"


async def test_wrd_6_the_box_has_a_disabled_plus_that_says_it_is_not_built_and_a_send_button(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        main = main_of((await get(server, "/", cookie)).text)
        [plus] = re.findall(r"<button[^>]*disabled[^>]*>", main)
        assert "not built yet" in plus
        [send] = re.findall(r'<button[^>]*type="submit"[^>]*>(.*?)</button>', main, re.S)
        assert re.sub(
            r"<[^>]*>", "", re.sub(r'<span aria-hidden="true">.*?</span>', "", send)
        ).strip() == ("Send")


async def test_wrd_6_three_suggestions_only_fill_the_box_and_start_no_task(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("hi"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        home = await get(server, "/", cookie)
        chips = [link.href for link in Shape(home.text).links if link.href.startswith("/?text=")]
        assert len(chips) == 3
        for chip in chips:
            page = await get(server, chip, cookie)
            assert page.status_code == 200
            assert Textareas(page.text).names == ["text"]
            assert re.search(r"<textarea[^>]*>[^<]+</textarea>", page.text)
        assert server.runtime.tasks.recent(server.runtime.user, 10) == []


async def test_wrd_6_a_filled_in_text_is_shown_as_text_in_the_box(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        page = (await get(server, "/?text=%3C%2Ftextarea%3E%3Cb%3Ex%3C%2Fb%3E", cookie)).text
        assert "<b>x</b>" not in page
        [box] = re.findall(r"<textarea[^>]*>(.*?)</textarea>", page, re.S)
        assert "&lt;/textarea&gt;&lt;b&gt;x&lt;/b&gt;" in box


async def test_wrd_6_the_home_shows_no_persons_name_only_the_devices_name_in_the_shell(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server, "kitchen-laptop")
        page = (await get(server, "/", cookie)).text
        assert "kitchen-laptop" in page
        assert "kitchen-laptop" not in main_of(page)
        assert not re.search(r"Hello,|Welcome|Good (morning|afternoon|evening)", main_of(page))


async def test_wrd_6_with_no_character_the_home_has_no_character(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        assert server.devices.set_assistant("laptop", "AgentOS", "none")
        main = main_of((await get(server, "/", cookie)).text)
        assert not any("char" in c for c in classes_in(main))
        assert "Hello there." in main


async def test_wrd_6_sign_out_stays_reachable_from_the_account_menu(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        cookie = await paired_browser(server)
        shape = Shape((await get(server, "/", cookie)).text)
        assert shape.link("Sign out").href == "/signout"


async def test_wrd_6_without_a_session_the_chat_goes_back_to_the_pairing_page(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS) as server:
        chat = await server.request("GET", "/chat", headers=with_cookie("nonsense"))
        assert (chat.status_code, chat.headers["location"]) == (303, "/")

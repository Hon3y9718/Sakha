"""Acceptance tests for the task page: states, tool rows, waiting card, profile (WRD 7-16)."""

import re
from decimal import Decimal
from pathlib import Path

import pytest

from agentos.core.models import ModelError, ToolCall
from agentos.web.pages import StatusInfo
from tests.server.harness import HANG, Server, serving
from tests.support.model import Streamed, calls, says
from tests.web.test_app import SCRIPT, Page
from tests.web.test_chat import deletion, post, send, task_id_of, task_page, waiting_request
from tests.web.test_session import OPTIONS, Forms, paired_browser
from tests.web.test_shell import SETTINGS, Shape

pytestmark = pytest.mark.anyio

STATE_WORDS = ("Running", "Waiting for you", "Done", "Failed", "Cancelled")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def main_of(page: str) -> str:
    [main] = re.findall(r'<main class="page">(.*?)</main>', page, re.S)
    return main


def panel_of(page: str) -> str:
    [panel] = re.findall(r'<aside class="panel".*?</aside>', page, re.S)
    return panel


def state_of(page: str) -> str:
    [word] = re.findall(r'<p class="state"[^>]*>(?:<[^>]*>)*([^<]+)</p>', main_of(page))
    return word.strip()


def poses(markup: str) -> list[str]:
    found = [c.split() for c in re.findall(r'class="([^"]*\bchar\b[^"]*)"', markup)]
    return [
        pose
        for c in found
        for pose in c
        if pose in ("thinking", "waiting", "done", "refused", "lost")
    ]


async def finished_task(server: Server, cookie: str, text: str = "go") -> str:
    task_id = task_id_of(await send(server, cookie, text))
    await server.ended(server.pair_directly("watcher"), task_id)
    return task_id


async def test_wrd_7_the_request_is_a_you_bubble_and_the_reply_is_plain_assistant_text(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("all tidy"), options=SETTINGS) as server:
        cookie = await paired_browser(server)
        main = main_of(
            (await task_page(server, cookie, await finished_task(server, cookie, "tidy up"))).text
        )
        [you] = re.findall(r'<div class="entry me">(.*?)</div>', main, re.S)
        assert ">You<" in you
        assert "tidy up" in you
        [reply] = re.findall(r'<div class="entry ai">(.*?)</div>', main, re.S)
        assert "all tidy" in reply


@pytest.mark.parametrize(
    ("word", "script"),
    [("Done", says("ok")), ("Failed", Streamed(says(""), (), fail=ModelError("auth")))],
)
async def test_wrd_7_a_finished_task_says_done_or_failed_as_a_word(
    tmp_path: Path, word: str, script: object
) -> None:
    async with serving(tmp_path, script, options=SETTINGS) as server:  # type: ignore[arg-type]
        cookie = await paired_browser(server)
        page = (await task_page(server, cookie, await finished_task(server, cookie))).text
        assert state_of(page) == word


async def test_wrd_7_a_running_task_says_running_and_a_cancelled_one_says_cancelled(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, HANG, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, "wait"))
        assert state_of((await task_page(server, cookie, task_id)).text) == "Running"
        await post(server, cookie, f"/task/{task_id}/cancel", {}, token_page=f"/task/{task_id}")
        await server.ended(server.pair_directly("watcher"), task_id)
        assert state_of((await task_page(server, cookie, task_id)).text) == "Cancelled"


async def test_wrd_7_a_task_waiting_for_an_approval_says_waiting_for_you(tmp_path: Path) -> None:
    target, script = deletion(tmp_path)
    async with serving(
        tmp_path / "home", *script, approvals=True, allowed=target.parent, options=SETTINGS
    ) as server:
        cookie = await paired_browser(server)
        phone = server.pair_directly("my-phone")
        task_id = task_id_of(await send(server, cookie, "clean up"))
        await waiting_request(server, phone)
        assert state_of((await task_page(server, cookie, task_id)).text) == "Waiting for you"


async def test_wrd_7_tool_output_is_in_a_labelled_plain_text_block_and_html_in_it_is_escaped(
    tmp_path: Path,
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    note = work / "<i>bold.txt"  # the tool echoes the path, so its output holds this markup
    note.write_text("x")
    async with serving(
        tmp_path / "home",
        calls(ToolCall("c1", "read_file", {"path": str(note)})),
        says("read it"),
        allowed=work,
        options=SETTINGS,
    ) as server:
        cookie = await paired_browser(server)
        page = (await task_page(server, cookie, await finished_task(server, cookie))).text
        assert Page(page).problems == []
        [row] = re.findall(r'<details class="tool"[^>]*>.*?</details>', main_of(page), re.S)[-1:]
        [block] = re.findall(r'<div class="untrusted">(.*?)</div>', row, re.S)
        assert "Plain text from read_file. Not written by AgentOS." in block
        assert "&lt;i&gt;bold.txt" in block
        assert "<i>bold" not in page


async def test_wrd_8_a_task_waiting_for_an_approval_has_a_card_that_only_links_to_review(
    tmp_path: Path,
) -> None:
    target, script = deletion(tmp_path)
    async with serving(
        tmp_path / "home", *script, approvals=True, allowed=target.parent, options=SETTINGS
    ) as server:
        cookie = await paired_browser(server)
        phone = server.pair_directly("my-phone")
        task_id = task_id_of(await send(server, cookie, "clean up"))
        await waiting_request(server, phone)
        main = main_of((await task_page(server, cookie, task_id)).text)
        [card] = re.findall(r'<section class="sys waiting".*?</section>', main, re.S)
        assert "Waiting for you" in card
        assert str(target) in card
        assert ["char", "waiting", "bob"] in [
            c.split() for c in re.findall(r'class="([^"]*)"', card)
        ]
        shape = Shape(card)
        assert [link.href for link in shape.links] == ["/approve"]
        assert shape.link("Review").href == "/approve"
        assert not re.search(r"<(form|button|input|textarea|select)\b", card)


async def test_wrd_8_with_no_character_the_card_has_none_and_a_task_not_waiting_has_no_card(
    tmp_path: Path,
) -> None:
    target, script = deletion(tmp_path)
    async with serving(
        tmp_path / "home", *script, approvals=True, allowed=target.parent, options=SETTINGS
    ) as server:
        cookie = await paired_browser(server)
        server.devices.set_assistant("laptop", "AgentOS", "none")
        phone = server.pair_directly("my-phone")
        task_id = task_id_of(await send(server, cookie, "clean up"))
        await waiting_request(server, phone)
        page = (await task_page(server, cookie, task_id)).text
        assert 'class="sys waiting"' in page
        assert poses(page) == []
    async with serving(tmp_path, says("ok"), options=SETTINGS) as server:
        cookie = await paired_browser(server)
        page = (await task_page(server, cookie, await finished_task(server, cookie))).text
        assert 'class="sys waiting"' not in page


async def test_wrd_13_the_panel_is_the_assistants_profile(tmp_path: Path) -> None:
    async with serving(tmp_path, says("ok"), options=SETTINGS) as server:
        cookie = await paired_browser(server)
        server.devices.set_assistant("laptop", "Muse", "clay")
        page = (await task_page(server, cookie, await finished_task(server, cookie))).text
        panel = panel_of(page)
        shape = Shape(panel)
        assert "Muse" in shape.said()
        assert shape.link("\u270e").href == "/settings/assistant"
        assert "Connected" in shape.said()
        tabs = re.findall(r'<input type="radio"[^>]*>', panel)
        assert len(tabs) == 4
        labels = re.findall(r"<label for=\"tab-[a-z]+\">([^<]+)</label>", panel)
        assert labels == ["Activity", "Safety", "Audit", "Devices"]


async def test_wrd_13_a_sandbox_that_does_not_work_says_needs_attention_and_links_the_status(
    tmp_path: Path,
) -> None:
    options = {**SETTINGS, "sandbox_works": False}
    async with serving(tmp_path, says("ok"), options=options) as server:
        cookie = await paired_browser(server)
        panel = panel_of(
            (await task_page(server, cookie, await finished_task(server, cookie))).text
        )
        shape = Shape(panel)
        assert shape.link("Needs attention").href == "/status"
        assert "Connected" not in shape.said()


async def test_wrd_13_the_tabs_show_activity_safety_audit_and_devices_of_this_task(
    tmp_path: Path,
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    (work / "a.txt").write_text("x")
    status = StatusInfo(
        model="m", folders=("/srv/work",), trusted=("git status",), daily_limit=Decimal("1.00")
    )
    options = {**SETTINGS, "status": status}
    async with serving(
        tmp_path / "home",
        calls(ToolCall("c1", "read_file", {"path": str(work / "a.txt")})),
        says("done"),
        allowed=work,
        options=options,
    ) as server:
        cookie = await paired_browser(server, "kitchen-laptop")
        server.pair_directly("my-phone")
        task_id = await finished_task(server, cookie)
        panel = panel_of((await task_page(server, cookie, task_id)).text)
        shape = Shape(panel)
        activity, safety, audit, devices = re.split(r'(?=<section class="tab")', panel)[1:]
        assert "read_file" in activity
        assert "/srv/work" in safety
        assert "git status" in safety
        assert "task_started" in audit
        assert "kitchen-laptop" in devices
        assert "my-phone" in devices
        assert {"/status", f"/logs?task={task_id}", "/devices"} <= {
            link.href for link in shape.links
        }


async def test_wrd_13_the_panel_only_has_a_form_while_the_task_runs_and_it_is_the_cancel_form(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, HANG, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, "wait"))
        running = panel_of((await task_page(server, cookie, task_id)).text)
        [(action, method, fields)] = Forms(running).forms
        assert (action, str(method).lower()) == (f"/task/{task_id}/cancel", "post")
        assert set(fields) == {"form_token"}
        await post(server, cookie, f"/task/{task_id}/cancel", {}, token_page=f"/task/{task_id}")
        await server.ended(server.pair_directly("watcher"), task_id)
        assert Forms(panel_of((await task_page(server, cookie, task_id)).text)).forms == []


@pytest.mark.parametrize(
    ("pose", "script"),
    [
        ("done", says("ok")),
        ("lost", Streamed(says(""), (), fail=ModelError("auth"))),
    ],
)
async def test_wrd_16_the_character_in_the_panel_follows_how_a_finished_task_ended(
    tmp_path: Path, pose: str, script: object
) -> None:
    async with serving(tmp_path, script, options=SETTINGS) as server:  # type: ignore[arg-type]
        cookie = await paired_browser(server)
        page = (await task_page(server, cookie, await finished_task(server, cookie))).text
        assert poses(panel_of(page)) == [pose]


async def test_wrd_16_the_character_is_thinking_while_running_and_refused_when_cancelled(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, HANG, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, "wait"))
        assert poses(panel_of((await task_page(server, cookie, task_id)).text)) == ["thinking"]
        await post(server, cookie, f"/task/{task_id}/cancel", {}, token_page=f"/task/{task_id}")
        await server.ended(server.pair_directly("watcher"), task_id)
        assert poses(panel_of((await task_page(server, cookie, task_id)).text)) == ["refused"]


async def test_wrd_16_with_no_character_the_panel_has_none_but_keeps_the_pencil(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("ok"), options=SETTINGS) as server:
        cookie = await paired_browser(server)
        server.devices.set_assistant("laptop", "Muse", "none")
        panel = panel_of(
            (await task_page(server, cookie, await finished_task(server, cookie))).text
        )
        assert poses(panel) == []
        assert not re.search(r'class="[^"]*\bchar\b', panel)
        assert Shape(panel).link("\u270e").href == "/settings/assistant"


async def test_wrd_16_the_top_bar_title_is_the_request_shortened(tmp_path: Path) -> None:
    long = "tidy up " * 40
    async with serving(tmp_path, says("ok"), options=SETTINGS) as server:
        cookie = await paired_browser(server)
        page = (await task_page(server, cookie, await finished_task(server, cookie, long))).text
        [title] = re.findall(r'<p class="title">([^<]*)</p>', page)
        assert title.startswith("tidy up tidy up")
        assert title.endswith("\u2026")
        assert len(title) < len(long)


async def test_wrd_16_a_running_task_has_a_hidden_connection_lost_notice_the_script_can_show(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, HANG, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, "wait"))
        page = (await task_page(server, cookie, task_id)).text
        [notice] = re.findall(r'<p id="lost"[^>]*hidden[^>]*>([^<]+)</p>', page)
        assert "Connection lost" in notice
        assert "lost" in SCRIPT.read_text()
        await post(server, cookie, f"/task/{task_id}/cancel", {}, token_page=f"/task/{task_id}")
        await server.ended(server.pair_directly("watcher"), task_id)
        assert 'id="lost"' not in (await task_page(server, cookie, task_id)).text


async def test_wrd_16_the_motion_script_is_only_on_the_task_page(tmp_path: Path) -> None:
    async with serving(tmp_path, says("ok"), options=OPTIONS) as server:
        cookie = await paired_browser(server)
        task_id = await finished_task(server, cookie)
        home = await server.request(
            "GET",
            "/",
            headers=__import__("tests.web.test_session", fromlist=["x"]).with_cookie(cookie),
        )
        assert "motion" not in home.text
        assert "motion" in (await task_page(server, cookie, task_id)).text

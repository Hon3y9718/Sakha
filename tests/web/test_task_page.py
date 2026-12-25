"""Acceptance tests for the task page: states, tool rows, waiting card, profile (WRD 7-16)."""

import html
import re
import uuid
from decimal import Decimal
from pathlib import Path

import pytest

from agentos.core.audit import Actor, AuditEvent, Outcome
from agentos.core.ids import TaskId
from agentos.core.jsonvalue import JsonObject
from agentos.core.models import ModelError, ToolCall
from agentos.core.task import Channel, Task, UserCommand
from agentos.web.pages import StatusInfo
from tests.server.harness import HANG, Server, serving
from tests.support.model import Streamed, calls, says
from tests.web.test_app import SCRIPT, Page
from tests.web.test_chat import (
    deletion,
    post,
    send,
    task_id_of,
    task_page,
    waiting_request,
    web_stream,
)
from tests.web.test_session import (
    HEADERS,
    OPTIONS,
    Forms,
    form_token,
    paired_browser,
    with_cookie,
)
from tests.web.test_shell import SETTINGS, Shape

pytestmark = pytest.mark.anyio

AGENT = Actor("agent", "AgentOS")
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


def seed(
    server: Server,
    task_id: str,
    kind: str,
    detail: JsonObject,
    outcome: Outcome = "ok",
    actor: Actor = AGENT,
) -> None:
    """Adds one record to a task's audit trail, as the agent loop would have."""
    server.runtime.audit.append(
        AuditEvent(
            uuid.uuid7(),
            server.clock.now(),
            server.runtime.user,
            TaskId.parse(task_id),
            actor,
            kind,
            outcome,
            detail,
        )
    )


def entry_of(page: str, who: str) -> str:
    """The markup of the one transcript entry whose heading is `who`."""
    parts = main_of(page).split('<div class="entry')[1:]
    [found] = [
        p for p in parts if re.search(rf'<p class="who[^"]*">{re.escape(who)} (?:<span|</p>)', p)
    ]
    return found


def kind_of(entry: str) -> str:
    return entry.split('"', 1)[0]


def badges_of(entry: str) -> list[tuple[str, str]]:
    return re.findall(r'<span class="badge (\w+)">([^<]*)</span>', entry)


def text_of(entry: str) -> str:
    [text] = re.findall(r"<pre>(.*?)</pre>", entry, re.S)
    return html.unescape(text)


def row_of(entry: str) -> tuple[str, str, str]:
    """A tool row's open attribute, its dot style and its summary."""
    [(opened, dot, summary)] = re.findall(
        r'<details class="tool"([^>]*)><summary><span class="dot ([^"]*)"[^>]*></span>'
        r'<span class="t">([^<]*)</span>',
        entry,
    )
    return opened, dot, summary


def dot_of(page: str) -> str:
    [dot] = re.findall(r'<p class="state"[^>]*><span class="dot ([^"]*)"', main_of(page))
    return dot


async def test_wrd_7_each_record_reads_as_its_own_entry_with_its_kind_and_state(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("all tidy"), options=SETTINGS) as server:
        cookie = await paired_browser(server)
        task_id = await finished_task(server, cookie, "tidy up")
        seed(server, task_id, "tool_called", {"tool": "lookup", "args": {"b": 1, "a": "\u00e9"}})
        seed(server, task_id, "tool_returned", {"tool": "lookup", "output": "fine"})
        seed(server, task_id, "tool_returned", {"tool": "other", "error": "OSError"}, "error")
        seed(server, task_id, "tool_rejected", {"tool": "rm", "reason": "nope"}, "denied")
        seed(server, task_id, "approval_requested", {"tool": "rm", "summary": "S1", "reason": "R1"})
        answer: JsonObject = {"answer": "approved", "device": "phone", "channel": "web"}
        seed(server, task_id, "approval_answered", {**answer, "comment": "c", "reason": "r"})
        seed(server, task_id, "approval_answered", {"answer": "denied"}, "denied")
        seed(server, task_id, "task_cancelled", {}, "ok", Actor("device", "laptop"))
        seed(server, task_id, "approval_requested", {"tool": "late", "summary": "S9"})
        page = (await task_page(server, cookie, task_id)).text

        called = entry_of(page, "Tool lookup")
        assert kind_of(called) == " tool"
        assert row_of(called) == ("", "idle", "Arguments")  # closed: the arguments are the detail
        assert text_of(called) == '{"a": "\u00e9", "b": 1}'  # sorted and not ASCII-escaped
        assert "Plain text sent to lookup." in called

        returned = entry_of(page, "lookup result")
        assert kind_of(returned) == " tool"
        assert row_of(returned) == (" open", "", "Output")
        assert (badges_of(returned), text_of(returned)) == ([("ok", "OK")], "fine")
        assert "Plain text from lookup. Not written by AgentOS." in returned

        failed = entry_of(page, "other result")
        assert row_of(failed) == (" open", "stop", "Error")
        assert (badges_of(failed), text_of(failed)) == ([("danger", "Error")], "OSError")

        refused = entry_of(page, "rm refused")
        assert (badges_of(refused), text_of(refused)) == ([("danger", "Refused")], "nope")

        asked = entry_of(page, "Approval needed for rm")
        assert (badges_of(asked), text_of(asked)) == ([], "S1\nR1")
        assert "/approve" not in asked  # the task is over, so there is nothing left to review

        approved = entry_of(page, "Answered by phone on web")
        assert (badges_of(approved), text_of(approved)) == ([("ok", "Approved")], "c\nr")
        denied = entry_of(page, "Answered")
        assert (badges_of(denied), "<pre>" in denied) == ([("danger", "Refused")], False)

        cancelled = entry_of(page, "Cancelled by laptop")
        assert (badges_of(cancelled), text_of(cancelled)) == ([("danger", "Cancelled")], "")

        reply = entry_of(page, "AgentOS")
        assert (kind_of(reply), badges_of(reply), text_of(reply)) == (
            " ai",
            [("ok", "Done")],
            "all tidy",
        )
        assert state_of(page) == "Done"  # an unanswered request on a finished task is not waiting
        assert 'class="sys waiting"' not in page


async def test_wrd_7_only_your_own_entry_carries_the_you_label(tmp_path: Path) -> None:
    async with serving(tmp_path, says("ok"), options=SETTINGS) as server:
        cookie = await paired_browser(server)
        page = (await task_page(server, cookie, await finished_task(server, cookie))).text
        headings = re.findall(r'<p class="who([^"]*)"', main_of(page))
        assert headings == [" visually-hidden", ""]
        assert main_of(page).count('<span class="label">You</span>') == 1


async def test_wrd_7_a_task_with_no_sender_says_you_asked(tmp_path: Path) -> None:
    async with serving(tmp_path, HANG, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        task = Task.new(
            server.runtime.user, UserCommand(Channel.CLI), "from the terminal", server.clock
        )
        server.runtime.tasks.insert(task)
        seed(server, str(task.id), "task_started", {"input": "from the terminal"})
        page = (await task_page(server, cookie, str(task.id))).text
        you = entry_of(page, "You asked")
        assert (kind_of(you), text_of(you)) == (" me", "from the terminal")


async def test_wrd_7_a_failed_or_cancelled_task_ends_with_a_red_assistant_entry(
    tmp_path: Path,
) -> None:
    async with serving(
        tmp_path, Streamed(says(""), (), fail=ModelError("auth")), HANG, options=SETTINGS
    ) as server:
        cookie = await paired_browser(server)
        failed = entry_of(
            (await task_page(server, cookie, await finished_task(server, cookie))).text, "AgentOS"
        )
        assert (kind_of(failed), badges_of(failed)) == (" ai", [("danger", "Failed")])
        task_id = task_id_of(await send(server, cookie, "wait"))
        await post(server, cookie, f"/task/{task_id}/cancel", {}, token_page=f"/task/{task_id}")
        await server.ended(server.pair_directly("watcher2"), task_id)
        cancelled = entry_of((await task_page(server, cookie, task_id)).text, "AgentOS")
        assert (kind_of(cancelled), badges_of(cancelled), text_of(cancelled)) == (
            " ai",
            [("danger", "Cancelled")],
            "The task was cancelled.",
        )


@pytest.mark.parametrize(
    ("dot", "script"),
    [("", says("ok")), ("stop", Streamed(says(""), (), fail=ModelError("auth")))],
)
async def test_wrd_7_the_state_dot_of_a_finished_task_is_plain_when_done_and_stopped_when_failed(
    tmp_path: Path, dot: str, script: object
) -> None:
    async with serving(tmp_path, script, options=SETTINGS) as server:  # type: ignore[arg-type]
        cookie = await paired_browser(server)
        page = (await task_page(server, cookie, await finished_task(server, cookie))).text
        assert dot_of(page) == dot


async def test_wrd_8_the_card_follows_the_latest_unanswered_request_and_goes_when_it_is_answered(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, HANG, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, "wait"))
        before = (await task_page(server, cookie, task_id)).text
        assert (state_of(before), dot_of(before)) == ("Running", "run")
        seed(
            server, task_id, "approval_requested", {"tool": "rm1", "summary": "S1", "reason": "R1"}
        )
        seed(server, task_id, "approval_answered", {"answer": "approved"})
        seed(
            server, task_id, "approval_requested", {"tool": "rm2", "summary": "S2", "reason": "R2"}
        )
        waiting = (await task_page(server, cookie, task_id)).text
        assert (state_of(waiting), dot_of(waiting)) == ("Waiting for you", "wait")
        [card] = re.findall(r'<section class="sys waiting".*?</section>', waiting, re.S)
        assert re.findall(r"<p>(.*?)</p>", card, re.S) == ["S2\\nR2"]
        assert poses(panel_of(waiting)) == ["waiting"]
        asked = entry_of(waiting, "Approval needed for rm2")
        assert '<a href="/approve">Review in Approvals</a>' in asked
        seed(server, task_id, "approval_answered", {"answer": "denied"}, "denied")
        answered = (await task_page(server, cookie, task_id)).text
        assert (state_of(answered), dot_of(answered)) == ("Running", "run")
        assert 'class="sys waiting"' not in answered
        await post(server, cookie, f"/task/{task_id}/cancel", {}, token_page=f"/task/{task_id}")
        cancelled = (await task_page(server, cookie, task_id)).text
        assert dot_of(cancelled) == "idle"


async def test_wrd_13_the_safety_tab_lists_the_folders_and_trusted_commands(
    tmp_path: Path,
) -> None:
    status = StatusInfo(
        model="m", folders=("/srv/work",), trusted=("git status", "ls"), daily_limit=Decimal("1.00")
    )
    async with serving(tmp_path, says("ok"), options={**SETTINGS, "status": status}) as server:
        cookie = await paired_browser(server)
        panel = panel_of(
            (await task_page(server, cookie, await finished_task(server, cookie))).text
        )
        assert "<h3>Folders granted</h3><p>/srv/work</p>" in panel
        assert "<h3>Trusted commands</h3><p>2 shell commands: git status, ls</p>" in panel
        assert '<p class="connection">Connected</p>' in panel


async def test_wrd_13_a_task_with_no_tools_and_a_bare_setup_says_so_in_the_panel(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("ok"), options=SETTINGS) as server:
        cookie = await paired_browser(server)
        panel = panel_of(
            (await task_page(server, cookie, await finished_task(server, cookie))).text
        )
        assert '<h3>Tool calls</h3><p class="muted">No tool calls yet.</p>' in panel
        assert "<h3>Folders granted</h3><p>no folder is allowed</p>" in panel
        assert "<h3>Trusted commands</h3><p>none</p>" in panel


async def test_wrd_13_the_activity_tab_lists_each_tool_the_task_called_once_per_call(
    tmp_path: Path,
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    (work / "a.txt").write_text("x")
    async with serving(
        tmp_path / "home",
        calls(ToolCall("c1", "read_file", {"path": str(work / "a.txt")})),
        says("done"),
        allowed=work,
        options=SETTINGS,
    ) as server:
        cookie = await paired_browser(server)
        panel = panel_of(
            (await task_page(server, cookie, await finished_task(server, cookie))).text
        )
        [activity] = re.findall(
            r'<section class="tab" id="pane-activity">(.*?)</section>', panel, re.S
        )
        assert re.findall(r"<li>(.*?)</li>", activity) == ["read_file"]


async def test_wrd_13_the_audit_tab_shows_the_audit_lines_as_text_only(tmp_path: Path) -> None:
    async with serving(tmp_path, says("ok"), options=SETTINGS) as server:
        cookie = await paired_browser(server)
        task_id = await finished_task(server, cookie)
        seed(server, task_id, "tool_rejected", {"tool": "<b>x</b>", "note": "a\u202eb"}, "denied")
        panel = panel_of((await task_page(server, cookie, task_id)).text)
        [audit] = re.findall(r'<section class="tab" id="pane-audit">(.*?)</section>', panel, re.S)
        [line] = [t for t in re.findall(r"<li>(.*?)</li>", audit) if "tool_rejected" in t]
        assert "&lt;b&gt;x&lt;/b&gt;" in line
        assert "<b>" not in audit
        assert "\u202e" not in audit


async def test_wrd_6_an_unknown_task_has_its_own_not_found_page_on_the_signed_in_shell(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("ok"), options=SETTINGS) as server:
        cookie = await paired_browser(server)
        page = await server.request("GET", "/task/nope", headers=with_cookie(cookie))
        assert page.status_code == 404
        assert "<h1>No such task</h1>" in page.text
        assert "<p>There is no task with that address.</p>" in page.text
        assert "New task" in page.text  # still the signed-in shell
        chat = await server.request("GET", "/chat", headers=with_cookie(cookie))
        token = form_token(chat, "/chat")
        gone = await post(server, cookie, "/task/nope/cancel", {}, token=token)
        assert gone.status_code == 404
        assert "<h1>No such task</h1>" in gone.text
        assert "New task" in gone.text


async def test_wrd_6_a_task_that_is_refused_says_so_on_the_signed_in_shell(tmp_path: Path) -> None:
    async with serving(tmp_path, says("ok"), options=SETTINGS) as server:
        cookie = await paired_browser(server)
        refused = await send(server, cookie, "  ")
        assert refused.status_code == 400
        assert "<h1>The task was not sent</h1>" in refused.text
        assert "New task" in refused.text


async def test_wrd_6_every_redirect_of_the_chat_is_not_stored_by_the_browser(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, HANG, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        sent = await send(server, cookie, "wait")
        task_id = task_id_of(sent)
        signed_out = await server.request("GET", "/chat", headers=HEADERS)
        cancel = await post(
            server, cookie, f"/task/{task_id}/cancel", {}, token_page=f"/task/{task_id}"
        )
        assert cancel.headers["location"] == f"/task/{task_id}"
        for response in (sent, signed_out, cancel):
            assert response.headers["cache-control"] == "no-store"


async def test_wrd_12_a_stream_asked_for_with_no_starting_point_still_opens(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, HANG, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, "wait"))
        stream = await web_stream(server, cookie, task_id)
        assert stream.status == 200
        await stream.close()
        await server.request("POST", f"/tasks/{task_id}/cancel", server.pair_directly("script"))


async def test_wrd_7_an_answered_request_never_says_waiting_and_the_open_one_does(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, HANG, options=SETTINGS) as server:
        cookie = await paired_browser(server)
        task_id = task_id_of(await send(server, cookie, "wait"))
        seed(server, task_id, "approval_requested", {"tool": "first", "summary": "S1"})
        seed(server, task_id, "approval_answered", {"answer": "denied"}, "denied")
        seed(server, task_id, "approval_requested", {"tool": "second", "summary": "S2"})
        page = (await task_page(server, cookie, task_id)).text
        assert badges_of(entry_of(page, "Approval needed for first")) == []
        assert badges_of(entry_of(page, "Approval needed for second")) == [("warn", "Waiting")]

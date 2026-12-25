"""Acceptance tests for the approval sheet and its answered states (WRD 9, 12 and 16)."""

import uuid
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

import pytest

from agentos.core.approval import ApprovalAnswer, ApprovalRequest
from agentos.core.ids import TaskId, UserId
from tests.server.harness import Server, serving
from tests.web.test_approvals import (
    OPTIONS,
    PHONE,
    answer,
    asked,
    confirmation_of,
    followed,
    listing,
    pending_list,
    review,
)
from tests.web.test_session import paired_browser, with_cookie

pytestmark = pytest.mark.anyio

_VOID = {"input", "meta", "link", "br", "hr", "img"}


@dataclass
class Node:
    tag: str
    attrs: dict[str, str | None]
    up: tuple[Node, ...]
    text: str = ""

    @property
    def classes(self) -> list[str]:
        return (self.attrs.get("class") or "").split()

    def inside(self, other: Node) -> bool:
        return any(a is other for a in self.up)


class Dom(HTMLParser):
    """Every element with its ancestors and the text directly inside it."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.nodes: list[Node] = []
        self._stack: list[Node] = []
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, dict(attrs), tuple(self._stack))
        self.nodes.append(node)
        if tag not in _VOID:
            self._stack.append(node)

    def handle_endtag(self, tag: str) -> None:
        while self._stack:
            if self._stack.pop().tag == tag:
                return

    def handle_data(self, data: str) -> None:
        for node in self._stack:
            node.text += data

    def all(self, tag: str) -> list[Node]:
        return [n for n in self.nodes if n.tag == tag]

    @property
    def dialog(self) -> Node:
        [found] = [n for n in self.nodes if n.attrs.get("role") == "dialog"]
        return found

    def within(self, tag: str) -> list[Node]:
        dialog = self.dialog
        return [n for n in self.all(tag) if n.inside(dialog)]


async def both_steps(
    server: Server, cookie: str, summary: str = "delete /work/old.txt"
) -> list[Dom]:
    request, _ = await asked(server, summary)
    return [
        Dom((await listing(server, cookie)).text),
        Dom((await review(server, cookie, request)).text),
    ]


# WRD 9


async def test_wrd_9_both_steps_are_a_modal_dialog_named_by_its_heading_with_a_step_label(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        one, two = await both_steps(server, cookie)
        for dom, label in ((one, "Step 1 of 2"), (two, "Step 2 of 2")):
            dialog = dom.dialog
            assert dialog.attrs["aria-modal"] == "true"
            [heading] = [h for h in dom.within("h1") if h.attrs.get("id")]
            assert dialog.attrs["aria-labelledby"] == heading.attrs["id"]
            assert label in " ".join(dialog.text.split())


async def test_wrd_9_the_sheet_shows_the_facts_the_exact_action_and_the_reason(
    tmp_path: Path,
) -> None:
    long_action = "rm -rf " + "/long/path/" * 200 + "<script>alert(1)</script>"
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        for dom in await both_steps(server, cookie, long_action):
            dialog = dom.dialog
            [block] = [n for n in dom.within("pre") if "exact" in n.classes]
            assert block.text == long_action
            assert any("untrusted" in n.classes for n in block.up if n.inside(dialog))
            assert not dom.within("script")
        one = (await both_steps(server, cookie))[0]
        said = " ".join(one.dialog.text.split())
        for part in ("Action", "delete_file for main", "Task", "Asked at", "deletes a file"):
            assert part in said


async def test_wrd_9_refuse_is_the_first_button_and_the_only_autofocus(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        for dom in await both_steps(server, cookie):
            buttons = dom.within("button")
            assert buttons[0].text.strip() == "Refuse"
            assert "refuse" in buttons[0].classes
            focused = [n for n in dom.nodes if "autofocus" in n.attrs]
            assert focused == [buttons[0]]


async def test_wrd_9_the_approve_buttons_never_take_the_primary_style(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        for dom, label in zip(
            await both_steps(server, cookie),
            ("Review to approve", "Approve this exact action"),
            strict=True,
        ):
            [forward] = [b for b in dom.within("button") if b.text.strip() == label]
            assert "approve" in forward.classes
            assert all("primary" not in n.classes for n in dom.nodes if n.inside(dom.dialog))


async def test_wrd_9_no_character_and_no_script_inside_the_sheet(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        for dom in await both_steps(server, cookie):
            dialog = dom.dialog
            assert not [n for n in dom.nodes if n.inside(dialog) and "char" in n.classes]
            assert not [n for n in dom.nodes if n.inside(dialog) and n.tag == "script"]


async def test_wrd_9_one_request_is_in_the_sheet_and_the_rest_wait_behind_it(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        first, _ = await asked(server, "delete /work/one.txt", agent="first")
        await asked(server, "delete /work/two.txt", agent="second")
        dom = Dom((await listing(server, cookie)).text)
        assert [n.text for n in dom.within("pre")] == ["delete /work/one.txt"]
        assert dom.dialog.attrs["aria-labelledby"] == f"ask-{first.id}"
        behind = [h for h in dom.all("h2") if "second" in h.text]
        assert behind
        assert not behind[0].inside(dom.dialog)
        assert len(dom.all("form")) == 1


async def test_wrd_9_the_steps_keep_their_forms_fields_and_the_one_time_confirmation(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, decision = await asked(server)
        step_two = await review(server, cookie, request)
        names = {n.attrs.get("name") for n in Dom(step_two.text).within("input")}
        assert {"form_token", "confirmation", "comment"} <= names
        done = await answer(server, cookie, request, "approve", confirmation_of(step_two))
        assert done.headers["location"] == "/approve?done=approve"
        assert (await decision).answer is ApprovalAnswer.APPROVED


# WRD 12


async def test_wrd_12_an_empty_list_shows_the_idle_character_unless_the_device_has_none(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        dom = Dom((await listing(server, cookie)).text)
        [empty] = [n for n in dom.nodes if "empty" in n.classes]
        assert "Nothing is waiting for you" in empty.text
        assert [n for n in dom.nodes if n.inside(empty) and "char" in n.classes]
        assert not [n for n in dom.nodes if n.inside(empty) and n.tag == "script"]

        for character, shown in (("none", 0), ("clay", 1)):
            assert server.devices.set_assistant("laptop", "AgentOS", character)
            dom = Dom((await listing(server, cookie)).text)
            [empty] = [n for n in dom.nodes if "empty" in n.classes]
            assert "Nothing is waiting for you" in empty.text
            assert len([n for n in dom.nodes if n.inside(empty) and "char" in n.classes]) == shown


# WRD 16


async def test_wrd_16_after_an_answer_a_plain_card_names_the_result(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        for choice, word in (("approve", "Approved"), ("refuse", "Refused")):
            request, _ = await asked(server)
            confirmation = confirmation_of(await review(server, cookie, request))
            done = await answer(server, cookie, request, choice, confirmation)
            dom = Dom((await followed(server, cookie, done)).text)
            [card] = [n for n in dom.nodes if "answered" in n.classes]
            assert word in card.text
            assert card.attrs["role"] == "status"
            assert not [n for n in dom.nodes if n.inside(card) and "char" in n.classes]
        assert not [n for n in dom.nodes if n.attrs.get("role") == "dialog"]


async def test_wrd_16_an_answer_given_elsewhere_first_is_the_same_kind_of_card(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, _ = await asked(server)
        server.pending.answer(request.id, PHONE, ApprovalAnswer.DENIED)  # type: ignore[union-attr]
        late = await answer(server, cookie, request, "refuse")
        assert late.status_code == 409
        [card] = [n for n in Dom(late.text).nodes if "answered" in n.classes]
        assert "already answered" in card.text
        assert "phone" in card.text


async def test_wrd_9_a_lone_request_has_a_sheet_and_no_empty_state_or_waiting_entries(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        await asked(server)
        dom = Dom((await listing(server, cookie)).text)
        assert dom.dialog
        assert not [n for n in dom.nodes if "empty" in n.classes]
        assert not [n for n in dom.nodes if "entry" in n.classes]


async def test_wrd_9_each_waiting_entry_is_labelled_by_its_own_request(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        await asked(server, "delete /work/one.txt", agent="first")
        second, _ = await asked(server, "delete /work/two.txt", agent="second")
        dom = Dom((await listing(server, cookie)).text)
        [entry] = [n for n in dom.nodes if "entry" in n.classes]
        assert entry.attrs["aria-labelledby"] == f"ask-{second.id}"
        [heading] = [h for h in dom.all("h2") if h.inside(entry)]
        assert heading.attrs["id"] == f"ask-{second.id}"


async def test_wrd_9_the_review_step_lists_only_the_other_waiting_requests_behind_it(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        await asked(server, "delete /work/one.txt", agent="first")
        second, _ = await asked(server, "delete /work/two.txt", agent="second")
        await asked(server, "delete /work/three.txt", agent="third")
        dom = Dom((await review(server, cookie, second)).text)
        assert [n.text for n in dom.within("pre")] == ["delete /work/two.txt"]
        behind = [h.text for h in dom.all("h2") if not h.inside(dom.dialog)]
        assert len(behind) == 2
        assert "first" in behind[0]
        assert "third" in behind[1]


async def test_wrd_16_the_card_shows_only_after_an_answer_and_the_notice_is_not_doubled(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        for word in ("", "approved", "<b>Refused.</b>"):
            plain = (
                await server.request("GET", f"/approve?done={word}", headers=with_cookie(cookie))
            ).text
            assert not [n for n in Dom(plain).nodes if "answered" in n.classes]
        assert not [
            n for n in Dom((await listing(server, cookie)).text).nodes if "answered" in n.classes
        ]
        request, _ = await asked(server)
        done = await answer(server, cookie, request, "refuse")
        shown = (await followed(server, cookie, done)).text
        assert len([n for n in Dom(shown).nodes if "answered" in n.classes]) == 1
        assert shown.count("Refused.") == 1


@pytest.mark.parametrize("known", [False, True])
async def test_wrd_16_a_request_that_is_gone_shows_a_notice_and_not_the_answered_card(
    tmp_path: Path, known: bool
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, decision = await asked(server)
        if known:
            server.pending.cancel_all()  # type: ignore[union-attr]
            await decision
        else:
            request = ApprovalRequest(
                uuid.uuid7(), TaskId.new(), UserId.local(), "delete_file", "x", "y"
            )
        response = await answer(server, cookie, request, "refuse")
        assert response.status_code == (409 if known else 404)
        dom = Dom(response.text)
        assert not [n for n in dom.nodes if "answered" in n.classes]
        [notice] = [n for n in dom.nodes if "notice" in n.classes]
        assert notice.text.strip()


async def test_wrd_16_the_answer_is_never_cached(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, _ = await asked(server)
        done = await answer(server, cookie, request, "refuse")
        assert done.status_code == 303
        assert done.headers["cache-control"] == "no-store"


async def test_wrd_9_while_the_sheet_is_open_the_page_behind_it_cannot_be_reached(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        assert " inert" not in (await listing(server, cookie)).text
        await asked(server)
        behind, sheet = (await listing(server, cookie)).text.split('<section class="sheet"', 1)
        assert '<div class="app" inert>' in behind
        assert "inert" not in sheet

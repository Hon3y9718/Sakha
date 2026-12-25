"""Acceptance tests for the approvals pages (WEB 15, 16, 17 and 23 for approve and refuse)."""

import asyncio
import tempfile
import uuid
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.core.approval import (
    ApprovalAnswer,
    ApprovalDecision,
    ApprovalRequest,
    UserChannel,
)
from agentos.core.audit import AuditEvent
from agentos.core.ids import TaskId, UserId
from agentos.core.models import ModelResponse, ToolCall
from agentos.core.pending import Answerer, AnswerResult, PendingApprovals
from agentos.core.time import Timestamp
from agentos.web.guard import WebSettings
from tests.server.harness import KEY, T0, Server, serving
from tests.support.clock import FixedClock
from tests.support.model import calls, says
from tests.web.test_session import form_token, paired_browser, with_cookie

pytestmark = pytest.mark.anyio

OPTIONS = {"web": WebSettings("127.0.0.1", 8765)}
HOST = {"Host": "127.0.0.1:8765"}
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
PHONE = Answerer(UserId.local(), UserChannel.PHONE, "umesh-phone")
EXPIRES = "2025-12-17 19:48:20 UTC"  # T0 plus the default 15 minutes


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Button:
    def __init__(self, attrs: dict[str, str | None], text: str = "") -> None:
        self.attrs = attrs
        self.text = text


class Approvals(HTMLParser):
    """The forms (with their buttons and hidden fields), the `pre` blocks and the text."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.forms: list[tuple[str, list[Button], dict[str, str]]] = []
        self.pre: list[str] = []
        self.text: list[str] = []
        self._in: str | None = None
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "form":
            self.forms.append((values.get("action") or "", [], {}))
        if tag == "button" and self.forms:
            self.forms[-1][1].append(Button(values))
        if tag == "input" and self.forms:
            self.forms[-1][2][values.get("name") or ""] = values.get("value") or ""
        if tag in ("button", "pre"):
            self._in = tag
            if tag == "pre":
                self.pre.append("")

    def handle_endtag(self, tag: str) -> None:
        if tag == self._in:
            self._in = None

    def handle_data(self, data: str) -> None:
        self.text.append(data)
        if self._in == "button":
            self.forms[-1][1][-1].text += data
        if self._in == "pre":
            self.pre[-1] += data

    @property
    def said(self) -> str:
        return " ".join("".join(self.text).split())


def pending_list() -> PendingApprovals:
    return PendingApprovals(FixedClock(Timestamp(T0)))


def ask(
    pending: PendingApprovals, summary: str = "delete /work/old.txt", agent: str = "main"
) -> tuple[ApprovalRequest, asyncio.Future[ApprovalDecision]]:
    request = ApprovalRequest(
        uuid.uuid7(), TaskId.new(), UserId.local(), "delete_file", summary, "deletes a file", agent
    )
    return request, asyncio.ensure_future(pending.request(request))


async def asked(
    server: Server, summary: str = "delete /work/old.txt", agent: str = "main"
) -> tuple[ApprovalRequest, asyncio.Future[ApprovalDecision]]:
    assert server.pending is not None
    found = ask(server.pending, summary, agent)
    await asyncio.sleep(0)
    return found


async def token_for(server: Server, cookie: str) -> str:
    """The form token of this browser's session, as the sign-out view's form carries it."""
    return form_token(
        await server.request("GET", "/signout", headers=with_cookie(cookie)), "/signout"
    )


async def listing(server: Server, cookie: str) -> httpx.Response:
    return await server.request("GET", "/approve", headers=with_cookie(cookie))


async def post(server: Server, cookie: str, path: str, fields: dict[str, str]) -> httpx.Response:
    return await server.request(
        "POST",
        path,
        content=urlencode(fields).encode(),
        headers={**with_cookie(cookie), **FORM},
    )


async def review(server: Server, cookie: str, request: ApprovalRequest) -> httpx.Response:
    token = await token_for(server, cookie)
    return await post(server, cookie, f"/approve/{request.id}/review", {"form_token": token})


def confirmation_of(step_two: httpx.Response) -> str:
    [(_, _, fields)] = Approvals(step_two.text).forms
    assert fields["confirmation"]
    return fields["confirmation"]


async def answer(
    server: Server,
    cookie: str,
    request: ApprovalRequest,
    choice: str,
    confirmation: str | None = None,
    comment: str = "",
) -> httpx.Response:
    token = await token_for(server, cookie)
    fields = {"form_token": token, "choice": choice, "comment": comment}
    if confirmation is not None:
        fields["confirmation"] = confirmation
    return await post(server, cookie, f"/approve/{request.id}/answer", fields)


async def followed(server: Server, cookie: str, response: httpx.Response) -> httpx.Response:
    return await server.request("GET", response.headers["location"], headers=with_cookie(cookie))


async def approved_through_two_steps(
    server: Server, cookie: str, request: ApprovalRequest
) -> httpx.Response:
    confirmation = confirmation_of(await review(server, cookie, request))
    return await answer(server, cookie, request, "approve", confirmation)


# WEB 15


async def test_web_15_the_list_shows_the_whole_request_and_nothing_can_run_script(
    tmp_path: Path,
) -> None:
    long_action = "rm -rf " + "/very/long/path/" * 300 + f"<script>alert(1)</script> {KEY}"
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        await asked(server, long_action, agent="researcher")
        page = Approvals((await listing(server, cookie)).text)
        [shown] = page.pre
        assert shown.startswith("rm -rf /very/long/path/")
        assert shown.count("/very/long/path/") == 300
        assert "<script>alert(1)</script>" in shown  # shown as text, not run
        assert KEY not in shown
        for part in ("researcher", "delete_file", "deletes a file", EXPIRES):
            assert part in page.said


async def test_web_15_step_one_has_refuse_first_and_focused_and_no_approve(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, _ = await asked(server)
        [(action, buttons, _)] = Approvals((await listing(server, cookie)).text).forms
        assert action == f"/approve/{request.id}/answer"
        refuse, more = buttons
        assert (refuse.text, refuse.attrs["value"], "autofocus" in refuse.attrs) == (
            "Refuse",
            "refuse",
            True,
        )
        assert refuse.attrs["type"] == "submit"
        assert more.text == "Review to approve"
        assert "autofocus" not in more.attrs
        assert "approve" not in {b.attrs.get("value") for b in buttons}


async def test_web_15_step_two_shows_the_action_again_with_refuse_first_and_approve_a_click(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, _ = await asked(server, "delete /work/old.txt")
        step_two = await review(server, cookie, request)
        assert step_two.status_code == 200
        page = Approvals(step_two.text)
        assert page.pre == ["delete /work/old.txt"]
        [(action, buttons, _)] = page.forms
        assert action == f"/approve/{request.id}/answer"
        refuse, approve = buttons
        assert (refuse.text, refuse.attrs["value"], "autofocus" in refuse.attrs) == (
            "Refuse",
            "refuse",
            True,
        )
        assert approve.attrs["value"] == "approve"
        assert "autofocus" not in approve.attrs
        assert "exact" in approve.text.lower()


async def test_web_15_looking_changes_nothing(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, decision = await asked(server)
        await listing(server, cookie)
        got = await server.request(
            "GET", f"/approve/{request.id}/review", headers=with_cookie(cookie)
        )
        assert got.status_code == 405
        assert [r.id for r in server.pending.pending()] == [request.id]  # type: ignore[union-attr]
        assert not decision.done()


async def test_web_15_without_a_session_there_is_no_list_to_see(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        await asked(server)
        response = await server.request("GET", "/approve", headers=HOST)
        assert (response.status_code, response.headers["location"]) == (303, "/")
        assert "delete" not in response.text


async def test_web_15_a_refusal_can_carry_a_comment(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server, "laptop")
        request, decision = await asked(server)
        response = await answer(server, cookie, request, "refuse", comment="not today")
        assert (response.status_code, response.headers["location"]) == (
            303,
            "/approve?done=refuse",
        )
        assert "Refused." in Approvals((await followed(server, cookie, response)).text).said
        assert await decision == ApprovalDecision(
            ApprovalAnswer.DENIED, UserId.local(), UserChannel.WEB, "not today", "laptop"
        )


async def test_web_15_a_comment_that_hides_text_is_not_accepted_and_nothing_is_answered(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, decision = await asked(server)
        response = await answer(server, cookie, request, "refuse", comment="no\u202e")
        assert response.status_code == 400
        assert not decision.done()


async def test_web_15_an_empty_list_says_nothing_is_waiting_and_marks_its_page(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        empty = await listing(server, cookie)
        assert "Nothing is waiting" in Approvals(empty.text).said
        assert 'data-page="approvals"' in empty.text
        request, _ = await asked(server)
        assert 'data-page="approvals"' in (await review(server, cookie, request)).text


async def test_web_15_only_the_list_is_read_with_get_and_only_the_two_steps_are_posted(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, decision = await asked(server)
        token = await token_for(server, cookie)
        wrong = await post(server, cookie, "/approve", {"form_token": token, "choice": "refuse"})
        assert wrong.status_code == 405
        for path in ("review", "answer"):
            got = await server.request(
                "GET", f"/approve/{request.id}/{path}", headers=with_cookie(cookie)
            )
            assert got.status_code == 405
        assert not decision.done()


async def test_web_15_a_post_without_a_session_goes_back_to_pairing(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        request, decision = await asked(server)
        for path in ("review", "answer"):
            response = await server.request(
                "POST",
                f"/approve/{request.id}/{path}",
                content=b"choice=refuse",
                headers={**HOST, **FORM},
            )
            assert (response.status_code, response.headers["location"]) == (303, "/")
        assert not decision.done()


async def test_web_15_a_refusal_without_a_comment_field_has_no_comment(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, decision = await asked(server)
        fields = {"form_token": await token_for(server, cookie), "choice": "refuse"}
        await post(server, cookie, f"/approve/{request.id}/answer", fields)
        assert (await decision).comment is None


async def test_web_15_reviewing_a_request_that_is_gone_says_so(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, _ = await asked(server)
        assert server.pending is not None
        server.pending.answer(request.id, PHONE, ApprovalAnswer.DENIED)
        gone = await review(server, cookie, request)
        assert gone.status_code == 409
        assert "phone" in Approvals(gone.text).said
        assert Approvals(gone.text).forms == []


# WEB 16


async def test_web_16_an_approval_through_both_steps_is_answered_on_the_web_channel(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server, "laptop")
        request, decision = await asked(server)
        response = await approved_through_two_steps(server, cookie, request)
        assert (response.status_code, response.headers["location"]) == (
            303,
            "/approve?done=approve",
        )
        assert "pproved" in Approvals((await followed(server, cookie, response)).text).said
        assert await decision == ApprovalDecision(
            ApprovalAnswer.APPROVED, UserId.local(), UserChannel.WEB, None, "laptop"
        )


async def refused_with(
    server: Server, response: httpx.Response, decision: asyncio.Future[ApprovalDecision]
) -> None:
    assert response.status_code == 403
    assert response.headers["cache-control"] == "no-store"
    assert "confirm" in Approvals(response.text).said.lower()
    assert server.pending is not None
    assert len(server.pending.pending()) == 1
    assert not decision.done()


async def test_web_16_approving_without_a_confirmation_answers_nothing(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, decision = await asked(server)
        await refused_with(server, await answer(server, cookie, request, "approve"), decision)


async def test_web_16_a_review_without_the_confirmation_sent_back_answers_nothing(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, decision = await asked(server)
        await review(server, cookie, request)
        await refused_with(server, await answer(server, cookie, request, "approve"), decision)


async def test_web_16_reviewing_another_request_keeps_the_first_confirmation(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        one, first = await asked(server, "delete one")
        two, _ = await asked(server, "delete two")
        confirmation = confirmation_of(await review(server, cookie, one))
        await review(server, cookie, two)
        assert (await answer(server, cookie, one, "approve", confirmation)).status_code == 303
        assert (await first).answer is ApprovalAnswer.APPROVED


async def test_web_16_a_confirmation_works_once(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, decision = await asked(server)
        confirmation = confirmation_of(await review(server, cookie, request))
        # a wrong try uses it up
        await answer(server, cookie, request, "approve", "wrong")
        await refused_with(
            server, await answer(server, cookie, request, "approve", confirmation), decision
        )


async def test_web_16_a_second_review_replaces_the_first_confirmation(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, decision = await asked(server)
        first = confirmation_of(await review(server, cookie, request))
        second = confirmation_of(await review(server, cookie, request))
        assert first != second
        await refused_with(
            server, await answer(server, cookie, request, "approve", first), decision
        )


async def test_web_16_a_confirmation_for_another_request_does_not_approve(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        one, first = await asked(server, "delete one")
        two, second = await asked(server, "delete two")
        confirmation = confirmation_of(await review(server, cookie, one))
        response = await answer(server, cookie, two, "approve", confirmation)
        assert response.status_code == 403
        assert not first.done()
        assert not second.done()


async def test_web_16_a_confirmation_from_another_device_does_not_approve(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        laptop = await paired_browser(server, "laptop")
        tablet = await paired_browser(server, "tablet")
        request, decision = await asked(server)
        confirmation = confirmation_of(await review(server, laptop, request))
        response = await answer(server, tablet, request, "approve", confirmation)
        await refused_with(server, response, decision)
        # the laptop's own confirmation was not spent by the other device's try
        assert (await answer(server, laptop, request, "approve", confirmation)).status_code == 303


async def test_web_16_a_confirmation_does_not_survive_the_request_changing_state(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, decision = await asked(server)
        confirmation = confirmation_of(await review(server, cookie, request))
        assert (
            server.pending.answer(  # type: ignore[union-attr]
                request.id, PHONE, ApprovalAnswer.DENIED
            )
            is AnswerResult.ACCEPTED
        )
        response = await answer(server, cookie, request, "approve", confirmation)
        assert response.status_code == 409
        assert (await decision).answer is ApprovalAnswer.DENIED


async def test_web_16_a_wrong_form_token_answers_nothing(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, decision = await asked(server)
        confirmation = confirmation_of(await review(server, cookie, request))
        fields = {"form_token": "x", "choice": "approve", "confirmation": confirmation}
        response = await post(server, cookie, f"/approve/{request.id}/answer", fields)
        assert response.status_code == 403
        assert not decision.done()


@settings(max_examples=10, deadline=None)
@given(st.lists(st.text(max_size=80), min_size=1, max_size=4))
def test_web_16_any_token_but_the_issued_one_is_refused(tokens: list[str]) -> None:
    async def go() -> None:
        with tempfile.TemporaryDirectory() as folder:
            async with serving(Path(folder), options=OPTIONS, pending=pending_list()) as server:
                cookie = await paired_browser(server)
                request, decision = await asked(server)
                for token in tokens:
                    issued = confirmation_of(await review(server, cookie, request))
                    if token == issued:
                        continue
                    response = await answer(server, cookie, request, "approve", token)
                    assert response.status_code == 403
                    assert not decision.done()

    asyncio.run(go())


# WEB 17


async def test_web_17_an_answer_given_elsewhere_first_wins_and_the_page_says_where(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, decision = await asked(server)
        confirmation = confirmation_of(await review(server, cookie, request))
        assert (
            server.pending.answer(  # type: ignore[union-attr]
                request.id, PHONE, ApprovalAnswer.DENIED
            )
            is AnswerResult.ACCEPTED
        )
        response = await answer(server, cookie, request, "approve", confirmation)
        assert response.status_code == 409
        assert "phone" in Approvals(response.text).said
        refused = await answer(server, cookie, request, "refuse")
        assert refused.status_code == 409
        assert (await decision).channel is UserChannel.PHONE


async def test_web_17_a_second_answer_from_the_web_says_it_was_answered_on_the_web(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, decision = await asked(server)
        await answer(server, cookie, request, "refuse")
        again = await answer(server, cookie, request, "refuse", comment="again")
        assert again.status_code == 409
        assert "web" in Approvals(again.text).said
        assert (await decision).comment is None


async def test_web_17_a_request_that_expired_or_was_cancelled_says_so(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, decision = await asked(server)
        assert server.pending is not None
        server.pending.cancel_all()
        assert (await decision).answer is ApprovalAnswer.CANCELLED
        response = await answer(server, cookie, request, "refuse")
        assert response.status_code == 409
        assert "expired" in Approvals(response.text).said


async def test_web_17_an_unknown_request_changes_nothing_and_says_so(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        other, decision = await asked(server)
        missing = ApprovalRequest(
            uuid.uuid7(), TaskId.new(), UserId.local(), "delete_file", "x", "y"
        )
        response = await answer(server, cookie, missing, "refuse")
        assert response.status_code == 404
        assert not decision.done()
        assert other.id in {r.id for r in server.pending.pending()}  # type: ignore[union-attr]
        garbled = await post(
            server,
            cookie,
            "/approve/not-an-id/answer",
            {"form_token": await token_for(server, cookie), "choice": "refuse"},
        )
        assert garbled.status_code == 404


async def test_web_17_the_list_drops_what_another_channel_answered(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, _ = await asked(server)
        assert (
            server.pending.answer(  # type: ignore[union-attr]
                request.id, PHONE, ApprovalAnswer.APPROVED
            )
            is AnswerResult.ACCEPTED
        )
        assert Approvals((await listing(server, cookie)).text).forms == []


# WEB 17 and 23: through the real agent loop and its audit log


async def sent(server: Server, token: str) -> str:
    response = await server.request(
        "POST", "/tasks", token, json={"text": "clean up"}, headers=HOST
    )
    assert response.status_code == 202, response.text
    return str(response.json()["id"])


async def finished(server: Server, token: str, task_id: str) -> None:
    for _ in range(500):
        task = await server.request("GET", f"/tasks/{task_id}", token, headers=HOST)
        if task.json()["status"] != "running":
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the task never ended")


def sent_for_approval(summary_path: Path) -> tuple[ModelResponse, ModelResponse]:
    return (
        calls(ToolCall("c1", "delete_file", {"path": str(summary_path)})),
        says("all done"),
    )


async def pending_request(server: Server) -> ApprovalRequest:
    assert server.pending is not None
    for _ in range(500):
        if found := server.pending.pending():
            return found[0]
        await asyncio.sleep(0.01)
    raise AssertionError("nothing was ever asked")


def audit_of(server: Server, task_id: str) -> AuditEvent:
    events = server.runtime.audit.for_task(TaskId.parse(task_id))
    return next(e for e in events if e.kind == "approval_answered")


async def test_web_23_an_approval_from_a_browser_is_audited_with_user_channel_and_device(
    tmp_path: Path,
) -> None:
    target = tmp_path / "work" / "old.txt"
    target.parent.mkdir()
    target.write_text("x")
    async with serving(
        tmp_path / "home",
        *sent_for_approval(target),
        options=OPTIONS,
        pending=pending_list(),
        allowed=target.parent,
    ) as server:
        cookie = await paired_browser(server, "laptop")
        phone = server.pair_directly("phone")
        task_id = await sent(server, phone)
        request = await pending_request(server)
        response = await approved_through_two_steps(server, cookie, request)
        assert response.status_code == 303
        await finished(server, phone, task_id)
        event = audit_of(server, task_id)
        assert event.outcome == "ok"
        assert event.detail["answer"] == "approved"
        assert event.detail["channel"] == "web"
        assert event.detail["device"] == "laptop"
        assert event.detail["user"] == str(server.runtime.user.value)
        assert not target.exists()


async def test_web_23_a_refusal_from_a_browser_is_audited_and_the_file_stays(
    tmp_path: Path,
) -> None:
    target = tmp_path / "work" / "old.txt"
    target.parent.mkdir()
    target.write_text("x")
    async with serving(
        tmp_path / "home",
        *sent_for_approval(target),
        options=OPTIONS,
        pending=pending_list(),
        allowed=target.parent,
    ) as server:
        cookie = await paired_browser(server, "laptop")
        phone = server.pair_directly("phone")
        task_id = await sent(server, phone)
        request = await pending_request(server)
        await answer(server, cookie, request, "refuse", comment="keep it")
        await finished(server, phone, task_id)
        event = audit_of(server, task_id)
        assert event.detail["answer"] == "denied"
        assert (event.detail["channel"], event.detail["device"]) == ("web", "laptop")
        assert target.exists()


async def test_web_15_each_waiting_request_has_a_heading_that_names_its_tool_and_agent(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        first, _ = await asked(server, agent="researcher")
        await asked(server, agent="<b>x</b>")
        text = (await listing(server, cookie)).text
        assert "<h2" in text
        assert "delete_file for researcher" in text
        assert "delete_file for &lt;b&gt;x&lt;/b&gt;" in text
        assert text.count("aria-labelledby=") == 2
        assert f'id="ask-{first.id}"' in text
        assert f'aria-labelledby="ask-{first.id}"' in text


async def test_web_15_the_exact_action_is_marked_so_it_is_never_clipped(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, _ = await asked(server)
        assert '<pre class="exact">' in (await listing(server, cookie)).text
        step_two = await review(server, cookie, request)
        assert '<pre class="exact">' in step_two.text


async def test_web_17_a_refused_answer_shows_its_notice_as_a_danger_notice(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        request, _ = await asked(server)
        bad = await answer(server, cookie, request, "approve", "wrong")
        assert bad.status_code == 403
        assert 'class="notice danger"' in bad.text
        assert 'class="notice danger"' not in (await listing(server, cookie)).text


async def test_web_16_loading_the_page_after_an_answer_again_answers_nothing(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server, "laptop")
        first, decision = await asked(server)
        second, other = await asked(server, "delete /work/two.txt")
        done = await answer(server, cookie, first, "refuse")
        await followed(server, cookie, done)
        reloaded = await followed(server, cookie, done)
        assert reloaded.status_code == 200
        assert not other.done()
        assert server.pending is not None
        assert [r.id for r in server.pending.pending()] == [second.id]
        assert (await decision).answer is ApprovalAnswer.DENIED


async def test_web_16_an_unknown_done_word_shows_no_notice(tmp_path: Path) -> None:
    async with serving(tmp_path, options=OPTIONS, pending=pending_list()) as server:
        cookie = await paired_browser(server)
        for word in ("<b>Approved.</b>", "approved", ""):
            page = await server.request(
                "GET", "/approve?" + urlencode({"done": word}), headers=with_cookie(cookie)
            )
            assert page.status_code == 200
            assert '<p class="notice" role="status"></p>' in page.text
            assert "Approved." not in page.text
            assert "Refused." not in page.text

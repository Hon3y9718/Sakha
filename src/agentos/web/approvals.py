"""The approvals pages: the list, the review step and the answer, for a paired browser only."""

from __future__ import annotations

import hmac
import secrets
from datetime import UTC, datetime
from uuid import UUID

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from agentos.core.approval import ApprovalAnswer, ApprovalRequest, UserChannel
from agentos.core.escape import strip_hiding
from agentos.core.ids import UserId
from agentos.core.pending import Answerer, AnswerResult, PendingApprovals
from agentos.core.secrets import Redactor
from agentos.server.auth import address_of
from agentos.store.devices import Device
from agentos.web.app import notice_tone
from agentos.web.guard import check_post, log_refusal, read_form
from agentos.web.render import Fragment, join, render
from agentos.web.session import COOKIE, Sessions

_ANSWERS = {"approve": ApprovalAnswer.APPROVED, "refuse": ApprovalAnswer.DENIED}
_DONE = {"approve": "Approved.", "refuse": "Refused."}
_NO_CONFIRMATION = (
    "That approval was not confirmed: review the action again and then approve it. "
    "Nothing was answered."
)


class WebApprovals:
    """Lists the pending requests and answers them through the one shared pending list."""

    def __init__(
        self,
        sessions: Sessions,
        pending: PendingApprovals,
        user: UserId,
        redactor: Redactor,
        timeout_secs: float,
    ) -> None:
        self._sessions = sessions
        self._pending = pending
        self._user = user
        self._redactor = redactor
        self._timeout_secs = timeout_secs
        # one confirmation per request and device, made by the review step and used once
        self._confirmations: dict[tuple[UUID, str], str] = {}

    def routes(self) -> list[Route]:
        return [
            Route("/approve", self._list, methods=["GET"]),
            Route("/approve/{id}/review", self._review, methods=["POST"]),
            Route("/approve/{id}/answer", self._answer, methods=["POST"]),
        ]

    def _shown(self, text: str) -> str:
        return self._redactor.redact(text)  # `render` then writes it out and escapes it

    def _details(self, request: ApprovalRequest) -> Fragment:
        expires = self._pending.asked_at(request.id).millis / 1000 + self._timeout_secs
        return render(
            "approval_details",
            agent=self._shown(request.agent),
            tool=self._shown(request.tool),
            reason=self._shown(request.reason),
            expires=datetime.fromtimestamp(expires, UTC).strftime("%Y-%m-%d %H:%M:%S UTC"),
            summary=self._shown(request.summary),
        )

    def _listing(
        self, device: Device, cookie: str, notice: str = "", status: int = 200
    ) -> Response:
        token = self._sessions.tokens.issue(cookie)
        entries = [
            render(
                "approval_asked",
                details=self._details(request),
                tool=self._shown(request.tool),
                agent=self._shown(request.agent),
                id=str(request.id),
                form_token=token,
            )
            for request in self._pending.pending()
        ]
        body = render(
            "approvals",
            tone=notice_tone(status),
            notice=notice,
            entries=join(entries) if entries else render("approval_none"),
        )
        return self._sessions.shell.page(device, "Approvals", "approvals", body, status)

    def _gone(self, request_id: UUID | None) -> tuple[str, int]:
        """What to tell a browser whose request is not waiting any more."""
        result, channel = (
            (AnswerResult.UNKNOWN, None)
            if request_id is None
            else self._pending.how_ended(request_id)
        )
        if channel is not None:
            return f"That request was already answered, on channel {channel.value}.", 409
        if result is AnswerResult.ENDED:
            return "That request expired or was cancelled. Nothing was answered.", 409
        return "There is no such request. Nothing was answered.", 404

    async def _checked(self, request: Request) -> tuple[Device, str, dict[str, str]] | Response:
        """The device, its cookie and the form of a POST that may go on, or the response."""
        device = self._sessions.device(request)
        if device is None:
            return RedirectResponse("/", 303)
        form = await read_form(request)
        cookie = request.cookies[COOKIE]
        if (refusal := check_post(request, form, self._sessions.tokens.issue(cookie))) is not None:
            return refusal
        return device, cookie, form

    async def _list(self, request: Request) -> Response:
        if (device := self._sessions.device(request)) is None:
            return RedirectResponse("/", 303)
        done = request.query_params.get("done", "")
        return self._listing(device, request.cookies[COOKIE], _DONE.get(done, ""))

    def _id(self, request: Request) -> UUID | None:
        try:
            return UUID(request.path_params["id"])
        except ValueError:
            return None

    def _asked(self, request_id: UUID | None) -> ApprovalRequest | None:
        return next((r for r in self._pending.pending() if r.id == request_id), None)

    async def _review(self, request: Request) -> Response:
        checked = await self._checked(request)
        if isinstance(checked, Response):
            return checked
        device, cookie, _ = checked
        request_id = self._id(request)
        asked = self._asked(request_id)
        if asked is None:
            return self._listing(device, cookie, *self._gone(request_id))
        confirmation = secrets.token_urlsafe(32)
        live = {r.id for r in self._pending.pending()}
        self._confirmations = {k: v for k, v in self._confirmations.items() if k[0] in live}
        self._confirmations[(asked.id, device.name)] = confirmation
        body = render(
            "approval_review",
            details=self._details(asked),
            id=str(asked.id),
            form_token=self._sessions.tokens.issue(cookie),
            confirmation=confirmation,
        )
        return self._sessions.shell.page(device, "Approve", "approvals", body)

    async def _answer(self, request: Request) -> Response:
        checked = await self._checked(request)
        if isinstance(checked, Response):
            return checked
        device, cookie, form = checked
        choice = form.get("choice", "")
        comment = form.get("comment", "")
        if choice not in _ANSWERS or strip_hiding(comment)[1]:
            return self._listing(
                device, cookie, "That answer was not understood. Nothing was answered.", 400
            )
        request_id = self._id(request)
        asked = self._asked(request_id)
        if asked is None:
            return self._listing(device, cookie, *self._gone(request_id))
        if choice == "approve" and not self._confirmed(asked.id, device.name, form):
            log_refusal(address_of(request), "confirmation")
            return self._listing(device, cookie, _NO_CONFIRMATION, 403)
        answerer = Answerer(self._user, UserChannel.WEB, device.name)
        self._pending.answer(asked.id, answerer, _ANSWERS[choice], comment or None)
        return RedirectResponse(f"/approve?done={choice}", 303, {"Cache-Control": "no-store"})

    def _confirmed(self, request_id: UUID, device: str, form: dict[str, str]) -> bool:
        issued = self._confirmations.pop((request_id, device), None)
        sent = form.get("confirmation", "")
        return issued is not None and hmac.compare_digest(issued.encode(), sent.encode())

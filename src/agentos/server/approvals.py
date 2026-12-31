"""Approvals over the API: only the user's own devices may list and answer them (invariant 8)."""

from __future__ import annotations

import asyncio
import json
from typing import cast
from uuid import UUID

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from agentos.core.approval import (
    ApprovalAnswer,
    ApprovalDecision,
    ApprovalRequest,
    UserChannel,
)
from agentos.core.devices import DeviceKind
from agentos.core.escape import escape_for_display, strip_hiding
from agentos.core.ids import UserId
from agentos.core.pending import Answerer, AnswerResult, PendingApprovals
from agentos.core.secrets import Redactor
from agentos.core.task import Sender
from agentos.server.auth import Authenticator, bad_request, read_limited, too_large

_ANSWERS = {"approve": ApprovalAnswer.APPROVED, "deny": ApprovalAnswer.DENIED}
_CHANNELS = {"desktop": UserChannel.DESKTOP, "phone": UserChannel.PHONE}


class ServerApprover:
    """The approver tasks get: the server's pending list, with a limit on how long it waits."""

    def __init__(self, pending: PendingApprovals, timeout_secs: float) -> None:
        self._pending = pending
        self._timeout_secs = timeout_secs

    @property
    def channel(self) -> None:
        """No single channel: any of the user's devices may answer."""
        return None

    async def request(self, request: ApprovalRequest) -> ApprovalDecision:
        """Waits for a device's answer; a `TimeoutError` after the limit means nobody answered."""
        async with asyncio.timeout(self._timeout_secs):
            return await self._pending.request(request)


def _view(request: ApprovalRequest, redactor: Redactor) -> dict[str, str]:
    def shown(text: str) -> str:
        return escape_for_display(redactor.redact(text))

    return {
        "id": str(request.id),
        "task": str(request.task),
        "tool": shown(request.tool),
        "summary": shown(request.summary),
        "reason": shown(request.reason),
        "agent": shown(request.agent),
    }


def _forbidden() -> Response:
    return JSONResponse({"error": "only the user's own devices can handle approvals"}, 403)


def _answer_fields(body: bytes) -> tuple[ApprovalAnswer, UserChannel, str | None] | None:
    """The answer, channel and comment in a request body, or `None` if it is not valid."""
    try:
        parsed = cast("object", json.loads(body))
    except ValueError, RecursionError:
        return None
    if not isinstance(parsed, dict):
        return None
    fields = cast("dict[str, object]", parsed)
    answer, channel, comment = fields.get("answer"), fields.get("channel"), fields.get("comment")
    if not isinstance(answer, str) or answer not in _ANSWERS:
        return None
    if not isinstance(channel, str) or channel not in _CHANNELS:
        return None
    if comment is not None and (not isinstance(comment, str) or strip_hiding(comment)[1]):
        return None
    return _ANSWERS[answer], _CHANNELS[channel], comment


class _Approvals:
    def __init__(
        self,
        auth: Authenticator,
        pending: PendingApprovals,
        user: UserId,
        redactor: Redactor,
        max_body: int,
    ) -> None:
        self._auth = auth
        self._redactor = redactor
        self._pending = pending
        self._user = user
        self._max_body = max_body

    def routes(self) -> list[Route]:
        required = self._auth.required
        return [
            Route("/approvals", required(self.list), methods=["GET"]),
            Route("/approvals/{id}", required(self.answer), methods=["POST"]),
        ]

    async def list(self, _request: Request, sender: Sender) -> Response:
        if sender.kind is not DeviceKind.DEVICE:
            return _forbidden()
        return JSONResponse(
            {"approvals": [_view(r, self._redactor) for r in self._pending.pending()]}
        )

    async def answer(self, request: Request, sender: Sender) -> Response:
        if sender.kind is not DeviceKind.DEVICE:
            return _forbidden()
        body = await read_limited(request, self._max_body)
        if body is None:
            return too_large()
        fields = _answer_fields(body)
        if fields is None:
            return bad_request(
                "send answer (approve or deny), channel (desktop or phone) and an optional "
                "comment without control characters"
            )
        try:
            request_id = UUID(request.path_params["id"])
        except ValueError:
            return JSONResponse({"result": AnswerResult.UNKNOWN.value}, status_code=404)
        answer, channel, comment = fields
        raised = next((r for r in self._pending.pending() if r.id == request_id), None)
        own = raised and raised.tool == "change_config" and raised.agent == sender.name
        if own and answer is ApprovalAnswer.APPROVED:
            return JSONResponse(
                {"error": "a device cannot answer the settings change it asked for"}, 403
            )
        result = self._pending.answer(
            request_id, Answerer(self._user, channel, sender.name), answer, comment
        )
        status = {
            AnswerResult.ACCEPTED: 200,
            AnswerResult.UNKNOWN: 404,
            AnswerResult.ALREADY_DECIDED: 409,
            AnswerResult.ENDED: 409,
        }[result]
        body = {"result": result.value}
        if result is AnswerResult.ALREADY_DECIDED:
            channel_that_answered = self._pending.how_ended(request_id)[1]
            if channel_that_answered is not None:
                body["answered_on"] = channel_that_answered.value
        return JSONResponse(body, status_code=status)


def approval_routes(
    auth: Authenticator, pending: PendingApprovals, user: UserId, redactor: Redactor, max_body: int
) -> list[Route]:
    """`GET /approvals` and `POST /approvals/{id}`, for device tokens only."""
    return _Approvals(auth, pending, user, redactor, max_body).routes()

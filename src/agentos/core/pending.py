"""Approvals that wait on the user's devices; the first device to answer decides."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from enum import Enum
from uuid import UUID

from agentos.core.approval import (
    ApprovalAnswer,
    ApprovalDecision,
    ApprovalRequest,
    UserChannel,
)
from agentos.core.ids import TaskId, UserId
from agentos.core.time import Clock, SystemClock, Timestamp

REMEMBERED_ENDS = 1000  # how many closed requests are remembered to explain late answers


@dataclass(frozen=True, slots=True)
class Answerer:
    """A user's device answering: who, on which channel, and the device's name."""

    user: UserId
    channel: UserChannel
    device: str


class AnswerResult(Enum):
    """What came of an answer."""

    ACCEPTED = "accepted"
    UNKNOWN = "unknown"
    ALREADY_DECIDED = "already_decided"
    ENDED = "ended"  # cancelled, timed out or its task finished


class PendingApprovals:
    """An `Approver` whose requests wait on a list until a device answers or the request ends.

    Nothing is ever approved by waiting: only `answer` with an approval approves.
    """

    def __init__(self, clock: Clock | None = None) -> None:
        self._clock = clock or SystemClock()
        self._open: dict[UUID, tuple[ApprovalRequest, asyncio.Future[ApprovalDecision]]] = {}
        self._asked: dict[UUID, Timestamp] = {}
        self._closed: dict[UUID, tuple[AnswerResult, UserChannel | None]] = {}

    @property
    def channel(self) -> None:
        """No single channel: any of the user's devices may answer."""
        return None

    def pending(self) -> tuple[ApprovalRequest, ...]:
        """The open requests, oldest first."""
        return tuple(request for request, _ in self._open.values())

    def asked_at(self, request_id: UUID) -> Timestamp:
        """When an open request was put on the list; `KeyError` if it is not open."""
        return self._asked[request_id]

    def how_ended(self, request_id: UUID) -> tuple[AnswerResult, UserChannel | None]:
        """How a remembered request ended and the channel that answered it, if one did."""
        return self._closed.get(request_id, (AnswerResult.UNKNOWN, None))

    async def request(self, request: ApprovalRequest) -> ApprovalDecision:
        """Waits on the list for an answer. A cancelled or timed out wait leaves the list."""
        future: asyncio.Future[ApprovalDecision] = asyncio.get_running_loop().create_future()
        self._open[request.id] = (request, future)
        self._asked[request.id] = self._clock.now()
        try:
            return await future
        finally:
            if request.id in self._open:  # nobody answered: the wait itself was cut short
                self._close(request.id, AnswerResult.ENDED)

    def answer(
        self,
        request_id: UUID,
        answerer: Answerer,
        answer: ApprovalAnswer,
        comment: str | None = None,
    ) -> AnswerResult:
        """Gives a device's approval or denial. Only the first answer to a request counts."""
        if answer not in (ApprovalAnswer.APPROVED, ApprovalAnswer.DENIED):
            raise ValueError("a device can only approve or deny")
        entry = self._open.get(request_id)
        if entry is None:
            return self.how_ended(request_id)[0]
        decision = ApprovalDecision(
            answer, answerer.user, answerer.channel, comment, answerer.device
        )
        self._close(request_id, AnswerResult.ALREADY_DECIDED, answerer.channel).set_result(decision)
        return AnswerResult.ACCEPTED

    def cancel_task(self, task: TaskId) -> None:
        """Ends the task's open requests as cancelled."""
        for request_id, (request, _) in tuple(self._open.items()):
            if request.task == task:
                self._cancel(request_id)

    def cancel_all(self) -> None:
        """Ends every open request as cancelled, as when the server stops."""
        for request_id in tuple(self._open):
            self._cancel(request_id)

    def _cancel(self, request_id: UUID) -> None:
        request = self._open[request_id][0]
        decision = ApprovalDecision(ApprovalAnswer.CANCELLED, request.user, None)
        self._close(request_id, AnswerResult.ENDED).set_result(decision)

    def _close(
        self, request_id: UUID, result: AnswerResult, channel: UserChannel | None = None
    ) -> asyncio.Future[ApprovalDecision]:
        """Takes the request off the list, remembers how it ended, and gives its future."""
        _, future = self._open.pop(request_id)
        del self._asked[request_id]
        self._closed[request_id] = (result, channel)
        if len(self._closed) > REMEMBERED_ENDS:
            del self._closed[next(iter(self._closed))]
        return future

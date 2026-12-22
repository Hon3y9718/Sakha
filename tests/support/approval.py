"""A scripted approver: the stand-in for the user in tests."""

from agentos.core.approval import (
    ApprovalAnswer,
    ApprovalDecision,
    ApprovalRequest,
    UserChannel,
)


class ScriptedApprover:
    """An `Approver` that gives its scripted answers in order and records every request."""

    def __init__(self, *answers: ApprovalAnswer | tuple[ApprovalAnswer, str]) -> None:
        self._answers = list(answers)
        self.requests: list[ApprovalRequest] = []

    @property
    def channel(self) -> UserChannel:
        return UserChannel.CLI

    async def request(self, request: ApprovalRequest) -> ApprovalDecision:
        self.requests.append(request)
        if not self._answers:
            raise AssertionError("the scripted approver was asked but has no answer left")
        answer = self._answers.pop(0)
        if isinstance(answer, tuple):
            return ApprovalDecision(answer[0], request.user, self.channel, answer[1])
        return ApprovalDecision(answer, request.user, self.channel)

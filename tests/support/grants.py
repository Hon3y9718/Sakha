"""A scripted stand-in for the user answering a folder question."""

from pathlib import Path

from agentos.core.approval import GrantAnswer, GrantRequest
from agentos.tools.folders import AllowedFolders


class ScriptedGrants:
    """Gives its answers in order, applies a yes to the folders the way the real asker does."""

    def __init__(self, folders: AllowedFolders, *answers: GrantAnswer, apply: bool = True) -> None:
        self._apply = apply
        self._folders = folders
        self._answers = list(answers)
        self.asked: list[GrantRequest] = []
        self.released: list[GrantRequest] = []

    async def ask(self, request: GrantRequest) -> GrantAnswer:
        self.asked.append(request)
        answer = self._answers.pop(0)
        mode = "write" if answer is GrantAnswer.READ_WRITE or request.write else "read"
        if self._apply and answer in (
            GrantAnswer.READ_ONLY,
            GrantAnswer.READ_WRITE,
            GrantAnswer.ONCE,
        ):
            self._folders.add(Path(request.path), mode)
        return answer

    def release(self, request: GrantRequest) -> None:
        self.released.append(request)
        self._folders.remove(Path(request.path))

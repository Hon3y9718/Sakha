"""A stand-in for the agent's asker: records every question about a network address."""

from agentos.core.approval import UserCancelled


class Asker:
    """Answers each question as told (yes when the answers run out) and remembers it."""

    def __init__(self, *answers: bool, cancel: bool = False) -> None:
        self._answers = list(answers)
        self._cancel = cancel
        self.asked: list[tuple[str, int | None, str, float]] = []

    async def allow_network(
        self, host: str, port: int | None, note: str, timeout_secs: float
    ) -> bool:
        self.asked.append((host, port, note, timeout_secs))
        if self._cancel:
            raise UserCancelled
        return self._answers.pop(0) if self._answers else True

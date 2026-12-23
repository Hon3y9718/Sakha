"""What the agent remembers of this conversation: the last few exchanges, as text."""

from __future__ import annotations

from collections.abc import Sequence

from agentos.core.models import AssistantMessage, Message, TextPart, UserMessage
from agentos.core.task import Succeeded, TaskStatus

MAX_MESSAGES = 40


def remember(history: Sequence[Message], text: str, status: TaskStatus) -> tuple[Message, ...]:
    """`history` plus this exchange if the task succeeded, trimmed to the newest exchanges."""
    if not isinstance(status, Succeeded):
        return tuple(history)
    kept = (*history, UserMessage(text), AssistantMessage((TextPart(status.reply),)))
    while len(kept) > MAX_MESSAGES:
        kept = kept[2:]
    return kept

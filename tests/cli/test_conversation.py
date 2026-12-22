"""Acceptance tests for conversation memory (docs/PLAN.md, CHT 9)."""

from collections.abc import Sequence

from hypothesis import given
from hypothesis import strategies as st

from agentos.cli.conversation import MAX_MESSAGES, remember
from agentos.core.models import AssistantMessage, Message, TextPart, UserMessage
from agentos.core.task import Cancelled, Failed, Succeeded


def pair(text: str, reply: str) -> tuple[Message, Message]:
    return UserMessage(text), AssistantMessage((TextPart(reply),))


def test_cht_9_a_successful_task_adds_the_users_text_and_the_reply_as_one_exchange() -> None:
    assert remember((), "hi", Succeeded("hello")) == pair("hi", "hello")
    assert remember(pair("a", "b"), "c", Succeeded("d")) == (*pair("a", "b"), *pair("c", "d"))


def test_cht_9_a_failed_or_cancelled_task_adds_nothing() -> None:
    before = pair("a", "b")
    assert remember(before, "c", Failed("why")) == before
    assert remember(before, "c", Cancelled()) == before


def test_cht_9_the_oldest_exchange_goes_first_so_the_first_message_is_always_the_users() -> None:
    history: list[Message] = []
    for number in range(30):
        history = list(remember(history, f"q{number}", Succeeded(f"a{number}")))
    assert len(history) == MAX_MESSAGES == 40
    assert history[0] == UserMessage("q10")
    assert history[-1] == AssistantMessage((TextPart("a29"),))


@given(st.lists(st.text(max_size=5), min_size=1, max_size=60))
def test_cht_9_memory_never_grows_past_the_limit_and_always_starts_with_the_user(
    texts: Sequence[str],
) -> None:
    history: list[Message] = []
    for text in texts:
        history = list(remember(history, text, Succeeded(text + "!")))
        assert len(history) <= MAX_MESSAGES
        assert isinstance(history[0], UserMessage)
        assert len(history) % 2 == 0

"""Acceptance tests for a reply growing on the chat screen (docs/PLAN.md, STR 6 to 10)."""

import json
from pathlib import Path

from agentos.core.secrets import Redactor, Secret
from tests.support.chat import KEY, Chat, drive, until
from tests.support.streams import Call, openai_stream
from tests.support.transport import StreamingSequence, StreamingTransport

HIDING = chr(0x202E)
HOLD = Redactor([Secret(KEY)]).hold  # the end of a reply is kept back this many characters
FIRST, SECOND = "A" * 40, "B" * 40
SHOWN = (FIRST + SECOND)[: len(FIRST + SECOND) - HOLD]  # what two pieces have put on screen


def lines(pieces: list[str], calls: list[Call] | None = None) -> list[str]:
    return openai_stream(pieces, calls or [], usage=(10, 5))


def replies(chat: Chat) -> list[str]:
    return chat.texts("reply")


async def ask(chat: Chat, text: str = "hi") -> None:
    await chat.write(text)
    await chat.press("enter")


# STR 6: the reply grows


def test_str_6_the_first_pieces_are_on_screen_while_the_working_line_still_runs(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await ask(chat)
        await until(lambda: replies(chat) == [SHOWN], chat)
        assert chat.app.busy
        assert "Working" in chat.text_of("#activity")
        assert chat.texts("user") == ["> hi"]
        transport.go.set()
        await chat.settle()
        assert replies(chat) == [FIRST + SECOND + "ld"]

    transport = StreamingTransport(lines([FIRST, SECOND, "ld"]), pause_after=6)
    drive(tmp_path, scenario, transport, stream=True)


def test_str_6_a_streamed_reply_is_one_block_and_ending_it_adds_no_second_one(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("hi")
        assert [kind for kind, _ in chat.blocks()] == ["welcome", "user", "reply"]
        assert replies(chat) == ["Hello there"]

    drive(tmp_path, scenario, StreamingTransport(lines(["Hello ", "there"])), stream=True)


def test_str_6_when_the_reply_ends_each_link_shows_its_address(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("hi")
        assert replies(chat) == ["see the docs (https://example.com/a) now"]

    pieces = ["see [the docs](https://exa", "mple.com/a) now"]
    drive(tmp_path, scenario, StreamingTransport(lines(pieces)), stream=True)


# STR 7: each piece is made safe, and interrupting or failing keeps what was shown


def test_str_7_each_piece_is_escaped_even_when_an_escape_sequence_is_cut_between_pieces(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("hi")
        (reply,) = replies(chat)
        assert "\x1b" not in reply
        assert HIDING not in reply
        assert reply == "ab\\u{001B}[31mcd\\u{202E}"

    drive(tmp_path, scenario, StreamingTransport(lines(["ab\x1b", "[31mcd" + HIDING])), stream=True)


def test_str_7_escape_mid_reply_keeps_the_partial_text_then_says_interrupted_and_forgets_it(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await ask(chat, "first question")
        await until(lambda: replies(chat) == [SHOWN], chat)
        await chat.press("escape")
        await chat.settle()
        assert replies(chat) == [SHOWN]
        assert [kind for kind, _ in chat.blocks()][-2:] == ["reply", "interrupted"]
        transport.go.set()
        await chat.send("second question")
        body = json.dumps(transport.sent[1].body)
        assert "second question" in body
        assert "first question" not in body
        assert FIRST not in body

    first = lines([FIRST, SECOND, "ld"])
    transport = StreamingSequence(first, lines(["ok"]), pause_after=6)
    drive(tmp_path, scenario, transport, stream=True)


def test_str_7_a_failure_mid_reply_keeps_the_partial_text_and_shows_the_error_under_it(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("hi")
        assert replies(chat) == [SHOWN]
        kinds = [kind for kind, _ in chat.blocks()]
        assert kinds[-2:] == ["reply", "error"]
        assert "transport" in chat.texts("error")[0]
        assert not chat.app.busy

    drive(
        tmp_path,
        scenario,
        StreamingTransport(lines([FIRST, SECOND, "ld"]), fail_after=6),
        stream=True,
    )


# STR 8: text and tool calls together


def test_str_8_text_before_a_tool_call_shows_first_then_the_tool_line_then_the_next_reply(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        (chat.work / "a.txt").write_text("hello file")
        await chat.send("read a.txt")
        kinds = [kind for kind, _ in chat.blocks()]
        assert kinds == ["welcome", "user", "reply", "tool", "result", "reply"]
        assert replies(chat) == ["Let me look.", "It says hi."]

    call: Call = ("call_a", "read_file", ['{"path":', ' "a.txt"}'])
    transport = StreamingSequence(lines(["Let me ", "look."], [call]), lines(["It says hi."]))
    drive(tmp_path, scenario, transport, stream=True)


def test_str_8_a_reply_of_only_a_tool_call_shows_no_empty_reply_block(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        (chat.work / "a.txt").write_text("hello file")
        await chat.send("read a.txt")
        kinds = [kind for kind, _ in chat.blocks()]
        assert kinds == ["welcome", "user", "tool", "result", "reply"]

    call: Call = ("call_a", "read_file", ['{"path": "a.txt"}'])
    transport = StreamingSequence(lines([], [call]), lines(["Done."]))
    drive(tmp_path, scenario, transport, stream=True)


# STR 10: a key cut at every position never reaches the screen


def test_str_10_a_key_cut_at_every_position_of_a_real_stream_never_reaches_the_screen(
    tmp_path: Path,
) -> None:
    text = f"The key is {KEY}, keep it safe and tell no one."
    scripts = [lines([text[:cut], text[cut:]]) for cut in range(len(text) + 1)]

    async def scenario(chat: Chat) -> None:
        for number in range(len(scripts)):
            await chat.send(f"question {number}")
            shown = " ".join(text_ for _, text_ in chat.blocks())
            assert KEY not in shown, number
            assert KEY not in chat.screen_text(), number
        assert replies(chat) == [text.replace(KEY, "[REDACTED]")] * len(scripts)

    drive(tmp_path, scenario, StreamingSequence(*scripts), stream=True)

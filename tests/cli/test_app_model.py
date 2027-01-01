"""Acceptance tests for choosing the model in the chat (docs/PLAN.md, MODEL 4 to 9)."""

from pathlib import Path
from typing import Any

from textual.screen import Screen
from textual.widgets import Input, OptionList, Static

from agentos.cli.confirm import ConfirmScreen
from agentos.cli.keyscreen import KeyScreen
from agentos.cli.modelscreen import ModelScreen
from agentos.core.audit import AuditEvent
from agentos.core.config import parse_config
from agentos.core.models import SUGGESTED_MODELS, ModelSpec, Provider
from agentos.core.secrets import REDACTED
from tests.support.chat import KEY, Chat, drive, until
from tests.support.keychain import FakeKeychain
from tests.support.replies import text_reply
from tests.support.transport import FixtureTransport

TOGETHER_KEY = "tg-test-0123456789abcdef0123456789"
WITH_OPENAI = {("agentos", "OPENAI_API_KEY"): KEY}
WITH_TOGETHER = {**WITH_OPENAI, ("agentos", "TOGETHER_API_KEY"): TOGETHER_KEY}


def on_screen(chat: Chat, kind: type[Screen[Any]]) -> bool:
    return isinstance(chat.app.screen, kind)


def screen_words(chat: Chat) -> str:
    return " ".join(str(widget.render()) for widget in chat.app.screen.query(Static))


async def answer(chat: Chat, kind: type[Screen[Any]], key: str) -> str:
    """Waits for a screen of this kind, notes what it says, and presses a key on it."""
    await until(lambda: on_screen(chat, kind), chat)
    words = screen_words(chat)
    await chat.press(key)
    return words


async def command(chat: Chat, text: str) -> None:
    await chat.write(text)
    await chat.press("enter")


def current(chat: Chat) -> ModelSpec:
    return chat.app.config.model


def user_events(chat: Chat) -> list[AuditEvent]:
    """The audit events, leaving out the workspace grant every fresh home starts with."""
    return [e for e in chat.runtime.audit.without_task() if e.detail.get("channel") != "workspace"]


def changes(chat: Chat) -> list[tuple[str, str]]:
    return [(e.kind, e.outcome) for e in user_events(chat)]


# MODEL 4: /model with a name


def test_model_4_a_name_switches_and_the_next_task_goes_to_that_provider_and_model(
    tmp_path: Path,
) -> None:
    transport = FixtureTransport(reply=text_reply("Hello!"))

    async def scenario(chat: Chat) -> None:
        await command(chat, "/model together:some-model")
        await answer(chat, ConfirmScreen, "1")  # the new host
        await answer(chat, ConfirmScreen, "2")  # not the default
        await until(lambda: current(chat) == ModelSpec(Provider.TOGETHER, "some-model"), chat)
        assert any("together:some-model" in t for t in chat.texts("notice"))
        await chat.send("hello")
        sent = transport.sent[-1]
        assert sent.url.startswith("https://api.together.xyz/")
        assert sent.body["model"] == "some-model"
        assert sent.headers["Authorization"] == f"Bearer {TOGETHER_KEY}"

    drive(tmp_path, scenario, transport, keychain=FakeKeychain(WITH_TOGETHER))


def test_model_4_a_name_that_is_not_provider_colon_model_is_refused_and_nothing_changes(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        before = current(chat)
        for text in ("/model nonsense", "/model nowhere:x", "/model openai:"):
            await command(chat, text)
            await chat.pilot.pause()
        assert current(chat) == before
        assert len(chat.texts("notice")) == 3
        assert all("provider:model" in t for t in chat.texts("notice"))
        assert not on_screen(chat, ConfirmScreen)
        assert changes(chat) == []

    drive(tmp_path, scenario, keychain=FakeKeychain(WITH_OPENAI))


def test_model_4_the_model_already_in_use_is_not_a_switch(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await command(chat, f"/model {current(chat)}")
        await chat.pilot.pause()
        assert any("already" in t.lower() for t in chat.texts("notice"))
        assert changes(chat) == []

    drive(tmp_path, scenario, keychain=FakeKeychain(WITH_OPENAI))


def test_model_4_the_picker_lists_providers_then_models_and_choosing_switches(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await command(chat, "/model")
        await until(lambda: on_screen(chat, ModelScreen), chat)
        listed = [
            str(o.prompt) for o in chat.app.screen.query_one("#providers", OptionList).options
        ]
        assert any("openai" in o and "current" in o for o in listed)
        assert any("together" in o and "no key yet" not in o for o in listed)  # it has a key
        assert any("groq" in o and "no key yet" in o for o in listed)
        providers = list(Provider)
        for _ in range(providers.index(Provider.TOGETHER) - providers.index(Provider.OPENAI)):
            await chat.press("down")
        await chat.press("enter")
        models = chat.app.screen.query_one("#models", OptionList)
        assert SUGGESTED_MODELS[Provider.TOGETHER][0] in str(models.get_option_at_index(0).prompt)
        await chat.press("enter")  # the first suggestion
        await answer(chat, ConfirmScreen, "1")
        await answer(chat, ConfirmScreen, "2")
        expected = ModelSpec(Provider.TOGETHER, SUGGESTED_MODELS[Provider.TOGETHER][0])
        await until(lambda: current(chat) == expected, chat)

    drive(tmp_path, scenario, keychain=FakeKeychain(WITH_TOGETHER))


def test_model_4_the_picker_takes_a_typed_name_and_escape_leaves_things_as_they_were(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        before = current(chat)
        await command(chat, "/model")
        await until(lambda: on_screen(chat, ModelScreen), chat)
        await chat.press("escape")
        assert not on_screen(chat, ModelScreen)
        assert current(chat) == before
        await command(chat, "/model")
        await until(lambda: on_screen(chat, ModelScreen), chat)
        await chat.press("enter")  # the current provider
        models = chat.app.screen.query_one("#models", OptionList)
        for _ in range(models.option_count - 1):
            await chat.press("down")
        await chat.press("enter")  # "type another name"
        chat.app.screen.query_one("#name", Input).value = "gpt-9"
        await chat.press("enter")
        await until(lambda: current(chat) == ModelSpec(Provider.OPENAI, "gpt-9"), chat)
        await answer(chat, ConfirmScreen, "2")

    drive(tmp_path, scenario, keychain=FakeKeychain(WITH_OPENAI))


# MODEL 5: the conversation goes with the switch


def test_model_5_the_conversation_so_far_is_sent_to_the_new_model(tmp_path: Path) -> None:
    transport = FixtureTransport(reply=text_reply("Hello!"))

    async def scenario(chat: Chat) -> None:
        await chat.send("remember the number 4242")
        await command(chat, "/model openai:gpt-4.1")  # same provider: no host question
        await answer(chat, ConfirmScreen, "2")
        await until(lambda: current(chat).model == "gpt-4.1", chat)
        await chat.send("what number?")
        last = transport.sent[-1]
        assert last.body["model"] == "gpt-4.1"
        assert "4242" in str(last.body["messages"])

    drive(tmp_path, scenario, transport, keychain=FakeKeychain(WITH_OPENAI))


# MODEL 6: the key for the new provider


def test_model_6_with_no_key_the_key_screen_opens_for_that_provider_and_cancelling_keeps_the_model(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        before = current(chat)
        await command(chat, "/model together:some-model")
        await until(lambda: on_screen(chat, KeyScreen), chat)
        assert "together" in screen_words(chat)
        assert chat.app.screen.query_one("#secret", Input).display  # no provider list first
        await chat.press("escape")
        await chat.pilot.pause()
        assert current(chat) == before
        assert any("kept" in t.lower() for t in chat.texts("notice"))
        assert changes(chat) == []

    drive(tmp_path, scenario, keychain=FakeKeychain(WITH_OPENAI))


def test_model_6_a_key_given_there_is_saved_hidden_everywhere_and_the_switch_goes_on(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await command(chat, "/model together:some-model")
        await until(lambda: on_screen(chat, KeyScreen), chat)
        box = chat.app.screen.query_one("#secret", Input)
        box.value = TOGETHER_KEY
        await chat.press("enter")
        await answer(chat, ConfirmScreen, "1")
        await answer(chat, ConfirmScreen, "2")
        await until(lambda: current(chat).provider is Provider.TOGETHER, chat)
        assert ("agentos", "TOGETHER_API_KEY") in chat.keychain.items
        assert chat.runtime.redactor.redact(f"x {TOGETHER_KEY} y") == f"x {REDACTED} y"
        assert chat.runtime.redactor.redact(f"x {KEY} y") == f"x {REDACTED} y"  # the old one too
        assert TOGETHER_KEY not in chat.screen_text()
        await chat.send("hello")
        (task,) = chat.runtime.tasks.recent(chat.runtime.user, 1)
        assert TOGETHER_KEY not in str(chat.runtime.audit.for_task(task.id))
        assert TOGETHER_KEY not in str(chat.runtime.audit.without_task())

    drive(tmp_path, scenario, keychain=FakeKeychain(WITH_OPENAI))


# MODEL 7: a new host, and the audit log


def test_model_7_a_provider_not_used_yet_needs_a_yes_that_names_its_host(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await command(chat, "/model together:some-model")
        words = await answer(chat, ConfirmScreen, "escape")  # No
        assert "api.together.xyz" in words
        await chat.pilot.pause()
        assert current(chat).provider is Provider.OPENAI
        assert changes(chat) == []
        assert any("kept" in t.lower() for t in chat.texts("notice"))

    drive(tmp_path, scenario, keychain=FakeKeychain(WITH_TOGETHER))


def test_model_7_the_provider_already_in_use_switches_models_without_a_host_question(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await command(chat, "/model openai:gpt-4.1")
        words = await answer(chat, ConfirmScreen, "2")
        assert "default" in words  # the first and only question is the default one
        await until(lambda: current(chat).model == "gpt-4.1", chat)

    drive(tmp_path, scenario, keychain=FakeKeychain(WITH_OPENAI))


def test_model_7_a_switch_is_audited_with_from_and_to_and_never_a_key(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await command(chat, "/model together:some-model")
        await answer(chat, ConfirmScreen, "1")
        await answer(chat, ConfirmScreen, "2")
        await until(lambda: current(chat).provider is Provider.TOGETHER, chat)
        (event,) = user_events(chat)
        assert (event.kind, event.outcome) == ("model_changed", "ok")
        assert (event.actor.kind, event.actor.name) == ("user", "cli")
        assert event.detail == {"from": "openai:gpt-test", "to": "together:some-model"}
        assert TOGETHER_KEY not in str(event)

    drive(tmp_path, scenario, keychain=FakeKeychain(WITH_TOGETHER))


# MODEL 8: keeping it as the default


def test_model_8_yes_writes_the_model_into_the_config_and_records_both_steps(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        before = chat.config_path.read_text()
        await command(chat, "/model openai:gpt-4.1")
        words = await answer(chat, ConfirmScreen, "1")
        assert "default" in words
        assert str(chat.config_path) in words
        await until(lambda: any("default" in t for t in chat.texts("notice")), chat)
        text = chat.config_path.read_text()
        assert parse_config(text).model == ModelSpec(Provider.OPENAI, "gpt-4.1")
        assert parse_config(text).files == parse_config(before).files
        steps = [e for e in chat.runtime.audit.without_task() if e.kind.startswith("config_")]
        assert [(e.kind, e.outcome) for e in steps] == [
            ("config_change_requested", "ok"),
            ("config_changed", "ok"),
        ]
        assert steps[-1].detail == {"setting": "model", "to": "openai:gpt-4.1"}

    drive(tmp_path, scenario, keychain=FakeKeychain(WITH_OPENAI))


def test_model_8_no_leaves_the_config_alone_and_the_switch_lasts_for_the_session(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        before = chat.config_path.read_text()
        await command(chat, "/model openai:gpt-4.1")
        await answer(chat, ConfirmScreen, "2")
        await until(lambda: current(chat).model == "gpt-4.1", chat)
        await chat.pilot.pause()
        assert chat.config_path.read_text() == before
        assert changes(chat) == [("model_changed", "ok")]

    drive(tmp_path, scenario, keychain=FakeKeychain(WITH_OPENAI))


# MODEL 9: the model is shown


def test_model_9_status_and_the_hint_line_show_the_new_model(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await command(chat, "/model openai:gpt-4.1")
        await answer(chat, ConfirmScreen, "2")
        await until(lambda: current(chat).model == "gpt-4.1", chat)
        await command(chat, "/status")
        await until(lambda: any("Model:" in t for t in chat.texts("notice")), chat)
        assert any("openai:gpt-4.1" in t for t in chat.texts("notice") if "Model:" in t)
        assert "openai:gpt-4.1" in chat.text_of("#hint-right")

    drive(tmp_path, scenario, keychain=FakeKeychain(WITH_OPENAI))


def test_model_9_a_model_that_fails_on_its_first_call_leaves_the_chat_on_it(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await command(chat, "/model openai:no-such-model")
        await answer(chat, ConfirmScreen, "2")
        await until(lambda: current(chat).model == "no-such-model", chat)
        await chat.send("hello")
        assert current(chat).model == "no-such-model"
        assert chat.texts("error")

    drive(
        tmp_path,
        scenario,
        FixtureTransport(status=404, reply='{"error":"no such model"}'),
        keychain=FakeKeychain(WITH_OPENAI),
    )

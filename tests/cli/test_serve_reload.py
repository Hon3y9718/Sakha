"""Acceptance test for settings that apply to the next task without a restart (PLAN SET 14)."""

from pathlib import Path

import pytest

from agentos.cli.errors import StartupError
from agentos.cli.home import read_config, write_config
from agentos.cli.runtime import build_runtime
from agentos.cli.secrets import KEY_FILE_NAME, LayeredSecretStore
from agentos.cli.serve import apply_config
from agentos.cli.settingsvc import SettingsService
from agentos.core.config import default_secret_name, parse_config
from agentos.core.models import Provider
from agentos.core.secrets import Secret
from agentos.core.settings import default_config_text
from tests.server.harness import Server
from tests.support.approval import ScriptedApprover
from tests.support.keychain import FakeKeychain
from tests.support.terminal import FIXTURES
from tests.support.transport import FixtureTransport

pytestmark = pytest.mark.anyio

OLD = "sk-old-0123456789abcdef0123456789"
NEW = "sk-new-0123456789abcdef0123456789"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def serving_with_reload(home: Path) -> tuple[Server, FixtureTransport]:
    write_config(home, default_config_text(Provider.OPENAI))
    transport = FixtureTransport(reply=(FIXTURES / "openai" / "reply_text.json").read_text())
    config = parse_config(read_config(home) or "")
    runtime = await build_runtime(
        config,
        home=home,
        user_home=home,
        key=Secret(OLD),
        transport=transport,
        trash=lambda _path: None,
    )
    store = LayeredSecretStore(
        environ={},
        dotenv=None,
        keychain=FakeKeychain(absent=True),
        warn=lambda _text: None,
        key_file=home / KEY_FILE_NAME,
    )
    assert store.save(default_secret_name(Provider.OPENAI), Secret(OLD))
    service = SettingsService(home, runtime.audit, store, runtime.clock)

    def reload() -> None:
        apply_config(runtime, parse_config(read_config(home) or ""), store)

    return Server(
        runtime, home, 2, 4096, options={"settings": service, "reload": reload}
    ), transport


async def test_set_14_a_model_changed_through_the_api_is_used_by_the_next_task(
    tmp_path: Path,
) -> None:
    server, transport = await serving_with_reload(tmp_path)
    try:
        device = server.pair_directly("phone")
        await server.runtime.run_task("one", approver=ScriptedApprover())
        first = transport.sent[-1].body["model"]
        response = await server.request(
            "PUT", "/api/config/model", device, json={"value": "openai:gpt-4.1-nano"}
        )
        assert response.status_code == 200
        await server.runtime.run_task("two", approver=ScriptedApprover())
        assert transport.sent[-1].body["model"] == "gpt-4.1-nano"
        assert first != "gpt-4.1-nano"
    finally:
        server.runtime.close()


async def test_set_14_a_key_set_through_the_api_is_used_by_the_next_task(tmp_path: Path) -> None:
    server, transport = await serving_with_reload(tmp_path)
    try:
        device = server.pair_directly("phone")
        begun = await server.request("POST", "/api/keys/openai", device, json={"key": NEW})
        await server.request(
            "POST",
            "/api/keys/openai/confirm",
            device,
            json={"confirmation": begun.json()["confirmation"]},
        )
        await server.runtime.run_task("go", approver=ScriptedApprover())
        assert NEW in transport.sent[-1].headers["Authorization"]
    finally:
        server.runtime.close()


def _store(home: Path) -> LayeredSecretStore:
    return LayeredSecretStore(
        environ={},
        dotenv=None,
        keychain=FakeKeychain(absent=True),
        warn=lambda _text: None,
        key_file=home / KEY_FILE_NAME,
    )


async def test_set_14_a_new_model_whose_key_is_missing_is_refused_and_the_old_model_stays(
    tmp_path: Path,
) -> None:
    server, transport = await serving_with_reload(tmp_path)
    try:
        await server.runtime.run_task("one", approver=ScriptedApprover())
        first = transport.sent[-1].body["model"]
        config = parse_config('model = "gemini:gemini-2.5-flash"\n')
        with pytest.raises(StartupError, match="was not found"):
            apply_config(server.runtime, config, _store(tmp_path))
        await server.runtime.run_task("two", approver=ScriptedApprover())
        assert transport.sent[-1].body["model"] == first
        assert "Bearer " + OLD in transport.sent[-1].headers["Authorization"]
    finally:
        server.runtime.close()


async def test_set_14_a_local_model_needs_no_key_and_is_used_by_the_next_task(
    tmp_path: Path,
) -> None:
    server, _ = await serving_with_reload(tmp_path)
    try:
        apply_config(server.runtime, parse_config('model = "ollama:llama3"\n'), _store(tmp_path))
        assert server.runtime.model.provider is Provider.OLLAMA
        assert server.runtime.key_set is True
    finally:
        server.runtime.close()

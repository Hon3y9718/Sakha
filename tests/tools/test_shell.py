"""Acceptance tests for the shell tool on a stand-in runner (docs/PLAN.md, SH 1-5, 13, 16-22)."""

import asyncio
import contextlib
import json
import os
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from agentos.core.approval import UserCancelled
from agentos.core.config import PolicyConfig, ShellConfig
from agentos.core.gate import Allow, GateDecision, NeedsApproval, PermissionGate, Reject
from agentos.core.jsonvalue import JsonObject
from agentos.core.models import ToolCall
from agentos.core.tools import (
    Refused,
    Risky,
    Safe,
    ToolError,
    ToolOutput,
    ToolRegistry,
    network_asker,
)
from agentos.tools.folders import AllowedFolders
from agentos.tools.runner import RunnerClient, RunnerError
from agentos.tools.shell import ShellTool, find_runner_script, run_env, sandbox_config, start_shell
from tests.support.asker import Asker
from tests.support.schema import argument_types

FAKE = str(Path(__file__).resolve().parents[1] / "support" / "fake_runner.py")


@dataclass(frozen=True)
class World:
    base: Path
    work: Path
    outside: Path
    home: Path
    agentos: Path
    pidfile: Path  # what the stand-in runner did


@pytest.fixture
def world(tmp_path: Path) -> World:
    base = tmp_path.resolve()
    w = World(
        base,
        base / "work",
        base / "outside",
        base / "home",
        base / "home" / ".agentos",
        base / "pids",
    )
    for folder in (w.work / "sub", w.work / ".ssh", w.outside, w.agentos):
        folder.mkdir(parents=True)
    (w.work / "file.txt").write_text("x")
    (w.work / "out_link").symlink_to(w.outside)
    return w


@pytest.fixture
def folders(world: World) -> Iterator[AllowedFolders]:
    allowed = AllowedFolders([world.work], home=world.home, agentos_home=world.agentos)
    yield allowed
    allowed.close()


def make_tool(
    world: World,
    folders: AllowedFolders,
    scenario: str,
    *,
    trusted: tuple[tuple[str, ...], ...] = (),
    **settings: object,
) -> ShellTool:
    env = {"PATH": "/usr/bin:/bin", "HOME": str(world.home), "LANG": "en_US.UTF-8"}
    runner = RunnerClient([sys.executable, FAKE, scenario, str(world.pidfile)], env)
    return ShellTool(
        folders,
        ShellConfig.model_validate(settings),
        runner,
        trusted=trusted,
        home=world.home,
        agentos_home=world.agentos,
    )


def run(tool: ShellTool, **args: object) -> ToolOutput:
    payload: JsonObject = {key: value for key, value in args.items()}  # type: ignore[misc]
    return asyncio.run(tool.run({"command": "true", **payload}))


def runner_started(world: World) -> bool:
    return world.pidfile.exists()


def scratch_of(world: World) -> Path:
    (line,) = [x for x in world.pidfile.read_text().splitlines() if x.startswith("scratch")]
    return Path(line.split(" ", 1)[1])


def stdout_json(output: ToolOutput) -> dict[str, Any]:
    """The JSON a stand-in scenario printed, read back from the result's stdout section."""
    return json.loads(output.for_model.split("--- stdout ---\n", 1)[1])


def stdout_json_text(output: ToolOutput) -> str:
    """The plain text a stand-in scenario printed, from the result's stdout section."""
    return output.for_model.split("--- stdout ---\n", 1)[1]


def decide(tool: ShellTool, args: JsonObject) -> GateDecision:
    registry = ToolRegistry()
    registry.register(tool)
    return PermissionGate(PolicyConfig()).decide(registry, ToolCall("c1", "shell", args))


# SH 16: always asks, and refuses what cannot run before asking


def test_sh_16_a_valid_call_that_is_not_read_only_or_trusted_asks(
    world: World, folders: AllowedFolders
) -> None:
    tool = make_tool(world, folders, "ok")
    for command in ("rm -rf ./build", "true", "curl example.com"):
        args: JsonObject = {"command": command}
        assert isinstance(tool.assess(args), Risky)
        assert isinstance(decide(tool, args), NeedsApproval)
    assert not runner_started(world)


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"command": 5},
        {"command": ""},
        {"command": "   "},
        {"command": "a\x00b"},
        {"command": "lone \ud800 surrogate"},
        {"command": "x" * 20001},
        {"command": "ls", "cwd": 5},
        {"command": "ls", "cwd": "../outside"},
        {"command": "ls", "cwd": "/etc"},
        {"command": "ls", "cwd": "out_link"},
        {"command": "ls", "cwd": ".ssh"},
        {"command": "ls", "cwd": "file.txt"},
        {"command": "ls", "cwd": "missing"},
    ],
)
def test_sh_16_a_call_that_cannot_run_is_refused_before_any_prompt_and_nothing_starts(
    args: JsonObject, world: World, folders: AllowedFolders
) -> None:
    tool = make_tool(world, folders, "ok")
    assert isinstance(tool.assess(args), Refused)
    assert isinstance(decide(tool, args), Reject)
    with pytest.raises(ToolError):
        asyncio.run(tool.run(args))
    assert not runner_started(world)


def test_sh_8_the_working_directory_defaults_to_the_first_allowed_folder_and_may_be_inside_it(
    world: World, folders: AllowedFolders
) -> None:
    tool = make_tool(world, folders, "echo_run")
    assert stdout_json(run(tool))["cwd"] == str(world.work)
    inside = stdout_json(run(tool, cwd="sub"))
    assert inside["cwd"] == str(world.work / "sub")


# SH 17: what the user approves


def test_sh_17_the_approval_text_is_the_real_directory_and_the_whole_command(
    world: World, folders: AllowedFolders
) -> None:
    tool = make_tool(world, folders, "ok")
    long = "echo " + "a" * 10000 + "\nrm -rf ~"
    assert tool.describe({"command": long, "cwd": "sub"}) == f"run in {world.work / 'sub'}: {long}"
    assert tool.describe({"command": "ls"}) == f"run in {world.work}: ls"
    assert "../x" in tool.describe({"command": "ls", "cwd": "../x"})
    tool.describe({"command": 5, "cwd": 7})


# SH 2 and 3: the rules and the environment


def test_sh_2_the_sandbox_rules_allow_only_allowed_folders_and_scratch_and_deny_the_rest() -> None:
    credentials = [
        f"/**/{name}"
        for name in (
            "id_rsa",
            "id_ed25519",
            "id_ecdsa",
            "id_dsa",
            "*.pem",
            "*.key",
            "*.p12",
            "*.pfx",
            "*.kdbx",
            "client_secret*.json",
            ".netrc",
            ".git-credentials",
            ".pypirc",
            ".npmrc",
            ".aws/credentials",
        )
    ]
    deny = [
        pattern
        for root in ("/w/a", "/w/b")
        for pattern in (
            f"{root}/**/.env*",
            f"{root}/**/.ssh",
            f"{root}/**/.git/config",
            f"{root}/**/*.keychain",
            f"{root}/**/*.keychain-db",
            f"{root}/**/.agentos-quarantine",
        )
    ] + ["/h/.agentos", "/h/.cargo/credentials*", *credentials]
    plantable = [
        f"{root}/**/{name}{tail}"
        for root in ("/w/a", "/w/b")
        for name in (
            ".gitconfig",
            ".gitmodules",
            ".bashrc",
            ".bash_profile",
            ".zshrc",
            ".zprofile",
            ".profile",
            ".ripgreprc",
            ".mcp.json",
            ".vscode",
            ".idea",
            ".claude/commands",
            ".claude/agents",
            ".git/hooks",
        )
        for tail in ("", "/**")
    ] + [f"{root}/**/.git" for root in ("/w/a", "/w/b")]
    assert sandbox_config(
        roots=["/w/a", "/w/b"],
        scratch="/s",
        home="/h",
        agentos_home="/h/.agentos",
        read_only=["/h/.cargo/bin", "/h/.rustup"],
        allowed_domains=["example.com"],
    ) == {
        "filesystem": {
            "denyRead": ["/h", *deny],
            "allowRead": ["/w/a", "/w/b", "/s", "/h/.cargo/bin", "/h/.rustup"],
            "allowWrite": ["/w/a", "/w/b", "/s"],
            "denyWrite": [*deny, *plantable, "/tmp/claude", "/private/tmp/claude"],
        },
        "network": {"allowedDomains": ["example.com"]},
    }


def test_sh_3_a_command_gets_only_the_listed_variables_pointing_into_its_own_scratch_folder() -> (
    None
):
    env = run_env(path="/x/bin:/usr/bin", scratch="/s", home="/h")
    assert env == {
        "PATH": "/x/bin:/usr/bin",
        "HOME": "/s/home",
        "LANG": "en_US.UTF-8",
        "TMPDIR": "/s/tmp",
        "CARGO_HOME": "/s/cargo",
        "RUSTUP_HOME": "/h/.rustup",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": "core.fsmonitor",
        "GIT_CONFIG_VALUE_0": "",
        "GIT_CONFIG_KEY_1": "diff.external",
        "GIT_CONFIG_VALUE_1": "",
    }


def test_sh_3_the_tool_sends_the_expanded_path_the_real_rules_and_nothing_from_its_own_environment(
    world: World, folders: AllowedFolders, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-never-reaches-a-command")
    tool = make_tool(
        world, folders, "echo_run", path="~/.cargo/bin:/usr/bin", read_only=["~/tools"]
    )
    sent = stdout_json(run(tool))
    assert set(sent["env"]) == {
        "PATH",
        "HOME",
        "LANG",
        "TMPDIR",
        "CARGO_HOME",
        "RUSTUP_HOME",
        "GIT_CONFIG_NOSYSTEM",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_KEY_0",
        "GIT_CONFIG_VALUE_0",
        "GIT_CONFIG_KEY_1",
        "GIT_CONFIG_VALUE_1",
        "GIT_CEILING_DIRECTORIES",
    }
    assert sent["env"]["PATH"] == f"{world.home}/.cargo/bin:/usr/bin"
    assert sent["env"]["RUSTUP_HOME"] == f"{world.home}/.rustup"
    assert "GEMINI_API_KEY" not in json.dumps(sent)
    filesystem = sent["config"]["filesystem"]
    scratch = os.path.dirname(sent["env"]["HOME"])
    assert filesystem["allowWrite"] == [str(world.work), scratch]
    assert filesystem["allowRead"] == [str(world.work), scratch, f"{world.home}/tools"]
    assert filesystem["denyRead"][0] == str(world.home)
    assert sent["config"]["network"] == {"allowedDomains": []}


# SH 13: the scratch folder


def test_sh_13_each_run_gets_a_private_scratch_folder_that_is_gone_afterwards(
    world: World, folders: AllowedFolders
) -> None:
    seen = stdout_json(run(make_tool(world, folders, "scratch")))
    assert seen == {key: [True, "0o700"] for key in ("HOME", "TMPDIR", "CARGO_HOME")}
    scratch = scratch_of(world)
    assert scratch.parent == Path(tempfile.gettempdir()).resolve()
    assert scratch.name.startswith("agentos-shell-")
    assert not scratch.exists()


@pytest.mark.parametrize("scenario", ["crash", "garbage", "hang"])
def test_sh_13_the_scratch_folder_is_removed_when_the_run_fails_or_times_out(
    scenario: str, world: World, folders: AllowedFolders
) -> None:
    tool = make_tool(world, folders, scenario, timeout_secs=1)
    with contextlib.suppress(ToolError):
        run(tool)
    assert not scratch_of(world).exists()


def test_sh_13_the_scratch_folder_is_removed_when_the_run_is_cancelled(
    world: World, folders: AllowedFolders
) -> None:
    tool = make_tool(world, folders, "hang", timeout_secs=60)

    async def scenario() -> None:
        task = asyncio.create_task(tool.run({"command": "sleep 100"}))
        while not world.pidfile.exists() or "command" not in world.pidfile.read_text():
            await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert not scratch_of(world).exists()


# SH 4, 5, 7, 18, 19: the result


def test_sh_19_the_result_gives_the_exit_code_then_stdout_then_stderr(
    world: World, folders: AllowedFolders
) -> None:
    output = run(make_tool(world, folders, "exit3"))
    assert output.for_model == "exit code 3\n--- stdout ---\nout\n\n--- stderr ---\nerr\n"
    assert output.for_audit == output.for_model


def test_sh_19_a_command_that_dies_by_a_signal_or_prints_nothing_is_described_as_such(
    world: World, folders: AllowedFolders
) -> None:
    signalled = run(make_tool(world, folders, "signal"))
    assert signalled.for_model == signalled.for_audit == "killed by signal SIGSEGV"
    assert run(make_tool(world, folders, "check_ok")).for_model.startswith("exit code 0")


def test_sh_4_a_command_past_the_timeout_is_reported_as_killed_with_what_it_printed(
    world: World, folders: AllowedFolders
) -> None:
    output = run(make_tool(world, folders, "hang", timeout_secs=1))
    assert output.for_model == (
        "timed out after 1 seconds and was killed\n--- stdout ---\nbefore the hang\n"
    )


def test_sh_7_blocked_actions_appear_in_the_result_under_their_own_heading(
    world: World, folders: AllowedFolders
) -> None:
    output = run(make_tool(world, folders, "violation"))
    assert output.for_model == (
        "exit code 1\n--- sandbox blocked ---\n"
        "deny file-write-create /outside/y.txt\ndeny file-read-data /Users/x/.ssh"
    )
    assert output.for_audit == output.for_model


def test_sh_18_a_domain_the_command_asks_for_is_refused_and_named_in_the_result(
    world: World, folders: AllowedFolders
) -> None:
    output = run(make_tool(world, folders, "ask"))
    assert "answer=False" in output.for_model
    assert output.for_model.endswith(
        "--- sandbox blocked ---\nnetwork access to blocked.example:443 was refused"
    )


def test_sh_5_the_model_gets_a_capped_copy_and_the_audit_log_the_kept_output(
    world: World, folders: AllowedFolders
) -> None:
    output = run(make_tool(world, folders, "big", output_cap_bytes=100))
    model_body = output.for_model.split("\n", 1)[1]
    assert model_body.startswith("--- stdout ---\nxxxx")
    assert "[output truncated:" in output.for_model
    assert len(output.for_model.encode()) < 400
    assert len(output.for_audit.encode()) > 1024 * 1024
    assert "were not kept" in output.for_audit
    assert "[output truncated:" not in output.for_audit


# SH 1, 21, 22


def test_sh_21_the_tool_exists_only_if_the_startup_check_passes(
    world: World, folders: AllowedFolders
) -> None:
    kwargs = {"home": world.home, "agentos_home": world.agentos}
    good = asyncio.run(
        start_shell(
            folders, ShellConfig(), runner_command=[sys.executable, FAKE, "check_ok"], **kwargs
        )
    )
    assert good.name == "shell"
    for scenario, reason in (
        ("check_old", "0.0.83"),
        ("check_bad", "bwrap"),
        ("check_silent", "boom"),
    ):
        with pytest.raises(RunnerError, match=reason):
            asyncio.run(
                start_shell(
                    folders,
                    ShellConfig(),
                    runner_command=[sys.executable, FAKE, scenario],
                    **kwargs,
                )
            )


def test_sh_1_without_node_on_the_configured_path_the_tool_is_not_created(
    world: World, folders: AllowedFolders
) -> None:
    with pytest.raises(RunnerError, match="node"):
        asyncio.run(
            start_shell(
                folders,
                ShellConfig(path="/nonexistent"),
                home=world.home,
                agentos_home=world.agentos,
            )
        )


@pytest.mark.parametrize("scenario", ["crash", "garbage", "wrong_version", "no_exit", "error"])
def test_sh_22_a_runner_failure_fails_the_call_once_and_nothing_is_tried_another_way(
    scenario: str, world: World, folders: AllowedFolders
) -> None:
    with pytest.raises(ToolError, match="shell sandbox failed"):
        run(make_tool(world, folders, scenario))
    assert world.pidfile.read_text().count("runner ") == 1


# SH 20: what the model is told


def test_sh_20_the_tool_registers_and_its_description_gives_the_model_the_rules(
    world: World, folders: AllowedFolders
) -> None:
    tool = make_tool(world, folders, "ok")
    ToolRegistry().register(tool)
    assert argument_types(tool) == {"": "object", "command": "string", "cwd": "string"}
    assert tool.input_schema["required"] == ["command"]
    for fragment in ("network", "$TMPDIR", "mktemp", "allowed folders"):
        assert fragment in tool.description


# The exact edges


def test_sh_5_the_cap_is_exact_and_says_how_much_was_left_out(
    world: World, folders: AllowedFolders
) -> None:
    body = "--- stdout ---\nout\n\n--- stderr ---\nerr\n"
    exact = run(make_tool(world, folders, "exit3", output_cap_bytes=len(body.encode())))
    assert exact.for_model == f"exit code 3\n{body}"
    over = run(make_tool(world, folders, "exit3", output_cap_bytes=len(body.encode()) - 1))
    assert over.for_model.endswith("[output truncated: 1 bytes omitted; the audit log has more]")


def test_sh_5_a_cap_that_falls_inside_a_character_keeps_only_whole_characters(
    world: World, folders: AllowedFolders
) -> None:
    prefix = len(b"--- stdout ---\n")
    output = run(make_tool(world, folders, "accents", output_cap_bytes=prefix + 5))
    assert "--- stdout ---\néé\n[output truncated:" in output.for_model


def test_sh_16_a_command_of_exactly_the_longest_allowed_length_is_valid(
    world: World, folders: AllowedFolders
) -> None:
    tool = make_tool(world, folders, "ok")
    assert isinstance(tool.assess({"command": "x" * 20000}), Risky)
    assert isinstance(tool.assess({"command": "x" * 20001}), Refused)


def test_sh_17_describing_a_call_with_a_bad_command_still_shows_what_was_asked(
    world: World, folders: AllowedFolders
) -> None:
    tool = make_tool(world, folders, "ok")
    assert tool.describe({"command": 5}) == "run in .: 5"
    assert tool.describe({"command": ""}) == "run in .: "


def test_sh_3_the_run_message_names_the_run_the_command_and_the_agentos_folder(
    world: World, folders: AllowedFolders
) -> None:
    sent = stdout_json(run(make_tool(world, folders, "echo_run"), command="echo hi"))
    assert sent["command"] == "echo hi"
    assert len(sent["id"]) == 32
    assert int(sent["id"], 16) >= 0
    filesystem = sent["config"]["filesystem"]
    assert str(world.agentos) in filesystem["denyRead"]
    assert str(world.agentos) in filesystem["denyWrite"]


def test_sh_21_the_tool_started_from_the_check_uses_the_configured_path_limits_and_runner_env(
    world: World, folders: AllowedFolders
) -> None:
    kwargs = {"home": world.home, "agentos_home": world.agentos}
    config = ShellConfig(timeout_secs=1, path="/usr/bin:/bin")
    echo = asyncio.run(
        start_shell(folders, config, runner_command=[sys.executable, FAKE, "echo_env"], **kwargs)
    )
    seen = stdout_json_text(run(echo)).split()
    assert {"PATH", "HOME", "LANG"} <= set(seen)
    assert not {"path", "home", "lang"} & set(seen)
    hang = asyncio.run(
        start_shell(folders, config, runner_command=[sys.executable, FAKE, "hang"], **kwargs)
    )
    assert run(hang).for_model.startswith("timed out after 1 seconds")


def test_sh_1_the_node_found_on_the_configured_path_runs_the_runner_script(
    world: World, folders: AllowedFolders
) -> None:
    bin_folder = world.base / "bin"
    bin_folder.mkdir()
    ready = {"v": 1, "type": "ready", "srt_version": "0.0.84", "platform": "x", "ok": True}
    node = bin_folder / "node"
    node.write_text(f"#!/bin/sh\necho '{json.dumps({**ready, 'errors': [], 'warnings': []})}'\n")
    node.chmod(0o755)
    tool = asyncio.run(
        start_shell(
            folders,
            ShellConfig(path=f"{bin_folder}:/usr/bin"),
            home=world.home,
            agentos_home=world.agentos,
        )
    )
    assert tool.name == "shell"


# NET 5 and 7: asking the user about a blocked address while a command runs


def run_asked(tool: ShellTool, asker: Asker | None, command: str = "true") -> ToolOutput:
    async def go() -> ToolOutput:
        token = network_asker.set(asker)
        try:
            return await tool.run({"command": command})
        finally:
            network_asker.reset(token)

    return asyncio.run(go())


NOTE = "this is an address on your own machine or network"


def test_net_5_an_address_the_user_allows_goes_through_for_that_command_with_the_set_wait(
    world: World, folders: AllowedFolders
) -> None:
    asker = Asker(True)
    tool = make_tool(world, folders, "ask", domain_approval_timeout_secs=30)
    output = run_asked(tool, asker)
    assert "answer=True" in output.for_model
    assert "sandbox blocked" not in output.for_model
    assert asker.asked == [("blocked.example", 443, "", 30)]


def test_net_5_the_default_wait_is_two_minutes(world: World, folders: AllowedFolders) -> None:
    asker = Asker(True)
    run_asked(make_tool(world, folders, "ask"), asker)
    assert asker.asked[0][3] == 120


def test_net_5_an_address_the_user_refuses_is_named_in_the_result(
    world: World, folders: AllowedFolders
) -> None:
    output = run_asked(make_tool(world, folders, "ask"), Asker(False))
    assert "answer=False" in output.for_model
    assert output.for_model.endswith(
        "--- sandbox blocked ---\nnetwork access to blocked.example:443 was refused"
    )


def test_net_5_with_nobody_to_ask_every_address_is_refused(
    world: World, folders: AllowedFolders
) -> None:
    output = run_asked(make_tool(world, folders, "ask"), None)
    assert "answer=False" in output.for_model
    assert "blocked.example:443 was refused" in output.for_model


def test_net_5_an_address_asked_about_twice_in_one_command_is_put_to_the_user_once(
    world: World, folders: AllowedFolders
) -> None:
    asker = Asker(True)
    output = run_asked(make_tool(world, folders, "ask_twice"), asker)
    assert "answers=True,True" in output.for_model
    assert len(asker.asked) == 1
    refused = Asker(False)
    output = run_asked(make_tool(world, folders, "ask_twice"), refused)
    assert "answers=False,False" in output.for_model
    assert len(refused.asked) == 1
    assert output.for_model.count("blocked.example:443 was refused") == 1


def test_net_5_only_five_different_addresses_are_asked_about_and_the_result_says_so(
    world: World, folders: AllowedFolders
) -> None:
    asker = Asker()
    output = run_asked(make_tool(world, folders, "ask_many"), asker)
    assert [host for host, *_ in asker.asked] == [f"h{n}.example" for n in range(5)]
    assert "answers=True,True,True,True,True,False,False,False" in output.for_model
    assert "only the first 5 addresses were asked about" in output.for_model
    for number in (5, 6, 7):
        assert f"h{number}.example:443 was refused" in output.for_model
    assert "h4.example:443 was refused" not in output.for_model


def test_net_5_the_next_command_is_blocked_again_and_asked_again(
    world: World, folders: AllowedFolders
) -> None:
    asker = Asker(True, False)
    tool = make_tool(world, folders, "ask")
    assert "answer=True" in run_asked(tool, asker).for_model
    assert "answer=False" in run_asked(tool, asker).for_model
    assert len(asker.asked) == 2


def test_net_5_cancelling_the_question_kills_the_command_removes_its_scratch_and_goes_on_up(
    world: World, folders: AllowedFolders
) -> None:
    tool = make_tool(world, folders, "ask")
    with pytest.raises(UserCancelled):
        run_asked(tool, Asker(cancel=True))
    assert not scratch_of(world).exists()


@pytest.mark.parametrize(
    "host",
    [
        "localhost",
        "LocalHost",
        "localhost.",
        "app.localhost",
        "127.0.0.1",
        "127.1",
        "2130706433",
        "0x7f000001",
        "10.0.0.5",
        "192.168.1.20",
        "172.16.0.9",
        "169.254.169.254",
        "0.0.0.0",
        "100.64.0.1",
        "::1",
        "[::1]",
        "fe80::1",
        "fd00::5",
        "::ffff:127.0.0.1",
    ],
)
def test_net_7_an_address_on_your_own_machine_or_network_carries_the_note(
    host: str, world: World, folders: AllowedFolders
) -> None:
    asker = Asker(False)
    run_asked(make_tool(world, folders, "ask_command"), asker, f"{host} 8080")
    assert asker.asked[0][:3] == (host, 8080, NOTE)


@pytest.mark.parametrize(
    "host",
    ["example.com", "localhost.example.com", "api.github.com", "8.8.8.8", "2001:4860:4860::8888"],
)
def test_net_7_a_public_address_has_no_note(
    host: str, world: World, folders: AllowedFolders
) -> None:
    asker = Asker(False)
    run_asked(make_tool(world, folders, "ask_command"), asker, f"{host} -")
    assert asker.asked[0] == (host, None, "", 120)


def test_net_9_a_domain_allowed_while_running_goes_into_the_next_commands_sandbox(
    world: World, folders: AllowedFolders
) -> None:
    tool = make_tool(world, folders, "echo_run", allowed_domains=["a.example"])
    before = stdout_json(run(tool))["config"]["network"]["allowedDomains"]
    assert before == ["a.example"]
    tool.allow_domain("b.example:443")
    after = stdout_json(run(tool))["config"]["network"]["allowedDomains"]
    assert after == ["a.example", "b.example:443"]
    tool.allow_domain("b.example:443")
    again = stdout_json(run(tool))["config"]["network"]["allowedDomains"]
    assert again == ["a.example", "b.example:443"]


def test_ask_5_a_command_trusted_while_running_stops_asking_from_the_next_call(
    world: World, folders: AllowedFolders
) -> None:
    tool = make_tool(world, folders, "ok")
    args: JsonObject = {"command": "pytest -q && git add ."}
    assert isinstance(tool.assess(args), Risky)
    tool.trust(("pytest",))
    assert isinstance(tool.assess(args), Risky)
    tool.trust(("git", "add"))
    assert isinstance(tool.assess(args), Safe)
    assert dict(asyncio.run(tool.run(args)).audit_fields) == {"tier": "1", "rule": "trusted"}


# ASK 4, 6, 7, 9 and 10: the tier decides whether the user is asked


def test_ask_4_a_read_only_command_runs_without_a_question_inside_the_sandbox_and_is_audited(
    world: World, folders: AllowedFolders
) -> None:
    tool = make_tool(world, folders, "ok")
    args: JsonObject = {"command": "git status | grep x"}
    assert isinstance(tool.assess(args), Safe)
    assert isinstance(decide(tool, args), Allow)
    output = asyncio.run(tool.run(args))
    assert runner_started(world)
    assert dict(output.audit_fields) == {"tier": "0"}


# FIX 3: a read-only git command runs without asking only in a real repository

GIT_STATUS_IN_SUB: JsonObject = {"command": "git status", "cwd": "sub"}


def test_fix_3_git_status_in_a_real_repository_folder_runs_without_asking(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / ".git").mkdir()
    tool = make_tool(world, folders, "ok")
    assert isinstance(tool.assess(GIT_STATUS_IN_SUB), Safe)
    assert isinstance(tool.assess({"command": "git status"}), Safe)


def test_fix_3_git_status_asks_when_dot_git_is_a_file(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / ".git").write_text("gitdir: elsewhere\n")
    tool = make_tool(world, folders, "ok")
    assert isinstance(tool.assess(GIT_STATUS_IN_SUB), Risky)


def test_fix_3_git_status_asks_when_dot_git_is_a_link(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / ".git").symlink_to(world.outside)
    tool = make_tool(world, folders, "ok")
    assert isinstance(tool.assess(GIT_STATUS_IN_SUB), Risky)


def test_fix_3_git_status_with_no_repository_runs_without_asking(
    world: World, folders: AllowedFolders
) -> None:
    tool = make_tool(world, folders, "ok")
    assert isinstance(tool.assess(GIT_STATUS_IN_SUB), Safe)


def test_fix_3_a_repository_only_above_the_allowed_folder_does_not_make_git_ask(
    world: World, folders: AllowedFolders
) -> None:
    (world.base / ".git").write_text("gitdir: elsewhere\n")
    tool = make_tool(world, folders, "ok")
    assert isinstance(tool.assess(GIT_STATUS_IN_SUB), Safe)


def test_fix_3_a_dot_git_file_does_not_matter_to_a_command_that_is_not_git(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / ".git").write_text("gitdir: elsewhere\n")
    tool = make_tool(world, folders, "ok")
    assert isinstance(tool.assess({"command": "ls | grep x"}), Safe)


def test_fix_3_git_later_in_a_line_asks_when_dot_git_is_a_file(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / ".git").write_text("gitdir: elsewhere\n")
    tool = make_tool(world, folders, "ok")
    assert isinstance(tool.assess({"command": "ls && git log"}), Risky)


def test_fix_3_git_cannot_look_for_a_repository_above_the_allowed_folder(
    world: World, folders: AllowedFolders
) -> None:
    tool = make_tool(world, folders, "echo_run")
    assert stdout_json(run(tool))["env"]["GIT_CEILING_DIRECTORIES"] == str(world.base)


def test_fix_3_a_command_gets_git_settings_that_cannot_start_a_program() -> None:
    env = run_env(path="/x", scratch="/s", home="/h")
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"
    count = int(env["GIT_CONFIG_COUNT"])
    settings = {env[f"GIT_CONFIG_KEY_{n}"]: env[f"GIT_CONFIG_VALUE_{n}"] for n in range(count)}
    assert settings == {"core.fsmonitor": "", "diff.external": ""}


def test_ask_6_a_trusted_project_command_runs_without_a_question_and_the_audit_says_so(
    world: World, folders: AllowedFolders
) -> None:
    tool = make_tool(world, folders, "ok", trusted=(("uv", "run", "pytest"), ("git", "add")))
    args: JsonObject = {"command": "uv run pytest -q && git add a.py"}
    assert isinstance(tool.assess(args), Safe)
    assert isinstance(decide(tool, args), Allow)
    assert dict(asyncio.run(tool.run(args)).audit_fields) == {"tier": "1", "rule": "trusted"}


def test_ask_6_a_project_command_that_is_not_trusted_asks_and_its_audit_has_no_rule(
    world: World, folders: AllowedFolders
) -> None:
    tool = make_tool(world, folders, "ok", trusted=(("git", "add"),))
    args: JsonObject = {"command": "pytest"}
    assert isinstance(decide(tool, args), NeedsApproval)
    assert dict(asyncio.run(tool.run(args)).audit_fields) == {"tier": "1"}


@pytest.mark.parametrize(
    "command",
    [
        "git add a.py && git push",  # tier 3, chained after a trusted command
        "git add a.py && curl example.com",  # tier 2
        "git add $(whoami)",  # unclear
        "git add a.py > out",  # unclear
        "git push",  # a longer or different command than the rule
    ],
)
def test_ask_6_and_7_a_trusted_rule_never_covers_a_riskier_or_different_command(
    world: World, folders: AllowedFolders, command: str
) -> None:
    tool = make_tool(world, folders, "ok", trusted=(("git", "add"),))
    assert isinstance(tool.assess({"command": command}), Risky)


def test_ask_7_a_trusted_rule_does_not_stop_a_destructive_or_network_command_from_asking(
    world: World, folders: AllowedFolders
) -> None:
    tool = make_tool(world, folders, "ok", trusted=(("rm",), ("curl",)))
    for command in ("rm -rf build", "curl example.com"):
        assert isinstance(decide(tool, {"command": command}), NeedsApproval)


def test_ask_7_a_forbidden_command_is_refused_without_a_question_and_nothing_starts(
    world: World, folders: AllowedFolders
) -> None:
    tool = make_tool(world, folders, "ok", trusted=(("dd",),))
    args: JsonObject = {"command": "dd if=x of=y"}
    assert isinstance(tool.assess(args), Refused)
    rejected = decide(tool, args)
    assert isinstance(rejected, Reject)
    assert rejected.reason.startswith("tier 4")
    assert not runner_started(world)


@pytest.mark.parametrize(
    ("command", "start"),
    [
        ("pytest", "tier 1"),
        ("curl example.com", "tier 2"),
        ("rm -rf build", "tier 3"),
        ("ls $(whoami)", "unclear"),
    ],
)
def test_ask_9_the_question_the_user_sees_starts_with_the_tier_and_reason(
    world: World, folders: AllowedFolders, command: str, start: str
) -> None:
    tool = make_tool(world, folders, "ok")
    decision = decide(tool, {"command": command})
    assert isinstance(decision, NeedsApproval)
    assert decision.reason.startswith(start)
    assert len(decision.reason) > len(start) + 2


def test_ins_runner_script_prefers_the_checkout_copy_over_a_packaged_one(tmp_path: Path) -> None:
    package = tmp_path / "src" / "agentos"
    for folder in (package / "srt-runner", tmp_path / "srt-runner"):
        folder.mkdir(parents=True)
        (folder / "runner.mjs").write_text("")
    assert find_runner_script(package) == tmp_path / "srt-runner" / "runner.mjs"


def test_ins_runner_script_falls_back_to_the_packaged_copy(tmp_path: Path) -> None:
    package = tmp_path / "site-packages" / "agentos"
    (package / "srt-runner").mkdir(parents=True)
    (package / "srt-runner" / "runner.mjs").write_text("")
    assert find_runner_script(package) == package / "srt-runner" / "runner.mjs"


def _runner_env_names(
    world: World, folders: AllowedFolders, monkeypatch: pytest.MonkeyPatch, flag: str | None
) -> set[str]:
    monkeypatch.setenv("SECRET_TOKEN", "x")
    if flag is None:
        monkeypatch.delenv("AGENTOS_IN_CONTAINER", raising=False)
    else:
        monkeypatch.setenv("AGENTOS_IN_CONTAINER", flag)
    tool = asyncio.run(
        start_shell(
            folders,
            ShellConfig(timeout_secs=1, path="/usr/bin:/bin"),
            home=world.home,
            agentos_home=world.agentos,
            runner_command=[sys.executable, FAKE, "echo_env"],
        )
    )
    # macOS adds this name to every process by itself
    return set(stdout_json_text(run(tool)).split()) - {"__CF_USER_TEXT_ENCODING"}


def test_dkr_5_runner_env_is_scrubbed_unless_the_container_flag_is_exactly_1(
    world: World, folders: AllowedFolders, monkeypatch: pytest.MonkeyPatch
) -> None:
    for flag in (None, "0", "", "true"):
        assert _runner_env_names(world, folders, monkeypatch, flag) == {"PATH", "HOME", "LANG"}
    assert _runner_env_names(world, folders, monkeypatch, "1") == {
        "PATH",
        "HOME",
        "LANG",
        "AGENTOS_IN_CONTAINER",
    }

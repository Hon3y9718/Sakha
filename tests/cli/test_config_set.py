"""Acceptance tests for `agentos config set` (PLAN CFGX 4, 5 and 7)."""

import os
import stat
from pathlib import Path

import pytest

from agentos.cli.commands import USAGE
from agentos.cli.usage import command_usage
from agentos.core.audit import Actor
from agentos.core.config import parse_config
from agentos.core.secrets import Redactor
from agentos.core.settings import differences
from agentos.store.audit import SqliteAuditLog
from tests.support.terminal import Terminal, configured

FILE = """# my settings
model = "openai:gpt-test"  # the default

[files]
allowed = ["~/work"]  # keep

[shell]
trusted = ["ls"]
"""

# Every name `config set` may change, with a value the config accepts.
SETTABLE = {
    "model": "openai:gpt-other",
    "max_steps": "30",
    "max_output_tokens": "2000",
    "files.max_read_bytes": "5000",
    "shell.timeout_secs": "90",
    "shell.domain_approval_timeout_secs": "30",
    "shell.output_cap_bytes": "8000",
    "server.port": "9000",
    "server.daily_spend_limit_usd": "2.5",
    "server.max_running_tasks": "3",
    "server.approval_timeout_secs": "600",
    "orders.catch_up_minutes": "30",
    "orders.min_interval_minutes": "30",
    "orders.max_parallel": "3",
    "orders.daily_token_budget": "1000",
    "orders.approval_wait_minutes": "30",
    "skills.catalogue_chars": "1000",
    "skills.description_chars": "100",
    "skills.warn_above": "20",
}

# What touches permissions, secrets or where code runs, and what to use instead.
SECURITY = {
    "grants": "/folders",
    "grants.folder": "/folders",
    "files.allowed": "agentos folders",
    "shell.trusted": "trust",
    "shell.allowed_domains": "domain",
    "shell.read_only": "by hand",
    "shell.path": "by hand",
    "shell.enabled": "by hand",
    "orders.enabled": "agentos orders",
    "policy": "by hand",
    "policy.always_risky": "by hand",
    "policy.trusted_external": "by hand",
    "secrets": "agentos keys",
    "secrets.openai": "agentos keys",
    "connectors": "connectors",
    "connectors.google": "connectors",
    "connectors.google.questions": "connectors",
    "mode": "by hand",
    "server.listen": "by hand",
}


def file_of(term: Terminal) -> Path:
    return term.agentos / "config.toml"


def events(term: Terminal) -> list[tuple[str, str, dict[str, object], Actor]]:
    log = SqliteAuditLog(term.agentos / "agentos.db", Redactor([]))
    try:
        return [
            (e.kind, e.outcome, dict(e.detail), e.actor)
            for e in log.without_task()
            if e.kind.startswith("config_")
        ]
    finally:
        log.close()


@pytest.mark.parametrize("name", sorted(SETTABLE))
def test_cfgx_7_each_plain_setting_can_be_set_and_the_file_stays_valid(
    tmp_path: Path, name: str
) -> None:
    term = configured(tmp_path, FILE)
    assert term.run("config", "set", name, SETTABLE[name]) == 0
    assert f"{name} = " in "\n".join(term.out) or name in "\n".join(term.out)
    parse_config(file_of(term).read_text())
    term.out.clear()
    assert term.run("config", "show") == 0
    assert any(line.startswith(f"{name} = ") and "(file)" in line for line in term.out)
    assert stat.S_IMODE(file_of(term).stat().st_mode) == 0o600


def test_cfgx_6_setting_one_value_changes_only_that_line(tmp_path: Path) -> None:
    term = configured(tmp_path, FILE)
    assert term.run("config", "set", "model", "openai:gpt-other") == 0
    assert file_of(term).read_text() == FILE.replace("gpt-test", "gpt-other")
    assert term.run("config", "set", "shell.timeout_secs", "90") == 0
    assert file_of(term).read_text() == (
        FILE.replace("gpt-test", "gpt-other") + "timeout_secs = 90\n"
    )
    assert term.run("config", "set", "max_steps", "7") == 0
    assert (
        file_of(term)
        .read_text()
        .startswith(
            '# my settings\nmodel = "openai:gpt-other"  # the default\nmax_steps = 7\n\n[files]\n'
        )
    )


def test_cfgx_7_a_change_is_audited_before_and_after_it_is_made(tmp_path: Path) -> None:
    term = configured(tmp_path, FILE)
    assert term.run("config", "set", "max_steps", "7") == 0
    user = Actor("user", "cli")
    assert events(term) == [
        ("config_change_requested", "ok", {"setting": "max_steps", "from": "20", "to": "7"}, user),
        ("config_changed", "ok", {"setting": "max_steps", "from": "20", "to": "7"}, user),
    ]


@pytest.mark.parametrize("name", sorted(SECURITY))
def test_cfgx_7_a_security_setting_is_refused_with_the_way_to_change_it(
    tmp_path: Path, name: str
) -> None:
    term = configured(tmp_path, FILE)
    assert term.run("config", "set", name, "x") == 2
    assert SECURITY[name] in "\n".join(term.err)
    assert file_of(term).read_text() == FILE
    assert not (term.agentos / "agentos.db").exists()
    assert term.out == []


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("max_steps", "abc"),
        ("max_steps", "0"),
        ("max_steps", "99999999"),
        ("max_steps", "true"),
        ("max_steps", '"7"'),
        ("max_steps", "[1, 2]"),
        ("max_steps", "{ a = 1 }"),
        ("max_steps", ""),
        ("max_steps", '7\nfiles.allowed = ["/"]'),
        ("max_steps", "7\n[grants]\nfolder = []"),
        ("max_steps", '7 # note\n[shell]\ntrusted = ["rm"]'),
        ("model", "nonsense"),
        ("model", ""),
        ("model", 'openai:gpt"\n[files]\nallowed = ["/"]\nx = "'),
        ("server.port", "80"),
        ("server.daily_spend_limit_usd", "-1"),
    ],
)
def test_cfgx_7_a_value_the_config_would_refuse_leaves_the_file_unchanged(
    tmp_path: Path, name: str, value: str
) -> None:
    term = configured(tmp_path, FILE)
    assert term.run("config", "set", name, value) == 2
    assert term.err
    assert file_of(term).read_text() == FILE
    assert not (term.agentos / "agentos.db").exists()


def test_cfgx_7_a_name_that_is_not_a_setting_is_refused(tmp_path: Path) -> None:
    term = configured(tmp_path, FILE)
    for name in ("nonsense", "shell.nonsense", "max_steps.x", "", "MAX_STEPS", "devices"):
        term.err.clear()
        assert term.run("config", "set", name, "1") == 2
        assert term.err
        assert USAGE not in "\n".join(term.err)
        if name != "devices":  # a runtime record: refused with its own message
            assert command_usage("config") in term.err
    assert file_of(term).read_text() == FILE


def test_cfgx_7_set_needs_a_name_and_a_value_and_the_usage_lists_it(tmp_path: Path) -> None:
    term = configured(tmp_path, FILE)
    for words in (["set"], ["set", "max_steps"], ["set", "max_steps", "1", "2"]):
        term.err.clear()
        assert term.run("config", *words) == 2
        assert term.err == ["config set takes a NAME and a VALUE", command_usage("config")]
    assert file_of(term).read_text() == FILE
    assert "config set" in USAGE


def test_cfgx_7_set_with_no_config_file_creates_none_unless_it_sets_the_model(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path)
    assert term.run("config", "set", "max_steps", "7") == 2
    assert not file_of(term).exists()
    assert term.run("config", "set", "model", "openai:gpt-test") == 0
    config = parse_config(file_of(term).read_text())
    assert str(config.model) == "openai:gpt-test"
    assert [name for name, _, _ in differences(config)] == ["model"]
    assert stat.S_IMODE(file_of(term).stat().st_mode) == 0o600


def test_cfgx_7_a_file_that_is_already_invalid_is_left_alone(tmp_path: Path) -> None:
    term = configured(tmp_path, 'model = "openai:gpt-test"\nmax_steps = "many"\n')
    assert term.run("config", "set", "shell.timeout_secs", "90") == 2
    assert file_of(term).read_text() == 'model = "openai:gpt-test"\nmax_steps = "many"\n'


def test_cfgx_7_when_the_change_cannot_be_recorded_nothing_is_changed(tmp_path: Path) -> None:
    term = configured(tmp_path, FILE)
    (term.agentos / "agentos.db").mkdir()
    assert term.run("config", "set", "max_steps", "7") == 1
    assert term.err[-1] == "the change could not be recorded, so it was not made"
    assert file_of(term).read_text() == FILE


def test_cfgx_7_a_refused_text_with_hiding_characters_is_shown_escaped(tmp_path: Path) -> None:
    term = configured(tmp_path, FILE)
    assert term.run("config", "set", "a\u202eb", "1") == 2
    assert "\u202e" not in term.printed


def test_cfgx_7_a_change_says_what_was_set_and_where(tmp_path: Path) -> None:
    term = configured(tmp_path, FILE)
    assert term.run("config", "set", "max_steps", "7") == 0
    assert term.out == [f"max_steps = 7 in {file_of(term)}"]
    assert term.err == []


def test_cfgx_7_a_value_the_config_refuses_is_explained_with_the_problem(tmp_path: Path) -> None:
    term = configured(tmp_path, FILE)
    assert term.run("config", "set", "server.port", "80") == 2
    assert term.err[0] == "server.port was not changed:"
    assert "server.port" in "\n".join(term.err[1:])
    term.err.clear()
    assert term.run("config", "set", "max_steps", "abc") == 2
    assert term.err == [
        "max_steps was not changed: the value is not a number or text the setting takes"
    ]


def test_cfgx_5_a_file_that_cannot_be_replaced_is_reported_audited_and_left_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    term = configured(tmp_path, FILE)

    def refuse(*_args: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "replace", refuse)
    assert term.run("config", "set", "max_steps", "8") == 1
    assert term.err == ["max_steps was not changed: No space left on device"]
    assert file_of(term).read_text() == FILE
    kind, outcome, detail, _actor = events(term)[-1]
    assert (kind, outcome) == ("config_changed", "error")
    assert detail == {
        "setting": "max_steps",
        "from": "20",
        "to": "8",
        "reason": "No space left on device",
    }
    assert [p.name for p in term.agentos.iterdir() if p.name.startswith(".")] == []


def test_prx_4_the_public_address_can_be_set_on_the_console(tmp_path: Path) -> None:
    term = configured(tmp_path, FILE)
    assert term.run("config", "set", "server.public_url", "https://access.sakha.dev") == 0
    assert parse_config(file_of(term).read_text()).server.public_url == "https://access.sakha.dev"


def test_prx_4_a_bad_public_address_is_refused_and_not_written(tmp_path: Path) -> None:
    term = configured(tmp_path, FILE)
    assert term.run("config", "set", "server.public_url", "http://access.sakha.dev") != 0
    assert file_of(term).read_text() == FILE

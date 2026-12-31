"""Acceptance tests for running wizards and `agentos doctor` (docs/PLAN.md, WIZ 1 to 4, 16, 17)."""

import os
import stat
import sys
from pathlib import Path

from agentos.cli.commands import USAGE
from agentos.cli.home import DATABASE_NAME
from agentos.cli.wizards import registry, run_wizard_command
from agentos.core.config import parse_config
from agentos.core.secrets import Redactor
from agentos.core.wizard import Risk, Step, StepError, Wizard
from agentos.store.audit import SqliteAuditLog
from tests.support.keychain import FakeKeychain
from tests.support.terminal import FAKE_RUNNER, KEY, Terminal, configured


class Machine:
    """One stand-in thing a wizard sets up, and a count of how often it was changed."""

    def __init__(self, risk: Risk = Risk.SAFE, fails: str | None = None) -> None:
        self.done = False
        self.changes = 0
        self.checks = 0
        self._fails = fails
        self.risk = risk

    def wizard(self) -> Wizard:
        def do() -> None:
            if self._fails:
                raise StepError(self._fails)
            self.changes += 1
            self.done = True

        def check() -> bool:
            self.checks += 1
            return self.done

        step = Step(
            "thing", "Sets up the thing.", "do it by hand", check, do, lambda: self.done,
            self.risk, "" if self.risk is Risk.SAFE else "install the thing",
        )  # fmt: skip
        return Wizard("thing", "agentos thing", (step,))


def events(term: Terminal) -> list[tuple[str, str]]:
    log = SqliteAuditLog(term.agentos / DATABASE_NAME, Redactor([]))
    try:
        return [(e.kind, e.outcome) for e in log.without_task()]
    finally:
        log.close()


# WIZ 3


def test_wiz_3_check_prints_each_step_exits_1_and_creates_nothing(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    machine = Machine()
    assert run_wizard_command(machine.wizard(), term.env(), ["--check"]) == 1
    assert term.out == ["needed: thing - do it by hand"]
    assert machine.changes == 0
    assert not term.agentos.exists()  # not even the folder, and so no audit database


def test_wiz_3_check_exits_0_when_every_step_is_done(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    machine = Machine()
    machine.done = True
    assert run_wizard_command(machine.wizard(), term.env(), ["--check"]) == 0
    assert term.out == ["done: thing"]


def test_wiz_3_an_unknown_option_prints_the_usage_and_exits_2(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert run_wizard_command(Machine().wizard(), term.env(), ["--bogus"]) == 2
    assert not term.agentos.exists()


# WIZ 1 and 17


def test_wiz_1_a_wizard_runs_and_a_second_run_changes_nothing(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    machine = Machine()
    assert run_wizard_command(machine.wizard(), term.env(), []) == 0
    assert run_wizard_command(machine.wizard(), term.env(), []) == 0
    assert machine.changes == 1


def test_wiz_17_the_run_is_in_the_audit_log_with_no_task(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    run_wizard_command(Machine().wizard(), term.env(), [])
    assert events(term) == [
        ("wizard_started", "ok"),
        ("wizard_step_started", "ok"),
        ("wizard_step_finished", "ok"),
        ("wizard_finished", "ok"),
    ]


def test_wiz_1_a_failing_step_exits_1_and_says_how_to_do_it_by_hand(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert run_wizard_command(Machine(fails="no space left").wizard(), term.env(), []) == 1
    assert "no space left" in term.printed
    assert "do it by hand" in term.printed


# WIZ 2


def test_wiz_2_with_no_terminal_a_risky_step_is_not_run(tmp_path: Path) -> None:
    term = Terminal(tmp_path, interactive=False)
    machine = Machine(Risk.SAVES_SECRET)
    assert run_wizard_command(machine.wizard(), term.env(), []) == 1
    assert machine.changes == 0


def test_wiz_2_a_yes_lets_the_step_run(tmp_path: Path) -> None:
    term = Terminal(tmp_path, "y")
    machine = Machine(Risk.INSTALLS)
    assert run_wizard_command(machine.wizard(), term.env(), []) == 0
    assert machine.changes == 1
    assert ("wizard_step_finished", "ok") in events(term)


def test_wiz_2_a_refusal_is_audited_as_denied(tmp_path: Path) -> None:
    term = Terminal(tmp_path, "")
    run_wizard_command(Machine(Risk.INSTALLS).wizard(), term.env(), [])
    assert events(term)[-1] == ("wizard_finished", "denied")


# WIZ 4


def test_wiz_4_the_key_typed_into_the_key_step_never_reaches_the_screen_or_the_audit_log(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path, "y", KEY)
    term.keychain = FakeKeychain(error=RuntimeError(f"keychain echoes {KEY}"))
    term.environ = {}
    wizard = next(w for w in registry(term.env()) if w.name == "key")
    run_wizard_command(wizard, term.env(), [])
    shown = term.printed + repr(events(term))
    log = (term.agentos / DATABASE_NAME).read_bytes()
    assert KEY not in shown
    assert KEY.encode() not in log


# WIZ 16


def test_wiz_16_doctor_on_a_good_setup_reports_nothing_and_exits_0(tmp_path: Path) -> None:
    term = configured(tmp_path)
    assert term.run("doctor") == 0
    assert "problem:" not in term.printed


def test_wiz_16_doctor_names_the_command_that_fixes_a_missing_key(tmp_path: Path) -> None:
    term = configured(tmp_path)
    term.environ = {}
    assert term.run("doctor") == 1
    assert "agentos keys" in term.printed


def test_wiz_16_doctor_changes_nothing_on_a_machine_with_no_setup(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run("doctor") == 1
    assert "agentos keys" in term.printed
    assert not term.agentos.exists()


def test_wiz_16_doctor_reports_a_folder_others_can_read_and_leaves_it_as_it_is(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    os.chmod(term.agentos, 0o755)
    assert term.run("doctor") == 1
    assert "chmod 700" in term.printed
    assert stat.S_IMODE(term.agentos.stat().st_mode) == 0o755
    assert not (term.agentos / DATABASE_NAME).exists()


def test_wiz_16_doctor_is_in_the_usage() -> None:
    assert "agentos doctor" in USAGE


def test_wiz_16_doctor_writes_out_control_characters_in_the_folder_name(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    term.environ = {"AGENTOS_HOME": str(tmp_path / "bad\x1b[31mname")}
    (tmp_path / "bad\x1b[31mname").mkdir(mode=0o755)
    assert term.run("doctor") == 1
    assert "\x1b" not in term.printed
    assert "\\u{001B}" in term.printed


# WIZ 5

FRESH_ANSWERS = ["openai", "y", KEY]


def fresh_setup(tmp_path: Path, *answers: str) -> Terminal:
    """A machine with no setup and no key anywhere."""
    term = Terminal(tmp_path, *answers)
    term.environ = {}
    return term


def test_wiz_5_setup_on_a_fresh_home_saves_the_model_and_key_and_checks_the_sandbox(
    tmp_path: Path,
) -> None:
    term = fresh_setup(tmp_path, *FRESH_ANSWERS)
    assert term.run("setup") == 0
    config = parse_config((term.agentos / "config.toml").read_text())
    assert str(config.model) == "openai:gpt-4.1-mini"
    assert KEY in term.keychain.items.values()
    assert stat.S_IMODE(term.agentos.stat().st_mode) == 0o700
    assert stat.S_IMODE((term.agentos / "config.toml").stat().st_mode) == 0o600
    assert "done: sandbox check" in term.out
    assert events(term)[-1] == ("wizard_finished", "ok")


def test_wiz_5_a_second_run_after_a_full_run_asks_nothing_and_changes_nothing(
    tmp_path: Path,
) -> None:
    term = fresh_setup(tmp_path, *FRESH_ANSWERS)
    term.run("setup")
    config = (term.agentos / "config.toml").read_text()
    saved = dict(term.keychain.items)
    assert term.run("setup") == 0  # no answers left: any question would fail the test
    assert (term.agentos / "config.toml").read_text() == config
    assert term.keychain.items == saved


def test_wiz_5_check_on_a_fresh_home_exits_1_and_creates_nothing(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    term.environ = {}
    assert term.run("setup", "--check") == 1
    assert not term.agentos.exists()


def test_wiz_5_a_refusal_to_save_the_key_leaves_the_keychain_and_config_unchanged(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    term.environ = {}
    before = (term.agentos / "config.toml").read_text()
    term.answers = ["n"]
    assert term.run("setup") == 1
    assert term.keychain.items == {}
    assert (term.agentos / "config.toml").read_text() == before


def test_wiz_5_the_typed_key_never_reaches_the_screen_or_the_audit_log(tmp_path: Path) -> None:
    term = fresh_setup(tmp_path, *FRESH_ANSWERS)
    term.keychain = FakeKeychain(error=RuntimeError(f"keychain echoes {KEY}"))
    term.run("setup")
    assert KEY not in term.printed + repr(events(term))
    assert KEY.encode() not in (term.agentos / DATABASE_NAME).read_bytes()


def test_wiz_5_a_sandbox_that_does_not_work_fails_the_setup_with_the_reason(
    tmp_path: Path,
) -> None:
    term = fresh_setup(tmp_path, *FRESH_ANSWERS)
    term.runner = [sys.executable, FAKE_RUNNER, "check_bad"]
    assert term.run("setup") == 1
    assert "bwrap is missing" in term.printed
    assert events(term)[-1] == ("wizard_finished", "error")


def test_wiz_5_setup_with_no_terminal_changes_nothing_and_says_how_to_do_it_by_hand(
    tmp_path: Path,
) -> None:
    term = Terminal(tmp_path, interactive=False)
    term.environ = {}
    assert term.run("setup") == 1
    assert not (term.agentos / "config.toml").exists()
    assert "config.toml" in term.printed


def test_wiz_5_doctor_names_agentos_setup_for_what_setup_fixes(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    term.environ = {}
    assert term.run("doctor") == 1
    assert "agentos setup" in term.printed
    assert term.printed.count("problem: key") == 1


def test_wiz_5_setup_is_in_the_usage() -> None:
    assert "agentos setup" in USAGE


# ONB 1, 3, 4, 7, 8


def test_onb_1_setup_asks_only_the_provider_and_the_key_and_enter_takes_the_default(
    tmp_path: Path,
) -> None:
    term = fresh_setup(tmp_path, "", "y", KEY)  # a third question would run out of answers
    assert term.run("setup") == 0
    config = parse_config((term.agentos / "config.toml").read_text())
    assert str(config.model) == "openai:gpt-4.1-mini"
    assert config.files.allowed == ()
    assert term.answers == []


def test_onb_1_enter_instead_of_a_key_goes_back_to_the_provider_question(tmp_path: Path) -> None:
    term = fresh_setup(tmp_path, "", "y", "", "gemini", KEY)
    assert term.run("setup") == 0
    config = parse_config((term.agentos / "config.toml").read_text())
    assert config.model.provider.value == "gemini"
    assert KEY in term.keychain.items.values()
    assert KEY not in (term.agentos / "config.toml").read_text()


def test_onb_1_a_key_that_is_already_found_is_not_asked_for(tmp_path: Path) -> None:
    term = fresh_setup(tmp_path, "")
    term.environ = {"OPENAI_API_KEY": KEY}
    assert term.run("setup") == 0
    assert term.keychain.items == {}


def test_onb_4_a_home_with_a_config_and_no_key_asks_only_for_the_key(tmp_path: Path) -> None:
    term = configured(tmp_path)
    term.environ = {}
    term.answers = ["y", KEY]
    assert term.run("setup") == 0
    assert term.answers == []
    assert KEY in term.keychain.items.values()


def test_onb_3_a_finished_home_asks_nothing_and_changes_nothing(tmp_path: Path) -> None:
    term = configured(tmp_path)
    before = (term.agentos / "config.toml").read_text()
    assert term.run("setup") == 0
    assert (term.agentos / "config.toml").read_text() == before
    assert term.keychain.items == {}


def test_onb_7_the_last_line_names_the_defaults_and_the_audit_log_has_one_run(
    tmp_path: Path,
) -> None:
    term = fresh_setup(tmp_path, *FRESH_ANSWERS)
    assert term.run("setup") == 0
    last = term.out[-1]
    for fact in ("openai:gpt-4.1-mini", "shell commands ask first", "agentos --help"):
        assert fact in last
    kinds = [kind for kind, _ in events(term)]
    assert kinds.count("wizard_started") == kinds.count("wizard_finished") == 1


def test_onb_1_doctor_never_reports_a_folder_problem_on_a_home_with_no_folders(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path, 'model = "openai:gpt-test"\n')
    assert term.run("doctor") == 0


def test_onb_8_a_sandbox_problem_is_a_report_line_not_a_question(tmp_path: Path) -> None:
    term = configured(tmp_path)
    term.runner = [sys.executable, FAKE_RUNNER, "check_bad"]
    assert term.run("setup") == 1
    assert "bwrap is missing" in term.printed

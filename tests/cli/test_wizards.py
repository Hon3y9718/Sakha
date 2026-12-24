"""Acceptance tests for running wizards and `agentos doctor` (docs/PLAN.md, WIZ 1 to 4, 16, 17)."""

import os
import stat
from pathlib import Path

from agentos.cli.commands import USAGE
from agentos.cli.home import DATABASE_NAME
from agentos.cli.wizards import registry, run_wizard_command
from agentos.core.secrets import Redactor
from agentos.core.wizard import Risk, Step, StepError, Wizard
from agentos.store.audit import SqliteAuditLog
from tests.support.keychain import FakeKeychain
from tests.support.terminal import KEY, Terminal, configured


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

"""Acceptance tests for the wizard engine (docs/PLAN.md, WIZ 1 to 4, 17)."""

from collections.abc import Collection
from dataclasses import dataclass, field, replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.audit import Outcome
from agentos.core.jsonvalue import JsonObject
from agentos.core.secrets import Redactor, Secret
from agentos.core.wizard import (
    Risk,
    Step,
    StepError,
    Wizard,
    WizardStatus,
    check_wizard,
    run_wizard,
)

SECRET = "sk-wizard-secret-0123456789"


class Screen:
    """Scripted answers to the yes or no questions; remembers everything said and asked."""

    def __init__(self, *answers: bool) -> None:
        self._answers = list(answers)
        self.said: list[str] = []
        self.asked: list[str] = []

    def say(self, text: str) -> None:
        self.said.append(text)

    def confirm(self, question: str) -> bool:
        self.asked.append(question)
        return self._answers.pop(0)

    @property
    def shown(self) -> str:
        return "\n".join([*self.said, *self.asked])


@dataclass
class Trail:
    events: list[tuple[str, Outcome, JsonObject]] = field(
        default_factory=lambda: list[tuple[str, Outcome, JsonObject]]()
    )

    def __call__(self, kind: str, outcome: Outcome, detail: JsonObject) -> None:
        self.events.append((kind, outcome, detail))

    def kinds(self) -> list[str]:
        return [kind for kind, _, _ in self.events]


class Machine:
    """A stand-in machine: each step is done once its `do` ran, unless that step is broken."""

    def __init__(self, count: int, *, done: Collection[int] = (), broken: Collection[int] = ()):
        self.done = set(done)
        self.broken = set(broken)
        self.calls: list[str] = []
        self.steps = tuple(self._step(i) for i in range(count))

    def _step(self, i: int, risk: Risk = Risk.SAFE) -> Step:
        def check() -> bool:
            self.calls.append(f"check{i}")
            return i in self.done

        def do() -> None:
            self.calls.append(f"do{i}")
            if i not in self.broken:
                self.done.add(i)

        def verify() -> bool:
            self.calls.append(f"verify{i}")
            return i in self.done

        return Step(f"s{i}", f"Step {i} does a thing.", f"fix {i}", check, do, verify, risk)

    def wizard(self) -> Wizard:
        return Wizard("test", "agentos test", self.steps)

    def did(self) -> list[str]:
        return [call for call in self.calls if call.startswith("do")]


def run(machine: Machine, screen: Screen | None = None, trail: Trail | None = None):
    return run_wizard(machine.wizard(), screen or Screen(), Redactor([]), trail or Trail())


# WIZ 1


def test_wiz_1_steps_run_in_order_and_a_done_step_is_skipped() -> None:
    machine = Machine(3, done={1})
    result = run(machine)
    assert result.status is WizardStatus.DONE
    assert machine.did() == ["do0", "do2"]
    assert machine.calls.index("do0") < machine.calls.index("do2")


def test_wiz_1_a_failed_verify_stops_with_the_fix_text() -> None:
    machine = Machine(3, broken={1})
    screen = Screen()
    result = run(machine, screen)
    assert result.status is WizardStatus.FAILED
    assert result.step == "s1"
    assert "fix 1" in screen.shown
    assert "do2" not in machine.calls


@given(
    count=st.integers(1, 6),
    done=st.sets(st.integers(0, 5)),
    broken=st.sets(st.integers(0, 5)),
)
def test_wiz_1_second_run_resumes_at_the_failed_step(
    count: int, done: set[int], broken: set[int]
) -> None:
    machine = Machine(count, done=done, broken=broken)
    first = run(machine)
    machine.calls.clear()
    second = run(machine)
    if first.status is WizardStatus.DONE:
        assert machine.did() == []  # running twice changes nothing
        assert second.status is WizardStatus.DONE
    else:
        assert second.step == first.step
        assert machine.did() == [f"do{second.step[1:]}"]  # type: ignore[index]


def test_wiz_1_a_step_that_raises_stops_the_wizard_with_the_fix() -> None:
    machine = Machine(2)
    step = machine.steps[0]

    def refuse() -> None:
        raise StepError("the folder is locked")

    machine.steps = (Step(step.name, step.explain, step.fix, step.check, refuse, step.verify),)
    screen = Screen()
    result = run(machine, screen)
    assert result.status is WizardStatus.FAILED
    assert "the folder is locked" in screen.shown
    assert "fix 0" in screen.shown


# WIZ 2


@pytest.mark.parametrize("risk", [r for r in Risk if r is not Risk.SAFE])
def test_wiz_2_a_risky_step_shows_the_exact_action_and_asks_first(risk: Risk) -> None:
    machine = Machine(1)
    machine.steps = (replace(machine.steps[0], risk=risk, action="RUN x y"),)
    screen = Screen(True)
    result = run(machine, screen)
    assert result.status is WizardStatus.DONE
    assert len(screen.asked) == 1
    assert "RUN x y" in screen.asked[0]
    assert machine.did() == ["do0"]


def test_wiz_2_a_refusal_stops_the_step_and_changes_nothing() -> None:
    machine = Machine(2)
    machine.steps = (
        replace(machine.steps[0], risk=Risk.SAVES_SECRET, action="save the key"),
        machine.steps[1],
    )
    result = run(machine, Screen(False))
    assert result.status is WizardStatus.DECLINED
    assert result.step == "s0"
    assert machine.did() == []
    assert machine.done == set()


def test_wiz_2_a_safe_step_asks_nothing() -> None:
    screen = Screen()
    run(Machine(2), screen)
    assert screen.asked == []


# WIZ 3


@given(done=st.sets(st.integers(0, 4)), count=st.integers(1, 5))
def test_wiz_3_check_changes_nothing_and_reports_each_step(done: set[int], count: int) -> None:
    machine = Machine(count, done=done)
    before = set(machine.done)
    report = check_wizard(machine.wizard())
    assert machine.done == before
    assert all(call.startswith("check") for call in machine.calls)
    needed = [i for i in range(count) if i not in done]
    assert [s.name for s in report.steps if not s.done] == [f"s{i}" for i in needed]
    assert report.ok is (not needed)
    for line, i in zip(report.lines(), range(count), strict=True):
        assert (f"fix {i}" in line) is (i in needed)
        assert line.startswith("done" if i in done else "needed")


def test_wiz_3_a_check_that_raises_counts_as_needed() -> None:
    def fails() -> bool:
        raise StepError("cannot look")

    step = Step("a", "Does a.", "fix a", fails, lambda: None, lambda: True)
    report = check_wizard(Wizard("w", "agentos w", (step,)))
    assert not report.ok


# WIZ 4


def test_wiz_4_a_secret_in_an_error_is_never_shown_or_recorded() -> None:
    def leak() -> None:
        raise StepError(f"keychain refused {SECRET}")

    step = Step("a", "Saves a.", "fix a", lambda: False, leak, lambda: True)
    screen, trail = Screen(), Trail()
    run_wizard(Wizard("w", "agentos w", (step,)), screen, Redactor([Secret(SECRET)]), trail)
    assert SECRET not in screen.shown
    assert SECRET not in repr(trail.events)
    assert "[REDACTED]" in screen.shown


@given(text=st.text(alphabet="abcdef0123456789", min_size=8, max_size=20))
def test_wiz_4_a_leaked_secret_is_hidden_wherever_it_is_put(text: str) -> None:
    secret = f"sk-{text}-0123456789"

    def leak() -> None:
        raise StepError(f"echo {secret} echo")

    step = Step(
        "a",
        f"Uses {secret}.",
        f"fix {secret}",
        lambda: False,
        leak,
        lambda: True,
        Risk.INSTALLS,
        f"install {secret}",
    )
    screen, trail = Screen(True), Trail()
    run_wizard(Wizard("w", "agentos w", (step,)), screen, Redactor([Secret(secret)]), trail)
    assert secret not in screen.shown
    assert secret not in repr(trail.events)


def test_wiz_4_control_characters_in_an_error_are_written_out() -> None:
    def fail() -> None:
        raise StepError("bad\x1b[31m red\u202e")

    step = Step("a", "Does a.", "fix a", lambda: False, fail, lambda: True)
    screen = Screen()
    run_wizard(Wizard("w", "agentos w", (step,)), screen, Redactor([]), Trail())
    assert "\x1b" not in screen.shown
    assert "\u202e" not in screen.shown


# WIZ 17


def test_wiz_17_a_run_and_each_step_are_recorded_with_their_results() -> None:
    trail = Trail()
    run(Machine(2, done={0}), trail=trail)
    assert trail.kinds() == [
        "wizard_started",
        "wizard_step_started",
        "wizard_step_finished",
        "wizard_finished",
    ]
    assert [outcome for _, outcome, _ in trail.events] == ["ok"] * 4
    assert trail.events[1][2]["step"] == "s1"


def test_wiz_17_a_failure_is_recorded_as_an_error() -> None:
    trail = Trail()
    run(Machine(2, broken={0}), trail=trail)
    assert [o for _, o, _ in trail.events][-2:] == ["error", "error"]


def test_wiz_17_a_refusal_is_recorded_as_denied() -> None:
    trail = Trail()
    machine = Machine(1)
    machine.steps = (replace(machine.steps[0], risk=Risk.INSTALLS, action="go"),)
    run(machine, Screen(False), trail)
    assert [o for _, o, _ in trail.events][-2:] == ["denied", "denied"]
    assert trail.events[-2][2]["step"] == "s0"


def test_wiz_17_each_record_says_which_wizard_step_risk_and_action() -> None:
    trail = Trail()
    machine = Machine(1)
    machine.steps = (replace(machine.steps[0], risk=Risk.NEW_HOST, action="contact a.example"),)
    run(machine, Screen(True), trail)
    step = {"wizard": "test", "step": "s0", "risk": "new_host", "action": "contact a.example"}
    assert [detail for _, _, detail in trail.events] == [
        {"wizard": "test"},
        step,
        step,
        {"wizard": "test"},
    ]


def test_wiz_17_a_failure_is_recorded_with_the_step_and_the_reason() -> None:
    trail = Trail()
    run(Machine(1, broken={0}), trail=trail)
    step_event, finish_event = trail.events[-2][2], trail.events[-1][2]
    assert step_event["step"] == finish_event["step"] == "s0"
    assert step_event["reason"] == finish_event["reason"]


def test_wiz_1_a_done_step_is_reported_as_done_and_a_refusal_says_nothing_changed() -> None:
    machine = Machine(2, done={0})
    machine.steps = (machine.steps[0], replace(machine.steps[1], risk=Risk.INSTALLS, action="go"))
    screen = Screen(False)
    run(machine, screen)
    assert "done: s0" in screen.said
    assert any("nothing was changed" in line for line in screen.said)

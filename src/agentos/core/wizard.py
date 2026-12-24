"""The wizard engine: steps run in order, risky ones ask first, nothing is saved between runs.

A step's check says whether it is already done, so running a wizard again skips what is done and
resumes at the first step that is not. Everything outside the engine (the screen, the audit log,
the actions themselves) is handed in, so the engine does no I/O.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto
from typing import Protocol

from agentos.core.audit import Outcome
from agentos.core.escape import escape_for_display
from agentos.core.jsonvalue import JsonObject
from agentos.core.secrets import Redactor


class StepError(Exception):
    """A step could not do what it set out to do. The message says why; it is shown and recorded."""


class Risk(Enum):
    """What a step does that the user must agree to. `SAFE` steps never ask."""

    SAFE = auto()
    SAVES_SECRET = auto()
    NEW_HOST = auto()
    INSTALLS = auto()
    SYSTEM_SETTINGS = auto()


@dataclass(frozen=True, slots=True)
class Step:
    """One thing a wizard does.

    `explain` says what it is and why; `fix` is what the user can do by hand (shown when the step
    is needed or fails); `do` makes the change, or raises `StepError` with the exact instruction
    when only the user can act; `action` is the exact action shown before a risky step asks.
    """

    name: str
    explain: str
    fix: str
    check: Callable[[], bool]
    do: Callable[[], None]
    verify: Callable[[], bool]
    risk: Risk = Risk.SAFE
    action: str = ""

    def __post_init__(self) -> None:
        if self.risk is not Risk.SAFE and not self.action:
            raise ValueError(f"step {self.name} is risky, so it must say what it will do")


@dataclass(frozen=True, slots=True)
class Wizard:
    """A named list of steps and the command that runs it (None when no command does yet)."""

    name: str
    command: str | None
    steps: tuple[Step, ...]


class Screen(Protocol):
    """Where a wizard talks to the user."""

    def say(self, text: str) -> None:
        """Shows a line."""
        ...

    def confirm(self, question: str) -> bool:
        """Asks a yes or no question; False when there is nobody to answer."""
        ...


type Recorder = Callable[[str, Outcome, JsonObject], None]


class WizardStatus(Enum):
    DONE = auto()
    FAILED = auto()
    DECLINED = auto()


@dataclass(frozen=True, slots=True)
class WizardResult:
    """How a run ended, and the step it stopped at (None when it finished)."""

    status: WizardStatus
    step: str | None = None


@dataclass(frozen=True, slots=True)
class StepReport:
    name: str
    done: bool
    fix: str


@dataclass(frozen=True, slots=True)
class CheckReport:
    """What `--check` found: each step done or needed."""

    steps: tuple[StepReport, ...]

    @property
    def ok(self) -> bool:
        return all(step.done for step in self.steps)

    def lines(self) -> list[str]:
        return [
            escape_for_display(
                f"done: {step.name}" if step.done else f"needed: {step.name} - {step.fix}"
            )
            for step in self.steps
        ]


def _is_done(step: Step) -> bool:
    try:
        return step.check()
    except StepError:
        return False


def check_wizard(wizard: Wizard) -> CheckReport:
    """Runs only the checks. Changes nothing."""
    return CheckReport(tuple(StepReport(s.name, _is_done(s), s.fix) for s in wizard.steps))


def run_wizard(
    wizard: Wizard, screen: Screen, redactor: Redactor, record: Recorder
) -> WizardResult:
    """Runs the steps that are not done, in order; stops at the first that is refused or fails.

    Everything shown or recorded has secrets removed, and text from outside is written out
    safely. A step that asks is never answered for the user.
    """

    def say(text: str) -> None:
        screen.say(redactor.redact(text))

    def safe(text: str) -> str:
        return escape_for_display(redactor.redact(text))

    def finish(
        step: Step | None, outcome: Outcome, status: WizardStatus, reason: str | None = None
    ) -> WizardResult:
        detail: JsonObject = {"wizard": wizard.name}
        if step is not None:
            detail["step"] = step.name
        if step is not None and reason is not None:
            detail["reason"] = reason
            say(f"{reason} To do it by hand: {step.fix}")
        record("wizard_finished", outcome, detail)
        return WizardResult(status, step.name if step else None)

    record("wizard_started", "ok", {"wizard": wizard.name})
    for step in wizard.steps:
        if _is_done(step):
            say(f"done: {step.name}")
            continue
        say(step.explain)
        detail: JsonObject = {"wizard": wizard.name, "step": step.name}
        detail["risk"] = step.risk.name.lower()
        detail["action"] = redactor.redact(step.action)
        record("wizard_step_started", "ok", detail)
        if step.risk is not Risk.SAFE and not screen.confirm(
            redactor.redact(f"{step.explain} This will: {step.action}. Go ahead?")
        ):
            record("wizard_step_finished", "denied", detail)
            return finish(step, "denied", WizardStatus.DECLINED, "Stopped; nothing was changed.")
        try:
            step.do()
            worked = step.verify()
        except StepError as error:
            reason = safe(str(error))
        else:
            if worked:
                record("wizard_step_finished", "ok", detail)
                say(f"done: {step.name}")
                continue
            reason = "That did not work."
        record("wizard_step_finished", "error", {**detail, "reason": reason})
        return finish(step, "error", WizardStatus.FAILED, reason)
    return finish(None, "ok", WizardStatus.DONE)

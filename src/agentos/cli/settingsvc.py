"""The one code path that reads, changes and audits settings and keys.

The CLI, the server API, the web and the chat tools all call this, each saying who is acting.
Plain settings change through here; keys are write-only and need a second confirmation step;
changes that widen what AgentOS may do are written only once the user has approved them.
"""

from __future__ import annotations

import os
import secrets as random_secrets
import uuid
from collections.abc import Callable, Collection
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from tomllib import TOMLDecodeError
from typing import cast

import tomlkit
from tomlkit.exceptions import TOMLKitError

from agentos.cli.home import (
    CONFIG_NAME,
    HomeError,
    add_allowed_domain,
    add_allowed_folder,
    add_trusted_command,
    read_config,
    write_config,
)
from agentos.cli.secrets import LayeredSecretStore
from agentos.core.approval import ApprovalAnswer, ApprovalDecision
from agentos.core.audit import Actor, AuditError, AuditEvent, AuditLog, Outcome
from agentos.core.config import (
    Config,
    ConfigError,
    default_secret_name,
    list_settings,
    parse_config,
)
from agentos.core.escape import escape_for_display
from agentos.core.grants import refusal
from agentos.core.ids import UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.models import ModelSpec, Provider
from agentos.core.secrets import Secret, SecretError, SecretNotFoundError
from agentos.core.settings import (
    REGISTRY,
    SettingError,
    Tier,
    default_config_text,
    default_model,
    differences,
    entry,
    parse_value,
    settable_names,
)
from agentos.core.time import Clock
from agentos.store.configfile import replace_config, with_value

KEY_CONFIRM_MILLIS = 5 * 60 * 1000
_NOT_SHOWN = "see the config file"
_BY_HAND = "change it by hand in the config file on the console"

# The widening settings that already have a writer, and the exact words of the change.
_WIDENING: dict[str, tuple[Callable[[Path, str], bool], str]] = {
    "files.allowed": (add_allowed_folder, "allow folder {} for reading and writing"),
    "shell.trusted": (add_trusted_command, "run shell commands matching {} without asking"),
    "shell.allowed_domains": (add_allowed_domain, "let shell commands reach the address {}"),
}
_HOW: dict[Tier, str] = {
    "secret": "keys are set in two steps and never shown",
    "widens": "it widens what AgentOS may do, so it is changed with an approval request",
    "plain": _BY_HAND,
}


def _real(path: str | Path) -> tuple[str, ...]:
    return tuple(part for part in os.path.realpath(path).split("/") if part)


class SettingsError(Exception):
    """A settings or key change that was refused or failed. Messages never contain a key."""


@dataclass(frozen=True, slots=True)
class SettingView:
    """One setting as shown to a reader."""

    name: str
    value: str
    default: str
    source: str  # "file" or "default"
    tier: Tier
    applies_now: bool
    description: str


@dataclass(frozen=True, slots=True)
class SettingsView:
    """Every setting the reader may see, and for each provider only whether a key is set."""

    settings: tuple[SettingView, ...]
    keys: dict[str, bool]


@dataclass(frozen=True, slots=True)
class PendingChange:
    """A widening change waiting for the user's approval; `text` is exactly what is asked."""

    actor: Actor
    name: str
    value: str
    text: str


@dataclass(frozen=True, slots=True)
class _PendingKey:
    actor: Actor
    provider: Provider
    secret: Secret
    expires: int


class SettingsService:
    """Reads and changes settings and keys for whoever is acting, and audits every change."""

    def __init__(
        self, home: Path, audit: AuditLog, store: LayeredSecretStore, clock: Clock
    ) -> None:
        self._home = home
        self._audit = audit
        self._store = store
        self._clock = clock
        self._pending: dict[str, _PendingKey] = {}  # in memory only, never written anywhere

    # Reading

    def read(self, actor: Actor) -> SettingsView:
        """Every setting with value, default, source, tier and when it applies."""
        text = self._text()
        config = self._parse(text)
        found = {s.name: s for s in list_settings(text)}
        defaults = {name: default for name, _, default in differences(config)}
        trusted = _is_trusted(actor)
        rows: list[SettingView] = []
        for e in REGISTRY:
            if not trusted and e.tier != "plain":
                continue
            own = found.get(e.name)
            value = own.value if own else _NOT_SHOWN
            source = own.source if own else _source_of_table(found, e.name)
            default = defaults.get(e.name, "" if e.read_only or own is None else value)
            rows.append(
                SettingView(e.name, value, default, source, e.tier, e.applies_now, e.description)
            )
        return SettingsView(tuple(rows), self._key_status(config) if trusted else {})

    def diff(self, actor: Actor) -> list[tuple[str, str, str]]:
        """The settings that are not at their default: name, value, default."""
        names = {e.name for e in REGISTRY if _is_trusted(actor) or e.tier == "plain"}
        return [row for row in differences(self._parse(self._text())) if row[0] in names]

    def _key_status(self, config: Config) -> dict[str, bool]:
        status: dict[str, bool] = {}
        for provider in Provider:
            if provider is Provider.OLLAMA:
                continue
            name = config.secrets.get(provider) or default_secret_name(provider)
            try:
                self._store.lookup(name)
            except SecretNotFoundError:
                status[provider.value] = False
            except SecretError:
                status[provider.value] = False  # a value that cannot be used is not a key
            else:
                status[provider.value] = True
        return status

    # Plain settings

    def set(self, actor: Actor, name: str, text: str) -> bool:
        """Changes one plain setting; True if it applies to the next task, False after a restart."""
        _require_writer(actor)
        applies_now = self._settable(actor, name)
        try:
            value = parse_value(name, text)
        except SettingError as error:
            raise SettingsError(str(error)) from None
        old = self._text()
        if old is None:
            raise SettingsError("there is no config file yet: add a key first (agentos setup)")
        new = self._edited(lambda: with_value(old, tuple(name.split(".")), _toml(value)))
        self._change(actor, name, old, new)
        return applies_now

    def reset(self, actor: Actor, name: str) -> bool:
        """Puts one plain setting back to its default; True if that applies to the next task."""
        _require_writer(actor)
        applies_now = self._settable(actor, name)
        old = self._text()
        if old is None:
            return applies_now
        path = tuple(name.split("."))
        if name == "model":
            default = str(default_model(self._parse(old).model.provider))
            new = self._edited(lambda: with_value(old, path, default))
        else:
            new = self._edited(lambda: _without(old, path))
        if _shown(old, name) != _shown(new, name):
            self._change(actor, name, old, new)
        return applies_now

    def _settable(self, actor: Actor, name: str) -> bool:
        try:
            found = entry(name)
        except SettingError as error:
            raise SettingsError(str(error)) from None
        if name not in settable_names():
            if not found.console_only or found.read_only:
                raise SettingsError(f"{name} cannot be changed here: {_HOW[found.tier]}")
            if actor.kind != "user":
                raise SettingsError(f"{name} can be changed only on the console")
        return found.applies_now

    def _edited(self, make: Callable[[], str]) -> str:
        """The new file text, checked as a whole before anything is written."""
        try:
            new = make()
        except TOMLDecodeError, TOMLKitError, AttributeError, TypeError:
            raise SettingsError(
                "the config file cannot be changed safely, so it was left"
            ) from None
        self._parse(new)
        return new

    def _change(self, actor: Actor, name: str, old: str, new: str) -> None:
        detail: JsonObject = {"setting": name, "from": _shown(old, name), "to": _shown(new, name)}
        path = self._home / CONFIG_NAME
        self._audited(
            actor,
            ("config_change_requested", "config_changed"),
            detail,
            lambda: replace_config(path, old, new, tuple(name.split("."))),
        )

    # Keys

    def begin_key(self, actor: Actor, provider: str, secret: str) -> str:
        """Takes a key and returns a one-time confirmation id; nothing is saved yet."""
        _require_writer(actor)
        try:
            chosen = Provider(provider)
        except ValueError:
            raise SettingsError("that is not a provider AgentOS knows") from None
        if chosen is Provider.OLLAMA:
            raise SettingsError("ollama needs no key")
        try:
            held = Secret(secret)
        except SecretError as error:
            raise SettingsError(f"that key cannot be used: {error}") from None
        now = self._clock.now().millis
        self._pending = {i: p for i, p in self._pending.items() if p.expires >= now}
        ident = random_secrets.token_urlsafe(24)
        self._pending[ident] = _PendingKey(actor, chosen, held, now + KEY_CONFIRM_MILLIS)
        return ident

    def confirm_key(self, actor: Actor, ident: str) -> str:
        """Saves the key begun with this id (once, by the same actor); returns the provider."""
        _require_writer(actor)
        pending = self._pending.get(ident)
        if pending is None or pending.actor != actor:
            raise SettingsError("that confirmation is not valid; send the key again")
        del self._pending[ident]
        if pending.expires < self._clock.now().millis:
            raise SettingsError("that confirmation expired; send the key again")
        text = self._text()
        names = self._parse(text).secrets if text is not None else {}
        name = names.get(pending.provider) or default_secret_name(pending.provider)

        def save() -> None:
            if not self._store.save(name, pending.secret):
                raise SecretError("this machine has nowhere to keep the key")

        detail: JsonObject = {"provider": pending.provider.value}
        self._audited(actor, ("key_change_requested", "key_changed"), detail, save)
        return pending.provider.value

    # Widening changes

    def request_widening(self, actor: Actor, name: str, change: str) -> PendingChange:
        """The exact change to put to the user for approval; nothing is written."""
        _require_writer(actor)
        if name not in _WIDENING:
            raise SettingsError(f"{escape_for_display(name)} cannot be requested here: {_BY_HAND}")
        if name == "files.allowed" and (why := self._never_granted(change)) is not None:
            raise SettingsError(f"{escape_for_display(change)} cannot be granted: {why}")
        words = _WIDENING[name][1].format(escape_for_display(change))
        return PendingChange(actor, name, change, words)

    def _never_granted(self, folder: str) -> str | None:
        """Why a folder may never be allowed (the same rules the file tools apply), or None."""
        return refusal(_real(folder), home=_real(Path.home()), agentos_home=_real(self._home))

    def record_request(self, change: PendingChange) -> None:
        """Audits that a widening request was raised and is waiting for the user."""
        detail: JsonObject = {"change": change.text, "status": "waiting for approval"}
        try:
            self._record(change.actor, "config_change_raised", "ok", detail)
        except AuditError:
            raise SettingsError("the request could not be recorded, so it was not made") from None

    def apply_widening(self, change: PendingChange, decision: ApprovalDecision) -> None:
        """Writes the change if, and only if, the user approved it."""
        if decision.answer is not ApprovalAnswer.APPROVED or decision.channel is None:
            self.refuse_widening(change, decision.answer.value)
            raise SettingsError("the change was not approved, so nothing was changed")
        writer = _WIDENING[change.name][0]
        approver = decision.device or decision.channel.value
        detail: JsonObject = {"change": change.text, "approved_by": approver}
        self._audited(
            change.actor,
            ("config_change_requested", "config_changed"),
            detail,
            lambda: writer(self._home, change.value),
        )

    def refuse_widening(self, change: PendingChange, reason: str) -> None:
        """Audits a widening request that ended without a change (denied, timed out, cancelled)."""
        detail: JsonObject = {"change": change.text, "reason": reason}
        with suppress(AuditError):  # nothing was changed, so a lost record changes nothing
            self._record(change.actor, "config_change_refused", "denied", detail)

    # First run

    def write_first_config(self, provider: Provider) -> None:
        """Writes the complete commented config for `provider`; never replaces a file."""
        self._home.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_config(self._home, default_config_text(provider))

    def ensure_first_config(self, provider: Provider) -> None:
        """Writes the first config file for `provider` if there is none yet."""
        if self._text() is None:
            self.write_first_config(provider)

    # Shared

    def _text(self) -> str | None:
        try:
            return read_config(self._home)
        except HomeError as error:
            raise SettingsError(str(error)) from None

    @staticmethod
    def _parse(text: str | None) -> Config:
        try:
            return parse_config(text if text is not None else 'model = "openai:gpt-4.1-mini"')
        except ConfigError as error:
            raise SettingsError(
                "the config file is not valid: " + "; ".join(str(error).splitlines())
            ) from None

    def _audited(
        self, actor: Actor, kinds: tuple[str, str], detail: JsonObject, action: Callable[[], object]
    ) -> None:
        """Records the request, does the action, records the result; no record, no action."""
        try:
            self._record(actor, kinds[0], "ok", detail)
        except AuditError:
            raise SettingsError("the change could not be recorded, so it was not made") from None
        try:
            action()
        except (OSError, SecretError, HomeError) as error:
            reason = escape_for_display(
                str(error) if not isinstance(error, OSError) else error.strerror or str(error)
            )
            with suppress(AuditError):
                self._record(actor, kinds[1], "error", {**detail, "reason": reason})
            raise SettingsError(f"the change was not made: {reason}") from None
        try:
            self._record(actor, kinds[1], "ok", detail)
        except AuditError:
            raise SettingsError("the change was made but could not be recorded") from None

    def _record(self, actor: Actor, kind: str, outcome: Outcome, detail: JsonObject) -> None:
        self._audit.append(
            AuditEvent(
                id=uuid.uuid7(),
                at=self._clock.now(),
                user=UserId.local(),
                task=None,
                actor=actor,
                kind=kind,
                outcome=outcome,
                detail=detail,
            )
        )


def _is_trusted(actor: Actor) -> bool:
    """The console and paired devices; clients (and anything else) only read plain settings."""
    return actor.kind in ("user", "device")


def _require_writer(actor: Actor) -> None:
    if not _is_trusted(actor):
        raise SettingsError(f"a {actor.kind} cannot change settings or keys (invariant 8)")


def _toml(value: object) -> object:
    """A parsed setting as something the file writer can write."""
    if isinstance(value, ModelSpec):
        return str(value)
    if isinstance(value, tuple):
        return [str(item) for item in cast("tuple[object, ...]", value)]
    if isinstance(value, bool | int | str):
        return value
    return float(str(value))  # a dollar amount


def _without(text: str, path: tuple[str, ...]) -> str:
    """The text with the key at `path` taken out, so the default applies again."""
    document = tomlkit.parse(text)
    table = cast("dict[str, object]", document)
    for part in path[:-1]:
        inner = table.get(part)
        if not isinstance(inner, dict):
            return text
        table = cast("dict[str, object]", inner)
    table.pop(path[-1], None)
    return tomlkit.dumps(document)


def _shown(text: str | None, name: str) -> str:
    """The value of a setting as `config show` prints it, for a file's text."""
    return next(s.value for s in list_settings(text) if s.name == name)


def _source_of_table(found: Collection[str], name: str) -> str:
    return "file" if any(other.startswith(name + ".") for other in found) else "default"

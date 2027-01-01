"""Acceptance tests for the shared settings and keys service (PLAN SET 9 to 13)."""

import logging
import stat
import tempfile
from pathlib import Path
from uuid import uuid4

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.cli.home import DATABASE_NAME, HomeError, read_config, write_config
from agentos.cli.secrets import KEY_FILE_NAME, LayeredSecretStore
from agentos.cli.settingsvc import SettingsError, SettingsService
from agentos.core.approval import ApprovalAnswer, ApprovalDecision, UserChannel
from agentos.core.audit import Actor, AuditEvent
from agentos.core.config import parse_config
from agentos.core.ids import UserId
from agentos.core.models import Provider
from agentos.core.secrets import Redactor, SecretNotFoundError
from agentos.core.settings import default_config_text, entry
from agentos.core.time import Timestamp
from agentos.store.audit import SqliteAuditLog
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock
from tests.support.keychain import FakeKeychain

CONSOLE = Actor("user", "console")
DEVICE = Actor("device", "phone")
OTHER_DEVICE = Actor("device", "laptop")
CLIENT = Actor("client", "claude-code")
KEY = "sk-live-0123456789abcdef"


class Setup:
    def __init__(self, home: Path, audit: ListAuditLog | SqliteAuditLog | None = None) -> None:
        self.home = home
        self.audit = audit or ListAuditLog()
        self.clock = FixedClock(Timestamp(1_000_000))
        self.warnings: list[str] = []
        self.store = LayeredSecretStore(
            environ={},
            dotenv=None,
            keychain=FakeKeychain(absent=True),
            warn=self.warnings.append,
            key_file=home / KEY_FILE_NAME,
        )
        self.service = SettingsService(home, self.audit, self.store, self.clock)

    def config(self) -> str:
        return (self.home / "config.toml").read_text()


@pytest.fixture
def s(tmp_path: Path) -> Setup:
    write_config(tmp_path, default_config_text(Provider.OPENAI))
    return Setup(tmp_path)


def events(setup: Setup) -> list[AuditEvent]:
    assert isinstance(setup.audit, ListAuditLog)
    return setup.audit.events


# SET 10: who may read and change plain settings


def test_set_10_read_lists_every_setting_with_value_default_source_and_when_it_applies(
    s: Setup,
) -> None:
    s.service.set(CONSOLE, "max_steps", "30")
    view = s.service.read(CONSOLE)
    by_name = {row.name: row for row in view.settings}
    row = by_name["max_steps"]
    assert (row.value, row.default, row.source, row.tier, row.applies_now) == (
        "30",
        "20",
        "file",
        "plain",
        True,
    )
    assert by_name["server.port"].source == "file"
    assert by_name["server.port"].applies_now is False
    assert by_name["shell.trusted"].tier == "widens"


def test_set_10_read_says_only_whether_a_key_is_set(s: Setup) -> None:
    s.service.confirm_key(DEVICE, s.service.begin_key(DEVICE, "openai", KEY))
    keys = s.service.read(DEVICE).keys
    assert keys["openai"] is True
    assert keys["gemini"] is False
    assert KEY not in repr(s.service.read(DEVICE))


def test_set_10_a_client_reads_plain_settings_and_no_key_status(s: Setup) -> None:
    view = s.service.read(CLIENT)
    assert view.keys == {}
    assert view.settings
    assert {row.tier for row in view.settings} == {"plain"}


@pytest.mark.parametrize("actor", [CONSOLE, DEVICE])
def test_set_10_the_console_and_devices_may_change_a_plain_setting(s: Setup, actor: Actor) -> None:
    assert s.service.set(actor, "max_steps", "30") is True
    assert parse_config(s.config()).max_steps == 30
    assert "# Most model turns one task may take" in s.config()  # the comments stay


def test_set_10_a_setting_that_needs_a_restart_says_so(s: Setup) -> None:
    assert s.service.set(DEVICE, "server.port", "9000") is False


def test_set_10_the_listen_address_is_console_only(s: Setup) -> None:
    before = s.config()
    with pytest.raises(SettingsError, match="console"):
        s.service.set(DEVICE, "server.listen", "0.0.0.0")
    assert s.config() == before
    assert s.service.set(CONSOLE, "server.listen", "127.0.0.1") is False


@pytest.mark.parametrize("name", ["shell.trusted", "files.allowed", "secrets", "shell.enabled"])
def test_set_10_widening_and_secret_settings_cannot_be_set_directly(s: Setup, name: str) -> None:
    before = s.config()
    with pytest.raises(SettingsError):
        s.service.set(CONSOLE, name, "x")
    assert s.config() == before


def test_set_10_an_unknown_setting_or_a_bad_value_changes_nothing(s: Setup) -> None:
    before = s.config()
    with pytest.raises(SettingsError):
        s.service.set(CONSOLE, "nonsense", "1")
    with pytest.raises(SettingsError):
        s.service.set(CONSOLE, "max_steps", "many")
    with pytest.raises(SettingsError):
        s.service.set(CONSOLE, "max_steps", "0")
    assert s.config() == before
    assert events(s) == []


def test_set_10_a_client_can_never_write_anything(s: Setup) -> None:
    before = s.config()
    calls = [
        lambda: s.service.set(CLIENT, "max_steps", "30"),
        lambda: s.service.reset(CLIENT, "max_steps"),
        lambda: s.service.begin_key(CLIENT, "openai", KEY),
        lambda: s.service.confirm_key(CLIENT, "anything"),
        lambda: s.service.request_widening(CLIENT, "files.allowed", "/tmp/x"),
    ]
    for call in calls:
        with pytest.raises(SettingsError, match="cannot change"):
            call()
    assert s.config() == before
    assert not (s.home / KEY_FILE_NAME).exists()


def test_set_10_a_client_that_was_given_a_confirmation_id_cannot_use_it(s: Setup) -> None:
    ident = s.service.begin_key(DEVICE, "openai", KEY)
    with pytest.raises(SettingsError):
        s.service.confirm_key(CLIENT, ident)
    with pytest.raises(SettingsError):
        s.service.confirm_key(OTHER_DEVICE, ident)
    assert not (s.home / KEY_FILE_NAME).exists()


# SET 9: reset and diff


def test_set_9_diff_lists_only_what_differs_and_reset_puts_a_setting_back(s: Setup) -> None:
    assert s.service.diff(CONSOLE) == []
    s.service.set(DEVICE, "max_steps", "30")
    s.service.set(DEVICE, "server.daily_spend_limit_usd", "2.5")
    assert s.service.diff(CONSOLE) == [
        ("max_steps", "30", "20"),
        ("server.daily_spend_limit_usd", "2.5", "not set"),
    ]
    assert s.service.reset(DEVICE, "max_steps") is True
    s.service.reset(DEVICE, "server.daily_spend_limit_usd")
    assert s.service.diff(CONSOLE) == []
    assert parse_config(s.config()).server.daily_spend_limit_usd is None


def test_set_9_reset_of_the_model_goes_to_the_default_of_its_provider(s: Setup) -> None:
    s.service.set(CONSOLE, "model", "openai:gpt-custom")
    assert [name for name, *_ in s.service.diff(CONSOLE)] == ["model"]
    s.service.reset(CONSOLE, "model")
    assert s.service.diff(CONSOLE) == []


def test_set_9_reset_refuses_settings_that_are_not_plain_and_changes_nothing_if_already_default(
    s: Setup,
) -> None:
    before = s.config()
    with pytest.raises(SettingsError):
        s.service.reset(CONSOLE, "shell.trusted")
    s.service.reset(CONSOLE, "max_steps")
    assert s.config() == before
    assert events(s) == []


# SET 13: audit


def test_set_13_a_change_is_audited_before_and_after_with_who_and_old_and_new_value(
    s: Setup,
) -> None:
    s.service.set(DEVICE, "max_steps", "30")
    first, second = events(s)
    assert (first.kind, second.kind) == ("config_change_requested", "config_changed")
    assert first.actor == second.actor == DEVICE
    assert second.outcome == "ok"
    assert second.detail["setting"] == "max_steps"
    assert second.detail["from"] == "20"
    assert second.detail["to"] == "30"


def test_set_13_a_reset_is_audited(s: Setup) -> None:
    s.service.set(CONSOLE, "max_steps", "30")
    s.service.reset(DEVICE, "max_steps")
    last = events(s)[-1]
    assert (last.kind, last.actor) == ("config_changed", DEVICE)
    assert (last.detail["from"], last.detail["to"]) == ("30", "20")


def test_set_13_a_change_that_cannot_be_audited_is_not_made(tmp_path: Path) -> None:
    write_config(tmp_path, default_config_text(Provider.OPENAI))
    broken = Setup(tmp_path, ListAuditLog(fail_on="config_change_requested"))
    before = broken.config()
    with pytest.raises(SettingsError, match="not made"):
        broken.service.set(CONSOLE, "max_steps", "30")
    assert broken.config() == before
    assert not list(tmp_path.glob(".config-*"))


def test_set_13_a_reset_that_cannot_be_audited_is_not_made(tmp_path: Path) -> None:
    write_config(tmp_path, default_config_text(Provider.OPENAI))
    good = Setup(tmp_path)
    good.service.set(CONSOLE, "max_steps", "30")
    broken = Setup(tmp_path, ListAuditLog(fail_on="config_change_requested"))
    with pytest.raises(SettingsError):
        broken.service.reset(CONSOLE, "max_steps")
    assert parse_config(broken.config()).max_steps == 30


def test_set_13_a_failed_write_is_audited_as_an_error(s: Setup) -> None:
    s.home.chmod(0o500)
    try:
        with pytest.raises(SettingsError):
            s.service.set(CONSOLE, "max_steps", "30")
    finally:
        s.home.chmod(0o700)
    assert [e.outcome for e in events(s)] == ["ok", "error"]
    assert parse_config(s.config()).max_steps == 20


# SET 10, 12, 13: keys


def test_set_10_beginning_a_key_saves_nothing_and_confirming_saves_it(s: Setup) -> None:
    ident = s.service.begin_key(DEVICE, "openai", KEY)
    assert not (s.home / KEY_FILE_NAME).exists()
    with pytest.raises(SecretNotFoundError):
        s.store.get("OPENAI_API_KEY")
    assert s.service.confirm_key(DEVICE, ident) == "openai"
    assert s.store.get("OPENAI_API_KEY").reveal() == KEY
    assert stat.S_IMODE((s.home / KEY_FILE_NAME).stat().st_mode) == 0o600


def test_set_10_a_confirmation_id_works_once(s: Setup) -> None:
    ident = s.service.begin_key(CONSOLE, "openai", KEY)
    s.service.confirm_key(CONSOLE, ident)
    with pytest.raises(SettingsError):
        s.service.confirm_key(CONSOLE, ident)
    with pytest.raises(SettingsError):
        s.service.confirm_key(CONSOLE, str(uuid4()))


def test_set_10_a_confirmation_id_expires_after_a_few_minutes(s: Setup) -> None:
    ident = s.service.begin_key(DEVICE, "openai", KEY)
    s.clock.advance(5 * 60 * 1000 + 1)
    with pytest.raises(SettingsError, match="expired"):
        s.service.confirm_key(DEVICE, ident)
    assert not (s.home / KEY_FILE_NAME).exists()
    ident = s.service.begin_key(DEVICE, "openai", KEY)
    s.clock.advance(60 * 1000)
    s.service.confirm_key(DEVICE, ident)


def test_set_10_a_key_for_an_unknown_provider_or_one_that_needs_none_or_too_short_is_refused(
    s: Setup,
) -> None:
    for provider, key in (("nobody", KEY), ("ollama", KEY), ("openai", "short")):
        with pytest.raises(SettingsError):
            s.service.begin_key(DEVICE, provider, key)


def test_set_10_the_key_is_saved_under_the_name_the_config_gives_it(s: Setup) -> None:
    (s.home / "config.toml").write_text(
        (s.home / "config.toml")
        .read_text()
        .replace("[secrets]\n", '[secrets]\nopenai = "MY_OPENAI_KEY"\n')
    )
    s.service.confirm_key(DEVICE, s.service.begin_key(DEVICE, "openai", KEY))
    assert s.store.get("MY_OPENAI_KEY").reveal() == KEY


def test_set_13_a_key_change_is_audited_with_only_the_provider(s: Setup) -> None:
    s.service.confirm_key(DEVICE, s.service.begin_key(DEVICE, "openai", KEY))
    first, second = events(s)
    assert (first.kind, second.kind) == ("key_change_requested", "key_changed")
    assert first.actor == second.actor == DEVICE
    assert first.detail == second.detail == {"provider": "openai"}


def test_set_13_a_key_that_cannot_be_audited_is_not_saved(tmp_path: Path) -> None:
    write_config(tmp_path, default_config_text(Provider.OPENAI))
    broken = Setup(tmp_path, ListAuditLog(fail_on="key_change_requested"))
    ident = broken.service.begin_key(DEVICE, "openai", KEY)
    with pytest.raises(SettingsError, match="not made"):
        broken.service.confirm_key(DEVICE, ident)
    assert not (tmp_path / KEY_FILE_NAME).exists()


def test_set_10_with_nowhere_to_keep_a_key_it_is_refused_and_nothing_is_recorded_as_set(
    tmp_path: Path,
) -> None:
    write_config(tmp_path, default_config_text(Provider.OPENAI))
    audit = ListAuditLog()
    bare = LayeredSecretStore(
        environ={}, dotenv=None, keychain=FakeKeychain(absent=True), warn=print
    )
    service = SettingsService(tmp_path, audit, bare, FixedClock(Timestamp(0)))
    ident = service.begin_key(DEVICE, "openai", KEY)
    with pytest.raises(SettingsError):
        service.confirm_key(DEVICE, ident)
    assert [e.outcome for e in audit.events] == ["ok", "error"]


KEY_VALUES = st.text(
    alphabet=st.characters(codec="utf-8", exclude_categories=["C", "Z"]), min_size=12, max_size=50
).map(lambda text: "sk-" + text.strip())


@settings(max_examples=40, deadline=None)
@given(value=KEY_VALUES, bad_value=st.text(max_size=20))
def test_set_12_a_key_value_appears_in_no_result_audit_row_log_or_error(
    value: str, bad_value: str
) -> None:
    logged: list[str] = []

    class Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            logged.append(record.getMessage())

    handler = Collect()
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.DEBUG)
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        write_config(home, default_config_text(Provider.OPENAI))
        audit = SqliteAuditLog(home / DATABASE_NAME, Redactor([]))
        setup = Setup(home, audit)
        shown: list[str] = []
        ident = setup.service.begin_key(DEVICE, "openai", value)
        shown.append(ident)
        shown.append(setup.service.confirm_key(DEVICE, ident))
        shown.append(repr(setup.service.read(DEVICE)))
        shown.append(repr(setup.service.read(CLIENT)))
        for call in (
            lambda: setup.service.confirm_key(DEVICE, ident),
            lambda: setup.service.confirm_key(CLIENT, ident),
            lambda: setup.service.begin_key(CLIENT, "openai", value),
            lambda: setup.service.begin_key(DEVICE, "nobody", value),
            lambda: setup.service.set(DEVICE, "max_steps", bad_value),
        ):
            try:
                call()
            except SettingsError as error:
                shown.append(str(error))
        rows = str(audit.without_task())
        audit.close()
        stored = setup.store.get("OPENAI_API_KEY").reveal()
    assert stored == value
    logging.getLogger().removeHandler(handler)
    assert value not in "\n".join([*shown, rows, *logged, *setup.warnings])


# SET 10: widening changes


def decision(answer: ApprovalAnswer) -> ApprovalDecision:
    return ApprovalDecision(answer, UserId.local(), UserChannel.CLI)


def test_set_10_a_widening_request_shows_the_exact_change_and_writes_nothing(s: Setup) -> None:
    before = s.config()
    pending = s.service.request_widening(DEVICE, "files.allowed", "/work/project")
    assert "/work/project" in pending.text
    assert "folder" in pending.text
    assert s.config() == before
    assert events(s) == []


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("files.allowed", "/work/project"),
        ("shell.trusted", "ls"),
        ("shell.allowed_domains", "example.com"),
    ],
)
def test_set_10_a_widening_change_is_written_only_after_it_is_approved(
    s: Setup, name: str, value: str
) -> None:
    def shown() -> str:
        return next(r.value for r in s.service.read(CONSOLE).settings if r.name == name)

    pending = s.service.request_widening(DEVICE, name, value)
    for answer in (ApprovalAnswer.DENIED, ApprovalAnswer.NO_APPROVER, ApprovalAnswer.CANCELLED):
        with pytest.raises(SettingsError, match="not approved"):
            s.service.apply_widening(pending, decision(answer))
    assert value not in shown()
    s.service.apply_widening(pending, decision(ApprovalAnswer.APPROVED))
    assert value in shown()
    last = events(s)[-1]
    assert (last.kind, last.actor, last.outcome) == ("config_changed", DEVICE, "ok")
    assert value in str(last.detail["change"])


def test_set_13_a_widening_change_that_cannot_be_audited_is_not_made(tmp_path: Path) -> None:
    write_config(tmp_path, default_config_text(Provider.OPENAI))
    broken = Setup(tmp_path, ListAuditLog(fail_on="config_change_requested"))
    pending = broken.service.request_widening(DEVICE, "shell.trusted", "ls")
    with pytest.raises(SettingsError, match="not made"):
        broken.service.apply_widening(pending, decision(ApprovalAnswer.APPROVED))
    assert parse_config(broken.config()).shell.trusted == ()


def test_set_10_widening_settings_without_a_writer_are_refused_with_how_to_change_them(
    s: Setup,
) -> None:
    for name in ("shell.enabled", "model", "nonsense"):
        with pytest.raises(SettingsError, match=r"config file|console|no setting"):
            s.service.request_widening(DEVICE, name, "x")


# SET 1, 2: the first-run file


def test_set_2_the_first_config_is_written_private_and_never_replaces_a_file(
    tmp_path: Path,
) -> None:
    fresh = Setup(tmp_path / "new-home")
    fresh.service.write_first_config(Provider.GEMINI)
    path = fresh.home / "config.toml"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert fresh.config() == default_config_text(Provider.GEMINI)
    path.write_text("# mine\n" + default_config_text(Provider.GEMINI))
    with pytest.raises(HomeError):
        fresh.service.write_first_config(Provider.OPENAI)
    assert read_config(fresh.home) == "# mine\n" + default_config_text(Provider.GEMINI)


# More checks on what read and diff show, and on how changes fail


def test_set_10_read_shows_the_default_of_each_setting_and_a_client_sees_every_plain_one(
    s: Setup,
) -> None:
    rows = {r.name: r for r in s.service.read(DEVICE).settings}
    assert (rows["max_output_tokens"].value, rows["max_output_tokens"].default) == ("4096",) * 2
    assert rows["max_output_tokens"].description == entry("max_output_tokens").description
    assert (rows["connectors"].value, rows["connectors"].default) == ("see the config file", "")
    assert rows["connectors"].source == "default"
    assert (rows["config_version"].value, rows["config_version"].default) == ("1", "")
    assert {"server.port", "max_steps"} <= {r.name for r in s.service.read(CLIENT).settings}


def test_set_10_a_table_in_the_file_shows_as_coming_from_the_file(s: Setup) -> None:
    (s.home / "config.toml").write_text(
        s.config() + '\n[prices."openai:gpt-x"]\ninput = 1.0\noutput = 2.0\n'
    )
    rows = {r.name: r for r in s.service.read(DEVICE).settings}
    assert rows["prices"].source == "file"


def test_set_10_key_status_covers_every_provider_that_needs_a_key_and_follows_the_config_name(
    s: Setup,
) -> None:
    (s.home / "config.toml").write_text(
        s.config().replace("[secrets]\n", '[secrets]\nopenai = "MY_OPENAI_KEY"\n')
    )
    s.service.confirm_key(DEVICE, s.service.begin_key(DEVICE, "openai", KEY))
    keys = s.service.read(DEVICE).keys
    assert keys == {p.value: p is Provider.OPENAI for p in Provider if p is not Provider.OLLAMA}


def test_set_10_a_key_that_cannot_be_used_does_not_count_as_set(tmp_path: Path) -> None:
    write_config(tmp_path, default_config_text(Provider.OPENAI))
    bad = Setup(tmp_path)
    bad.store = LayeredSecretStore(
        environ={"OPENAI_API_KEY": "x"}, dotenv=None, keychain=FakeKeychain(), warn=print
    )
    service = SettingsService(tmp_path, bad.audit, bad.store, bad.clock)
    assert service.read(DEVICE).keys["openai"] is False


def test_set_9_diff_for_a_client_leaves_out_what_widens(s: Setup) -> None:
    (s.home / "config.toml").write_text(
        s.config().replace("[shell]\n", "[shell]\nenabled = false\n")
    )
    s.service.set(CONSOLE, "max_steps", "30")

    def names(actor: Actor) -> list[str]:
        return [name for name, *_ in s.service.diff(actor)]

    assert "max_steps" in names(CLIENT)
    assert "shell.enabled" in names(CONSOLE)
    assert "shell.enabled" not in names(CLIENT)


def test_set_9_reset_of_a_setting_that_is_not_in_the_file_changes_nothing(s: Setup) -> None:
    assert s.service.reset(DEVICE, "server.daily_spend_limit_usd") is True
    assert events(s) == []


def test_set_9_reset_of_the_model_follows_the_provider_in_the_file(tmp_path: Path) -> None:
    write_config(tmp_path, default_config_text(Provider.GEMINI))
    g = Setup(tmp_path)
    g.service.reset(CONSOLE, "model")
    assert events(g) == []  # already the default of its provider
    g.service.set(CONSOLE, "model", "gemini:custom")
    g.service.reset(CONSOLE, "model")
    assert g.service.diff(CONSOLE) == []


def test_set_9_reset_of_a_console_only_setting_is_for_the_console(s: Setup) -> None:
    with pytest.raises(SettingsError, match="console"):
        s.service.reset(DEVICE, "server.listen")


def test_set_10_a_list_setting_is_written_as_a_list(s: Setup) -> None:
    s.service.set(DEVICE, "skills.only", "notes, mail")
    assert parse_config(s.config()).skills.only == ("notes", "mail")


def test_set_10_nothing_is_changed_when_the_file_as_a_whole_would_not_be_valid(s: Setup) -> None:
    broken = s.config().replace("max_read_bytes = ", "max_read_bytes = -")
    (s.home / "config.toml").write_text(broken)
    before = s.config()
    with pytest.raises(SettingsError, match="not valid"):
        s.service.set(CONSOLE, "max_steps", "30")
    assert s.config() == before
    assert events(s) == []


def test_set_10_without_a_config_file_a_setting_cannot_be_set(tmp_path: Path) -> None:
    with pytest.raises(SettingsError, match="no config file"):
        Setup(tmp_path).service.set(CONSOLE, "max_steps", "30")


def test_set_10_a_confirmation_id_is_good_until_exactly_five_minutes_have_passed(
    s: Setup,
) -> None:
    ident = s.service.begin_key(DEVICE, "openai", KEY)
    s.clock.advance(5 * 60 * 1000)
    assert s.service.confirm_key(DEVICE, ident) == "openai"


def test_set_13_the_audit_says_who_approved_a_widening_change(s: Setup) -> None:
    pending = s.service.request_widening(DEVICE, "shell.trusted", "ls")
    s.service.apply_widening(pending, decision(ApprovalAnswer.APPROVED))
    assert events(s)[-1].detail["approved_by"] == "cli"
    named = ApprovalDecision(
        ApprovalAnswer.APPROVED, UserId.local(), UserChannel.PHONE, device="p1"
    )
    s.service.apply_widening(s.service.request_widening(DEVICE, "shell.trusted", "pwd"), named)
    assert events(s)[-1].detail["approved_by"] == "p1"


def test_set_13_a_failed_write_is_audited_with_its_reason(s: Setup) -> None:
    s.home.chmod(0o500)
    try:
        with pytest.raises(SettingsError, match="not made"):
            s.service.set(CONSOLE, "max_steps", "30")
    finally:
        s.home.chmod(0o700)
    assert events(s)[-1].actor == CONSOLE
    reason = events(s)[-1].detail["reason"]
    assert isinstance(reason, str)
    assert "ermission" in reason


def test_set_13_a_change_that_was_made_but_not_recorded_says_so(tmp_path: Path) -> None:
    write_config(tmp_path, default_config_text(Provider.OPENAI))
    odd = Setup(tmp_path, ListAuditLog(fail_on="config_changed"))
    with pytest.raises(SettingsError, match="was made"):
        odd.service.set(CONSOLE, "max_steps", "30")
    assert parse_config(odd.config()).max_steps == 30


def test_set_13_a_failed_write_whose_error_cannot_be_recorded_still_reports_the_failure(
    tmp_path: Path,
) -> None:
    write_config(tmp_path, default_config_text(Provider.OPENAI))
    odd = Setup(tmp_path, ListAuditLog(fail_on="config_changed"))
    tmp_path.chmod(0o500)
    try:
        with pytest.raises(SettingsError, match="not made"):
            odd.service.set(CONSOLE, "max_steps", "30")
    finally:
        tmp_path.chmod(0o700)


def test_set_2_the_first_config_makes_a_private_home_folder(tmp_path: Path) -> None:
    fresh = Setup(tmp_path / "a" / "b")
    fresh.service.write_first_config(Provider.OPENAI)
    assert stat.S_IMODE(fresh.home.stat().st_mode) == 0o700


def test_prx_4_the_public_address_is_console_only(s: Setup) -> None:
    before = s.config()
    with pytest.raises(SettingsError, match="console"):
        s.service.set(DEVICE, "server.public_url", "https://access.sakha.dev")
    assert s.config() == before
    assert s.service.set(CONSOLE, "server.public_url", "https://access.sakha.dev") is False
    assert "https://access.sakha.dev" in s.config()


def test_set_13_an_answer_that_is_not_an_approval_is_audited_with_its_reason_and_writes_nothing(
    s: Setup,
) -> None:
    before = s.config()
    pending = s.service.request_widening(DEVICE, "shell.trusted", "make")
    for answer in (ApprovalAnswer.DENIED, ApprovalAnswer.NO_APPROVER, ApprovalAnswer.CANCELLED):
        with pytest.raises(SettingsError):
            s.service.apply_widening(pending, decision(answer))
    assert s.config() == before
    rows = events(s)
    assert [r.kind for r in rows] == ["config_change_refused"] * 3
    assert [r.detail["reason"] for r in rows] == ["denied", "no_approver", "cancelled"]
    assert all(r.actor == DEVICE and r.outcome == "denied" for r in rows)
    assert all(r.detail["change"] == pending.text for r in rows)


def test_set_10_an_approval_with_no_answering_channel_writes_nothing(s: Setup) -> None:
    before = s.config()
    pending = s.service.request_widening(DEVICE, "shell.trusted", "make")
    nobody = ApprovalDecision(ApprovalAnswer.APPROVED, UserId.local(), None)
    with pytest.raises(SettingsError, match="not approved"):
        s.service.apply_widening(pending, nobody)
    assert s.config() == before
    assert [r.kind for r in events(s)] == ["config_change_refused"]


def test_set_13_a_refused_request_is_audited_with_who_what_and_why_and_never_a_key(
    s: Setup,
) -> None:
    pending = s.service.request_widening(DEVICE, "files.allowed", "/work/project")
    s.service.refuse_widening(pending, "timed_out")
    [row] = events(s)
    assert (row.kind, row.actor, row.outcome) == ("config_change_refused", DEVICE, "denied")
    assert row.detail == {"change": pending.text, "reason": "timed_out"}
    assert row.task is None


def test_set_13_a_refusal_that_cannot_be_recorded_is_not_an_error(tmp_path: Path) -> None:
    write_config(tmp_path, default_config_text(Provider.OPENAI))
    broken = Setup(tmp_path, ListAuditLog(fail_on="config_change_refused"))
    pending = broken.service.request_widening(DEVICE, "shell.trusted", "ls")
    broken.service.refuse_widening(pending, "timed_out")
    assert parse_config(broken.config()).shell.trusted == ()


def test_set_13_an_approved_change_records_who_approved_it(s: Setup) -> None:
    pending = s.service.request_widening(DEVICE, "shell.trusted", "make")
    s.service.apply_widening(pending, decision(ApprovalAnswer.APPROVED))
    s.service.apply_widening(
        s.service.request_widening(DEVICE, "shell.trusted", "ls"),
        ApprovalDecision(
            ApprovalAnswer.APPROVED, UserId.local(), UserChannel.PHONE, None, "tablet"
        ),
    )
    done = [r for r in events(s) if r.kind == "config_changed"]
    assert [r.detail["approved_by"] for r in done] == ["cli", "tablet"]
    assert [r.kind for r in events(s)] == [
        "config_change_requested",
        "config_changed",
        "config_change_requested",
        "config_changed",
    ]


@pytest.mark.parametrize("folder", ["/", str(Path.home()), "/etc", "{agentos}", "{agentos}/sub"])
def test_set_10_a_folder_that_may_never_be_granted_is_refused_before_it_is_asked(
    s: Setup, folder: str
) -> None:
    with pytest.raises(SettingsError, match="cannot be granted"):
        s.service.request_widening(DEVICE, "files.allowed", folder.format(agentos=s.home))
    assert not [e for e in events(s) if e.kind == "config_change_raised"]

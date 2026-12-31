"""Acceptance tests for `agentos connectors` (docs/PLAN.md, CONN 1, 3, 4, 5, 21 and ELI 1)."""

import json
import stat
import sys
import tomllib
from pathlib import Path

import pytest

from agentos.core.audit import AuditEvent
from agentos.core.ids import UserId
from agentos.core.models import Provider
from agentos.core.secrets import Redactor
from agentos.core.settings import default_config_text
from agentos.core.time import SystemClock
from agentos.store.audit import SqliteAuditLog
from agentos.store.connectors import SqliteConnectorStore
from tests.support.keychain import FakeKeychain
from tests.support.terminal import Terminal, configured

VALUE = "tok-0123456789abcdef"
RUNNER = """\
import json, os, subprocess, sys
RECORD, CODE = sys.argv[1], int(sys.argv[2])
def send(**m):
    sys.stdout.write(json.dumps({"v": 1, **m}) + "\\n"); sys.stdout.flush()
send(type="ready", srt_version="0.0.84", platform="darwin", ok=True, errors=[], warnings=[])
if "--check" in sys.argv:
    sys.exit(0)
request = json.loads(sys.stdin.readline())
with open(RECORD, "a") as stream:
    stream.write(json.dumps(request) + "\\n")
child = subprocess.Popen(["sleep", "300"], start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
send(type="started", pid=child.pid)
send(type="exit", code=CODE, signal=None)
"""


def term_in(tmp_path: Path, *answers: str, interactive: bool = True) -> Terminal:
    term = configured(tmp_path)
    term.keychain = FakeKeychain()
    term.answers = list(answers)
    term.interactive = interactive
    return term


def connectors(term: Terminal, *words: str) -> int:
    return term.run("connectors", *words)


def config_of(term: Terminal) -> dict[str, object]:
    return tomllib.loads((term.agentos / "config.toml").read_text())


def servers(term: Terminal) -> dict[str, dict[str, object]]:
    found = config_of(term).get("connectors", {})
    assert isinstance(found, dict)
    return found.get("mcp", {})  # type: ignore[no-any-return]


def audited(term: Terminal) -> list[AuditEvent]:
    log = SqliteAuditLog(term.agentos / "agentos.db", Redactor([]))
    try:
        return [e for e in log.without_task() if e.kind.startswith("connector_")]
    finally:
        log.close()


def fake_runner(tmp_path: Path, term: Terminal, code: int = 0) -> Path:
    script = tmp_path / "recording_runner.py"
    script.write_text(RUNNER)
    record = tmp_path / "requests.jsonl"
    term.runner = [sys.executable, str(script), str(record), str(code)]
    return record


def add_one(term: Terminal, name: str = "notes", *extra: str) -> None:
    term.answers[:0] = ["y", "n"]
    assert connectors(term, "add", name, *extra, "--", "server", "--flag") == 0
    term.out.clear()
    term.err.clear()


# CONN 1, 5: nothing until added; list reads the config only


def test_conn_1_with_none_added_list_says_connectors_none(tmp_path: Path) -> None:
    term = term_in(tmp_path)
    assert connectors(term, "list") == 0
    assert term.out == ["connectors: none"]


def test_conn_5_list_shows_name_kind_state_hosts_trusted_tools_and_questions(
    tmp_path: Path,
) -> None:
    term = term_in(tmp_path)
    (term.agentos / "config.toml").write_text(
        (term.agentos / "config.toml").read_text()
        + '[connectors.mcp.docs]\nurl = "https://mcp.example.com/x"\nenabled = true\n'
        + 'hosts = ["cdn.example.com"]\ntrusted_tools = ["search"]\nelicitation = "allow"\n'
        + '[connectors.mcp.notes]\ncommand = ["server"]\n'
    )
    assert connectors(term, "list") == 0
    docs, notes = term.out
    for part in ("docs", "url", "on", "mcp.example.com", "cdn.example.com", "search", "allowed"):
        assert part in docs
    for part in ("notes", "command", "off", "refused"):
        assert part in notes


# CONN 3, ELI 1: add


def test_conn_3_add_shows_what_it_means_then_adds_it_switched_off_on_yes(tmp_path: Path) -> None:
    term = term_in(tmp_path, "y", "n", VALUE)
    code = connectors(
        term,
        "add",
        "notes",
        "--host",
        "api.example.com",
        "--read",
        "~/work",
        "--secret",
        "NOTES_TOKEN=NOTES_API_TOKEN",
        "--",
        "server",
        "--flag",
    )
    assert code == 0
    shown = "\n".join(term.out)
    for part in (
        "server --flag",
        "sandbox",
        str(term.agentos.parent / ".agentos-connectors" / "notes"),
        "~/work",
        "api.example.com",
        "NOTES_TOKEN",
        "model provider",
    ):
        assert part in shown
    assert VALUE not in term.printed
    block = servers(term)["notes"]
    assert block["command"] == ["server", "--flag"]
    assert block["enabled"] is False
    assert block["secrets"] == {"NOTES_TOKEN": "NOTES_API_TOKEN"}
    assert term.keychain.items[("agentos", "NOTES_TOKEN")] == VALUE
    state = term.agentos.parent / ".agentos-connectors" / "notes"
    assert stat.S_IMODE(state.stat().st_mode) == 0o700
    assert stat.S_IMODE((term.agentos / "config.toml").stat().st_mode) == 0o600


def test_conn_3_add_keeps_the_rest_of_the_config_file_as_it_was(tmp_path: Path) -> None:
    term = term_in(tmp_path)
    path = term.agentos / "config.toml"
    before = "# my notes\n" + path.read_text()
    path.write_text(before)
    add_one(term)
    assert path.read_text().startswith(before)


def test_conn_3_add_for_a_url_server_says_the_models_arguments_go_to_that_host(
    tmp_path: Path,
) -> None:
    term = term_in(tmp_path, "y", "n")
    assert connectors(term, "add", "docs", "--url", "https://mcp.example.com/x") == 0
    shown = "\n".join(term.out)
    assert "arguments the model chooses" in shown
    assert "mcp.example.com" in shown
    assert servers(term)["docs"]["url"] == "https://mcp.example.com/x"


@pytest.mark.parametrize("answer", ["", "n", "no", "anything"])
def test_conn_3_anything_but_yes_adds_nothing(tmp_path: Path, answer: str) -> None:
    term = term_in(tmp_path, answer)
    before = (term.agentos / "config.toml").read_text()
    assert connectors(term, "add", "notes", "--", "server") == 1
    assert (term.agentos / "config.toml").read_text() == before
    assert not (term.agentos / "connectors").exists()
    assert audited(term) == []
    assert term.keychain.items == {}


def test_conn_3_with_no_terminal_it_refuses_and_adds_nothing(tmp_path: Path) -> None:
    term = term_in(tmp_path, interactive=False)
    before = (term.agentos / "config.toml").read_text()
    assert connectors(term, "add", "notes", "--", "server") == 1
    assert "terminal" in "\n".join(term.err)
    assert (term.agentos / "config.toml").read_text() == before


@pytest.mark.parametrize(
    "words",
    [
        ("add", "Notes", "--", "server"),
        ("add", "google", "--", "server"),
        ("add", "notes", "--url", "http://mcp.example.com"),
        ("add", "notes", "--", "npx", "-y", "pkg@latest"),
        ("add", "notes", "--read", "/not/allowed", "--", "server"),
        ("add", "notes", "--secret", "OPENAI_API_KEY=KEY", "--", "server"),
        ("add", "notes", "--timeout", "99999", "--", "server"),
        ("add", "notes", "--", "docker", "run", "img@sha256:" + "a" * 64),
    ],
)
def test_conn_3_a_server_the_config_would_refuse_is_named_and_adds_nothing(
    tmp_path: Path, words: tuple[str, ...]
) -> None:
    term = term_in(tmp_path, "y", "n", VALUE)
    before = (term.agentos / "config.toml").read_text()
    assert connectors(term, *words) != 0
    assert term.err
    assert (term.agentos / "config.toml").read_text() == before
    assert audited(term) == []
    assert term.keychain.items == {}


def test_conn_3_a_name_already_in_use_is_refused(tmp_path: Path) -> None:
    term = term_in(tmp_path)
    add_one(term)
    term.answers[:0] = ["y", "n"]
    assert connectors(term, "add", "notes", "--", "other") == 1
    assert servers(term)["notes"]["command"] == ["server", "--flag"]


def test_eli_1_yes_to_questions_is_written_and_the_default_is_no(tmp_path: Path) -> None:
    term = term_in(tmp_path, "y", "y")
    assert connectors(term, "add", "asks", "--", "server") == 0
    assert servers(term)["asks"]["elicitation"] == "allow"
    term.answers[:0] = ["y", ""]
    assert connectors(term, "add", "quiet", "--", "server") == 0
    assert servers(term)["quiet"].get("elicitation", "refuse") == "refuse"


def test_conn_3_a_secret_that_cannot_be_kept_adds_nothing(tmp_path: Path) -> None:
    term = term_in(tmp_path, "y", "n", VALUE)
    term.keychain = FakeKeychain(absent=True)
    before = (term.agentos / "config.toml").read_text()
    assert connectors(term, "add", "notes", "--secret", "NOTES_TOKEN=T", "--", "server") != 0
    assert (term.agentos / "config.toml").read_text() == before


# CONN 4: a launcher is fetched once, inside the sandbox, with only its registry host


def test_conn_4_a_python_launcher_is_fetched_once_with_only_pypi_hosts_allowed(
    tmp_path: Path,
) -> None:
    term = term_in(tmp_path, "y", "n")
    record = fake_runner(tmp_path, term)
    assert connectors(term, "add", "notes", "--", "uvx", "notes-mcp==1.2.3") == 0
    (request,) = [json.loads(line) for line in record.read_text().splitlines()]
    assert "notes-mcp==1.2.3" in request["command"]
    assert request["config"]["network"]["allowedDomains"] == ["pypi.org", "files.pythonhosted.org"]
    assert "pypi.org" in "\n".join(term.out)
    assert "notes" in servers(term)


def test_conn_4_an_npm_launcher_is_fetched_with_only_the_npm_registry_allowed(
    tmp_path: Path,
) -> None:
    term = term_in(tmp_path, "y", "n")
    record = fake_runner(tmp_path, term)
    assert (
        connectors(term, "add", "notes", "--host", "x.example.com", "--", "npx", "-y", "p@1.0.0")
        == 0
    )
    (request,) = [json.loads(line) for line in record.read_text().splitlines()]
    assert "p@1.0.0" in request["command"]
    assert request["config"]["network"]["allowedDomains"] == ["registry.npmjs.org"]


def test_conn_4b_an_npm_launcher_fetches_its_whole_tree_with_scripts_off(
    tmp_path: Path,
) -> None:
    term = term_in(tmp_path, "y", "n")
    record = fake_runner(tmp_path, term)
    assert connectors(term, "add", "notes", "--", "npx", "-y", "p@1.0.0") == 0
    (request,) = [json.loads(line) for line in record.read_text().splitlines()]
    assert "npm exec" in request["command"]
    assert "--package=p@1.0.0" in request["command"]
    assert "npm cache add" not in request["command"]
    assert request["env"]["npm_config_ignore_scripts"] == "true"
    assert request["env"]["npm_config_cache"] == f"{request['cwd']}/cache"


def test_conn_4_the_fetch_can_write_only_the_connectors_own_folder(tmp_path: Path) -> None:
    term = term_in(tmp_path, "y", "n")
    record = fake_runner(tmp_path, term)
    assert connectors(term, "add", "notes", "--", "npx", "p@1.0.0") == 0
    request = json.loads(record.read_text().splitlines()[0])
    state = str(term.agentos.parent / ".agentos-connectors" / "notes")
    scratch = request["env"]["HOME"].rsplit("/", 1)[0]
    assert request["config"]["filesystem"]["allowWrite"] == [state, scratch]


def test_conn_4_a_failed_fetch_adds_nothing(tmp_path: Path) -> None:
    term = term_in(tmp_path, "y", "n", VALUE)
    fake_runner(tmp_path, term, code=1)
    before = (term.agentos / "config.toml").read_text()
    code = connectors(term, "add", "notes", "--secret", "NOTES_TOKEN=T", "--", "npx", "p@1.0.0")
    assert code != 0
    assert (term.agentos / "config.toml").read_text() == before
    assert term.keychain.items == {}


def test_conn_4_a_command_that_is_not_a_launcher_is_never_fetched(tmp_path: Path) -> None:
    term = term_in(tmp_path)
    record = fake_runner(tmp_path, term)
    add_one(term)
    assert not record.exists()


# enable, disable (CONN 5) and the audit (CONN 21)


def test_conn_5_enable_and_disable_switch_one_connector_and_each_is_audited(
    tmp_path: Path,
) -> None:
    term = term_in(tmp_path)
    add_one(term, "notes")
    add_one(term, "other")
    assert connectors(term, "enable", "notes") == 0
    assert servers(term)["notes"]["enabled"] is True
    assert servers(term)["other"]["enabled"] is False
    assert connectors(term, "disable", "notes") == 0
    assert servers(term)["notes"]["enabled"] is False
    kinds = [e.kind for e in audited(term)]
    assert kinds == [
        "connector_added",
        "connector_added",
        "connector_enabled",
        "connector_disabled",
    ]


def test_conn_11_off_all_turns_every_connector_off_and_audits_it_as_the_user(
    tmp_path: Path,
) -> None:
    term = term_in(tmp_path)
    for name in ("notes", "other", "idle"):
        add_one(term, name)
    assert connectors(term, "enable", "notes") == 0
    assert connectors(term, "enable", "other") == 0
    assert connectors(term, "off", "--all") == 0
    assert {name: block["enabled"] for name, block in servers(term).items()} == {
        "notes": False,
        "other": False,
        "idle": False,
    }
    last = audited(term)[-1]
    assert last.kind == "connector_all_off"
    assert last.actor.kind == "user"
    assert last.outcome == "ok"
    assert last.detail["connectors"] == ["notes", "other"]


def test_conn_11_off_all_with_nothing_on_says_so_and_changes_nothing(tmp_path: Path) -> None:
    term = term_in(tmp_path)
    add_one(term)
    before = (term.agentos / "config.toml").read_text()
    assert connectors(term, "off", "--all") == 0
    assert (term.agentos / "config.toml").read_text() == before
    assert "no connector is on" in "\n".join(term.out)
    assert "connector_all_off" not in [e.kind for e in audited(term)]


def test_conn_5_a_name_that_is_not_there_is_refused(tmp_path: Path) -> None:
    term = term_in(tmp_path)
    assert connectors(term, "enable", "nope") == 1
    assert "nope" in "\n".join(term.err)


def test_conn_21_every_change_is_an_action_of_the_user_and_never_holds_a_secret(
    tmp_path: Path,
) -> None:
    term = term_in(tmp_path, "y", "n", VALUE, VALUE + "2")
    assert connectors(term, "add", "notes", "--secret", "NOTES_TOKEN=T", "--", "server") == 0
    assert connectors(term, "secret", "notes") == 0
    events = audited(term)
    assert [e.kind for e in events] == ["connector_added", "connector_secret_set"]
    assert all(e.actor.kind == "user" and e.outcome == "ok" for e in events)
    assert events[1].detail["secrets"] == ["NOTES_TOKEN"]
    assert VALUE not in repr(events)


def test_conn_21_if_the_audit_cannot_be_written_nothing_changes(tmp_path: Path) -> None:
    term = term_in(tmp_path)
    add_one(term)
    (term.agentos / "agentos.db").chmod(0o400)
    before = (term.agentos / "config.toml").read_text()
    assert connectors(term, "enable", "notes") != 0
    term.answers[:0] = ["y", "n", VALUE]
    assert connectors(term, "add", "more", "--secret", "A_TOKEN=T", "--", "server") != 0
    assert (term.agentos / "config.toml").read_text() == before
    assert term.keychain.items == {}
    assert not (term.agentos.parent / ".agentos-connectors" / "more").exists()


# remove and secret


def test_conn_5_remove_defaults_to_no(tmp_path: Path) -> None:
    term = term_in(tmp_path)
    add_one(term)
    term.answers[:0] = [""]
    assert connectors(term, "remove", "notes") == 1
    assert "notes" in servers(term)


def test_conn_5_remove_deletes_its_secrets_and_fingerprints_but_keeps_audit_and_folder(
    tmp_path: Path,
) -> None:
    term = term_in(tmp_path, "y", "n", VALUE)
    term.keychain.items[("agentos", "KEEP_ME")] = "other-value-123"
    assert connectors(term, "add", "notes", "--secret", "NOTES_TOKEN=T", "--", "server") == 0
    add_one(term, "other")
    audit = SqliteAuditLog(term.agentos / "agentos.db", Redactor([]))
    store = SqliteConnectorStore(term.agentos / "agentos.db", SystemClock(), UserId.local(), audit)
    store.confirm("notes", "search", "f" * 64)
    store.confirm("other", "search", "e" * 64)
    term.answers[:0] = ["y"]
    assert connectors(term, "remove", "notes") == 0
    assert "notes" not in servers(term)
    assert "other" in servers(term)
    assert ("agentos", "NOTES_TOKEN") not in term.keychain.items
    assert ("agentos", "KEEP_ME") in term.keychain.items
    assert store.confirmed("notes") == {}
    assert store.confirmed("other") == {"search": "e" * 64}
    store.close()
    audit.close()
    assert "connector_added" in [e.kind for e in audited(term)]
    assert "connector_removed" in [e.kind for e in audited(term)]
    assert (term.agentos.parent / ".agentos-connectors" / "notes").is_dir()
    assert "left" in "\n".join(term.out)


def test_conn_5_remove_leaves_a_secret_another_connector_still_uses(tmp_path: Path) -> None:
    term = term_in(tmp_path, "y", "n", VALUE, "y", "n", VALUE)
    assert connectors(term, "add", "a", "--secret", "SHARED_TOKEN=T", "--", "server") == 0
    assert connectors(term, "add", "b", "--secret", "SHARED_TOKEN=T", "--", "server") == 0
    term.answers[:0] = ["y"]
    assert connectors(term, "remove", "a") == 0
    assert ("agentos", "SHARED_TOKEN") in term.keychain.items


def test_conn_3_remove_and_secret_with_no_terminal_change_nothing(tmp_path: Path) -> None:
    term = term_in(tmp_path)
    term.answers.append(VALUE)
    add_one(term, "notes", "--secret", "NOTES_TOKEN=T")
    term.keychain.items.clear()
    term.interactive = False
    assert connectors(term, "remove", "notes") == 1
    assert connectors(term, "secret", "notes") == 1
    assert "notes" in servers(term)
    assert term.keychain.items == {}


def test_conn_3_secret_saves_a_new_value_with_hidden_input(tmp_path: Path) -> None:
    term = term_in(tmp_path, "y", "n", VALUE)
    assert connectors(term, "add", "notes", "--secret", "NOTES_TOKEN=T", "--", "server") == 0
    term.answers[:0] = ["new-value-98765"]
    assert connectors(term, "secret", "notes") == 0
    assert term.keychain.items[("agentos", "NOTES_TOKEN")] == "new-value-98765"
    assert "new-value-98765" not in term.printed


def test_conn_3_secret_for_a_connector_with_no_such_secret_is_refused(tmp_path: Path) -> None:
    term = term_in(tmp_path)
    add_one(term)
    assert connectors(term, "secret", "notes", "NOPE_TOKEN") == 1


@pytest.mark.parametrize(
    "words",
    [("add",), ("add", "x"), ("enable",), ("remove",), ("bogus",), ("add", "x", "--bad", "1")],
)
def test_conn_5_a_bad_command_line_prints_the_usage_and_exits_2(
    tmp_path: Path, words: tuple[str, ...]
) -> None:
    term = term_in(tmp_path)
    assert connectors(term, *words) == 2
    assert "usage" in "\n".join(term.err)


def test_set_2_connectors_are_added_switched_and_removed_on_the_default_file(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path, default_config_text(Provider.OPENAI))
    term.keychain = FakeKeychain()
    term.interactive = True
    add_one(term)
    assert servers(term)["notes"]["enabled"] is False
    assert connectors(term, "enable", "notes") == 0
    assert servers(term)["notes"]["enabled"] is True
    term.answers = ["y"]
    assert connectors(term, "remove", "notes") == 0
    assert servers(term) == {}

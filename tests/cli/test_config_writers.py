"""Property tests: every writer of config.toml changes only its own part (PLAN CFGX 5 and 6)."""

import tempfile
from collections.abc import Callable
from difflib import SequenceMatcher
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.cli.home import (
    add_allowed_domain,
    add_allowed_folder,
    add_trusted_command,
    set_default_model,
)
from agentos.core.config import parse_config
from agentos.core.ids import UserId
from agentos.core.models import ModelSpec, Provider
from agentos.core.settings import default_config_text, differences
from agentos.core.time import Timestamp
from agentos.store.grants import GrantStore
from tests.support.audit import ListAuditLog
from tests.support.clock import FixedClock
from tests.support.terminal import Terminal

WORDS = st.text(alphabet="abcdefghij klmnop", min_size=0, max_size=12)
COMMENTS = st.lists(WORDS.map("# {}".format), max_size=3)
BLANKS = st.lists(st.just(""), max_size=2)
TRAILING = st.one_of(st.just(""), WORDS.map("  # {}".format))

SECTIONS: dict[str, list[tuple[str, str]]] = {
    "files": [("allowed", '["/data", "/work"]'), ("max_read_bytes", "5000")],
    "shell": [
        ("trusted", '["ls", "git status"]'),
        ("allowed_domains", '["example.com"]'),
        ("timeout_secs", "30"),
    ],
    "server": [("port", "9000")],
    "orders": [("max_parallel", "3")],
    "skills": [("warn_above", "12")],
}


@st.composite
def config_files(draw: st.DrawFn) -> str:
    lines = [*draw(COMMENTS), *draw(BLANKS)]
    lines.append(f'model = "openai:gpt-test"{draw(TRAILING)}')
    if draw(st.booleans()):
        lines.append(f"max_output_tokens = 2000{draw(TRAILING)}")
    lines.extend(draw(BLANKS))
    for name in draw(st.permutations(sorted(SECTIONS))):
        if not draw(st.booleans()):
            continue
        lines += [*draw(COMMENTS), *draw(BLANKS), f"[{name}]{draw(TRAILING)}"]
        for key, value in SECTIONS[name]:
            if draw(st.booleans()):
                lines += [*draw(COMMENTS), f"{key} = {value}{draw(TRAILING)}"]
        lines.extend(draw(BLANKS))
    return "\n".join(lines) + "\n"


def assert_only_changed(old: str, new: str, key: str) -> None:
    """Every old line is still there, in order, except the line of `key` that was rewritten."""
    before, after = old.splitlines(), new.splitlines()
    matcher = SequenceMatcher(None, before, after, autojunk=False)
    for tag, i1, i2, _j1, _j2 in matcher.get_opcodes():
        if tag in ("delete", "replace"):
            assert all(line.lstrip().startswith(key) for line in before[i1:i2]), (old, new)
    for index, line in enumerate(before):  # a table keeps the comments just above it
        above = before[index - 1] if index else "x"
        if line.startswith("[") and (not above.strip() or above.startswith("#")):
            assert after[after.index(line) - 1] == before[index - 1], (old, new)


def write_trusted(home: Path, _user: Path) -> None:
    add_trusted_command(home, "zzcmd now")


def write_domain(home: Path, _user: Path) -> None:
    add_allowed_domain(home, "zz.example.org")


def write_folder(home: Path, _user: Path) -> None:
    add_allowed_folder(home, "/zzfolder")


def write_model(home: Path, _user: Path) -> None:
    set_default_model(home, ModelSpec(Provider.OPENAI, "zz-model"))


def write_grant(home: Path, user: Path) -> None:
    folder = user / "Desktop"
    folder.mkdir(exist_ok=True)
    store = GrantStore(
        home,
        user_home=user,
        user=UserId.local(),
        clock=FixedClock(Timestamp(1_766_000_000_000)),
        audit=ListAuditLog(),
    )
    store.add(folder, "read", "cli")
    store.add(folder, "write", "cli")  # a second write replaces the block it made


def setter(name: str, value: str) -> Callable[[Path, Path], None]:
    def write(home: Path, user: Path) -> None:
        term = Terminal(user)
        term.environ = {"AGENTOS_HOME": str(home)}
        assert term.run("config", "set", name, value) == 0

    return write


def check(writer: Callable[[Path, Path], None], key: str, text: str) -> None:
    with tempfile.TemporaryDirectory() as folder:
        user = Path(folder).resolve()
        home = user / ".agentos"
        home.mkdir(mode=0o700)
        (home / "config.toml").write_text(text)
        writer(home, user)
        new = (home / "config.toml").read_text()
        parse_config(new)
        assert_only_changed(text, new, key)
        assert new != text


@given(text=config_files())
@settings(max_examples=60, deadline=None)
def test_cfgx_6_a_grant_changes_only_the_grants_block(text: str) -> None:
    check(write_grant, "zzz-no-key", text)


@given(text=config_files())
@settings(max_examples=60, deadline=None)
def test_cfgx_6_a_trusted_command_changes_only_the_trusted_list(text: str) -> None:
    check(write_trusted, "trusted", text)


@given(text=config_files())
@settings(max_examples=60, deadline=None)
def test_cfgx_6_an_allowed_domain_changes_only_the_domain_list(text: str) -> None:
    check(write_domain, "allowed_domains", text)


@given(text=config_files())
@settings(max_examples=60, deadline=None)
def test_cfgx_6_an_allowed_folder_changes_only_the_folder_list(text: str) -> None:
    check(write_folder, "allowed", text)


@given(text=config_files())
@settings(max_examples=60, deadline=None)
def test_cfgx_6_the_default_model_changes_only_the_model_line(text: str) -> None:
    check(write_model, "model", text)


@given(text=config_files())
@settings(max_examples=30, deadline=None)
def test_cfgx_6_config_set_changes_only_its_own_line(text: str) -> None:
    check(setter("max_steps", "7"), "max_steps", text)
    check(setter("shell.timeout_secs", "90"), "timeout_secs", text)
    check(setter("server.port", "9100"), "port", text)


# Every writer works on the complete file AgentOS writes at first use (SET 2)


def on_default_file(writer: Callable[[Path, Path], None]) -> str:
    with tempfile.TemporaryDirectory() as folder:
        user = Path(folder).resolve()
        home = user / ".agentos"
        home.mkdir(mode=0o700)
        (home / "config.toml").write_text(default_config_text(Provider.OPENAI))
        writer(home, user)
        new = (home / "config.toml").read_text()
        return new


def test_set_2_a_trusted_command_is_added_to_the_default_file() -> None:
    assert parse_config(on_default_file(write_trusted)).shell.trusted == ("zzcmd now",)


def test_set_2_an_allowed_domain_is_added_to_the_default_file() -> None:
    config = parse_config(on_default_file(write_domain))
    assert config.shell.allowed_domains == ("zz.example.org",)


def test_set_2_an_allowed_folder_is_added_to_the_default_file() -> None:
    assert parse_config(on_default_file(write_folder)).files.allowed == ("/zzfolder",)


def test_set_2_the_default_model_is_changed_in_the_default_file() -> None:
    assert parse_config(on_default_file(write_model)).model == ModelSpec(
        Provider.OPENAI, "zz-model"
    )


def test_set_2_a_grant_is_saved_in_and_removed_from_the_default_file() -> None:
    text = on_default_file(write_grant)
    assert text.count("[[grants.folder]]") == 1
    assert "[grants]\n" not in text.replace("[grants]\n[[", "")
    assert parse_config(text).grants.folder


def test_set_2_config_set_changes_the_default_file_and_reset_puts_it_back() -> None:
    text = on_default_file(setter("server.port", "9100"))
    assert parse_config(text).server.port == 9100
    assert text.count("[server]") == 1

    def reset(home: Path, user: Path) -> None:
        term = Terminal(user)
        term.environ = {"AGENTOS_HOME": str(home)}
        term.interactive = True
        term.answers = ["y"]
        assert term.run("config", "set", "server.port", "9100") == 0
        assert term.run("config", "reset", "server.port") == 0

    assert differences(parse_config(on_default_file(reset))) == []

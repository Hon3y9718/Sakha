"""Acceptance tests for the one writer of config.toml (PLAN CFGX 5 and 6)."""

import os
import stat
from pathlib import Path

import pytest

from agentos.store.configfile import ConfigFileError, replace_config, with_item, with_value

OLD = '# mine\nmodel = "a:b"  # keep\n\n[shell]\ntrusted = ["ls"]  # also\n'
NEW = OLD.replace('["ls"]', '["ls", "git status"]')


def boom(*_args: object, **_kwargs: object) -> None:
    raise OSError(28, "No space left on device")


def leftovers(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


@pytest.fixture
def file(tmp_path: Path) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(OLD)
    path.chmod(0o644)
    return path


def test_cfgx_5_the_new_file_replaces_the_old_and_is_private_to_the_user(file: Path) -> None:
    replace_config(file, OLD, NEW, ("shell", "trusted"))
    assert file.read_text() == NEW
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    assert leftovers(file.parent) == ["config.toml"]


def test_cfgx_5_a_missing_file_and_folder_are_created_private(tmp_path: Path) -> None:
    path = tmp_path / "new" / "home" / "config.toml"
    replace_config(path, "", 'model = "a:b"\n', ("model",))
    assert path.read_text() == 'model = "a:b"\n'
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_cfgx_5_a_failed_write_leaves_the_old_file_and_no_temporary_file(file: Path) -> None:
    with pytest.raises(UnicodeEncodeError):
        replace_config(file, OLD, NEW + "# \ud800\n", ("shell", "trusted"))
    assert file.read_text() == OLD
    assert leftovers(file.parent) == ["config.toml"]


@pytest.mark.parametrize("step", ["fsync", "replace"])
def test_cfgx_5_a_crash_at_the_sync_or_the_replace_leaves_the_old_file_and_no_temporary_file(
    file: Path, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    monkeypatch.setattr(os, step, boom)
    with pytest.raises(OSError, match="No space"):
        replace_config(file, OLD, NEW, ("shell", "trusted"))
    assert file.read_text() == OLD
    assert leftovers(file.parent) == ["config.toml"]


def test_cfgx_5_the_new_text_is_synced_to_disk_before_it_replaces_the_file(
    file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[str] = []
    real_fsync, real_replace = os.fsync, os.replace

    def fsync(fd: int) -> None:
        order.append("fsync")
        real_fsync(fd)

    def replace(source: str, target: str) -> None:
        order.append("replace")
        real_replace(source, target)

    monkeypatch.setattr(os, "fsync", fsync)
    monkeypatch.setattr(os, "replace", replace)
    replace_config(file, OLD, NEW, ("shell", "trusted"))
    assert order == ["fsync", "replace"]


@pytest.mark.parametrize(
    ("changed", "new"),
    [
        (("shell", "trusted"), OLD.replace('model = "a:b"', 'model = "c:d"')),  # another key moved
        (("shell", "trusted"), OLD.replace("[shell]", "[shell]\ntimeout_secs = 5")),
        (("model",), NEW),  # the intended key is not the one that moved
        (("shell", "trusted"), OLD + "[server]\nport = 2000\n"),
        (("shell", "trusted"), "model = [broken"),  # the new text is not valid TOML
    ],
)
def test_cfgx_6_a_change_anywhere_but_the_intended_key_is_refused_and_nothing_is_written(
    file: Path, changed: tuple[str, ...], new: str
) -> None:
    with pytest.raises(ConfigFileError):
        replace_config(file, OLD, new, changed)
    assert file.read_text() == OLD
    assert leftovers(file.parent) == ["config.toml"]


def test_cfgx_6_an_old_text_that_is_not_valid_is_refused_and_left_as_it_was(file: Path) -> None:
    file.write_text("model = [broken")
    with pytest.raises(ConfigFileError):
        replace_config(file, "model = [broken", "model = [broken\n", ("model",))
    assert file.read_text() == "model = [broken"


def test_cfgx_6_a_new_table_may_appear_only_around_the_intended_key(file: Path) -> None:
    new = OLD + '\n[files]\nallowed = ["/a"]\n'
    replace_config(file, OLD, new, ("files", "allowed"))
    assert file.read_text() == new
    with pytest.raises(ConfigFileError):
        replace_config(file, new, new + "[server]\nport = 2000\n", ("files", "allowed"))


TEXT = """# mine
model = "a:b"  # keep

# the shell
[shell]
trusted = ["ls"]  # also

# the server
[server]
port = 9000
"""


def test_cfgx_6_a_missing_key_goes_at_the_end_of_its_table_above_the_next_ones_comments() -> None:
    assert with_value(TEXT, ("shell", "timeout_secs"), 9) == TEXT.replace(
        "# also\n", "# also\ntimeout_secs = 9\n"
    )


def test_cfgx_6_a_missing_top_level_key_goes_above_the_first_table_and_its_comments() -> None:
    assert with_value(TEXT, ("max_steps",), 7) == TEXT.replace(
        "# keep\n", "# keep\nmax_steps = 7\n"
    )


def test_cfgx_6_a_missing_table_is_added_at_the_end_after_one_blank_line() -> None:
    assert (
        with_value(TEXT, ("files", "max_read_bytes"), 5) == TEXT + "\n[files]\nmax_read_bytes = 5\n"
    )
    assert with_value("", ("files", "max_read_bytes"), 5) == "[files]\nmax_read_bytes = 5\n"
    assert with_value("model = 1", ("max_steps",), 7) == "model = 1\nmax_steps = 7\n"
    assert with_value("[a]\nx = 1\n\n", ("files", "y"), 5) == "[a]\nx = 1\n\n[files]\ny = 5\n"


def test_cfgx_6_a_key_that_is_there_changes_in_place_with_its_comment() -> None:
    assert with_value(TEXT, ("model",), "c:d") == TEXT.replace('"a:b"', '"c:d"')
    assert with_value(TEXT, ("server", "port"), 1) == TEXT.replace("9000", "1")


def test_cfgx_6_an_item_is_added_to_the_end_of_its_list_or_found_already_there() -> None:
    assert with_item(TEXT, ("shell", "trusted"), "git") == TEXT.replace('["ls"]', '["ls", "git"]')
    assert with_item(TEXT, ("shell", "trusted"), "ls") is None
    assert with_item(TEXT, ("shell", "allowed_domains"), "a.org") == TEXT.replace(
        "# also\n", '# also\nallowed_domains = ["a.org"]\n'
    )


def test_cfgx_6_a_setting_that_is_not_a_list_cannot_take_an_item() -> None:
    with pytest.raises(TypeError):
        with_item('[shell]\ntrusted = "ls"\n', ("shell", "trusted"), "ls")


def test_cfgx_6_a_top_level_key_goes_above_the_comments_of_the_first_table() -> None:
    text = "# about the shell\n[shell]\ntrusted = []\n"
    assert with_value(text, ("max_steps",), 7) == "max_steps = 7\n" + text


def test_cfgx_6_an_item_can_be_added_to_a_list_outside_any_table() -> None:
    assert with_item('names = ["x"]\n', ("names",), "y") == 'names = ["x", "y"]\n'


def test_cfgx_6_a_top_level_key_goes_above_the_first_table_when_the_file_ends_in_a_comment() -> (
    None
):
    text = "# about the shell\n[shell]\n# last words\n"
    assert with_value(text, ("max_steps",), 7) == "max_steps = 7\n" + text


def test_cfgx_6_a_missing_nested_table_is_added_with_its_dotted_name() -> None:
    assert (
        with_value("model = 1\n", ("connectors", "mcp", "x"), 5)
        == "model = 1\n\n[connectors.mcp]\nx = 5\n"
    )

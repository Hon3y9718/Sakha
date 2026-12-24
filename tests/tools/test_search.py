"""Acceptance tests for glob and search (docs/PLAN.md, CODE 4-6)."""

import asyncio
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from agentos.core.jsonvalue import JsonObject
from agentos.core.tools import Safe, ToolError, ToolOutput, ToolRegistry
from agentos.tools.folders import AllowedFolders
from agentos.tools.search import GlobTool, SearchTool
from tests.support.schema import argument_types

READ_LIMIT = 1000


@dataclass(frozen=True)
class World:
    base: Path
    work: Path
    outside: Path


@pytest.fixture
def world(tmp_path: Path) -> World:
    base = tmp_path.resolve()
    w = World(base, base / "work", base / "outside")
    for folder in ("src/pkg", "tests", "docs", ".ssh", ".agentos-quarantine/old", ".git", "dir.py"):
        (w.work / folder).mkdir(parents=True)
    w.outside.mkdir()
    (w.outside / "secret.py").write_text("NEEDLE outside")
    files = {
        "main.py": "import os\nprint('NEEDLE one')\n",
        "src/pkg/mod.py": "def f():\n    return 'needle two'\n",
        "src/pkg/data.txt": "a.c abc (paren)\n",
        "tests/test_mod.py": "NEEDLE in a test\n",
        "docs/readme.md": "no match here\n",
        ".gitignore": "NEEDLE\n",
        ".git/HEAD": "ref: NEEDLE\n",
        ".git/config": "NEEDLE config\n",
        ".env": "NEEDLE=1\n",
        ".ssh/id_rsa": "NEEDLE key\n",
        ".agentos-quarantine/old/x.py": "NEEDLE quarantined\n",
    }
    for name, text in files.items():
        (w.work / name).write_text(text)
    (w.work / "out_dir_link").symlink_to(w.outside)
    (w.work / "out_file_link.py").symlink_to(w.outside / "secret.py")
    return w


@pytest.fixture
def folders(world: World) -> Iterator[AllowedFolders]:
    allowed = AllowedFolders([world.work], home=world.base, agentos_home=world.work / ".agentos")
    yield allowed
    allowed.close()


def run(tool: GlobTool | SearchTool, args: JsonObject) -> ToolOutput:
    return asyncio.run(tool.run(args))


def listed(output: ToolOutput) -> list[str]:
    return output.for_model.split("\n")


# CODE 4: glob


def test_code_4_a_pattern_lists_the_files_below_the_folder_sorted_and_relative(
    folders: AllowedFolders,
) -> None:
    out = run(GlobTool(folders), {"pattern": "**/*.py"})
    assert listed(out) == ["main.py", "src/pkg/mod.py", "tests/test_mod.py"]


def test_code_4_a_star_does_not_cross_folders_and_folders_are_not_listed(
    folders: AllowedFolders,
) -> None:
    assert listed(run(GlobTool(folders), {"pattern": "*.py"})) == ["main.py"]
    assert listed(run(GlobTool(folders), {"pattern": "src/*"})) == ["(no matches)"]
    assert listed(run(GlobTool(folders), {"pattern": "src/**"})) == [
        "src/pkg/data.txt",
        "src/pkg/mod.py",
    ]


def test_code_4_a_folder_argument_makes_the_names_relative_to_it(
    folders: AllowedFolders,
) -> None:
    out = run(GlobTool(folders), {"pattern": "*.py", "path": "src/pkg"})
    assert listed(out) == ["mod.py"]


def test_code_4_hidden_files_are_found_but_protected_names_never(folders: AllowedFolders) -> None:
    out = run(GlobTool(folders), {"pattern": "**/*"})
    names = listed(out)
    assert ".gitignore" in names
    assert ".git/HEAD" in names
    for hidden in (".env", ".git/config", ".ssh/id_rsa", ".agentos-quarantine/old/x.py"):
        assert hidden not in names


def test_code_4_more_than_200_results_are_cut_and_the_count_of_the_rest_is_given(
    world: World, folders: AllowedFolders
) -> None:
    for number in range(230):
        (world.work / "docs" / f"n{number:03}.md").write_text("")
    names = listed(run(GlobTool(folders), {"pattern": "docs/*.md"}))
    assert len(names) == 201
    assert names[0] == "docs/n000.md"
    assert names[199] == "docs/n199.md"
    assert names[200] == "... and 31 more"


def test_code_4_a_name_with_a_control_character_is_shown_escaped_on_one_line(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / "docs" / "bad\x1b[31m.md").write_text("")
    out = run(GlobTool(folders), {"pattern": "docs/bad*"})
    assert out.for_model == "docs/bad\\u001b[31m.md"


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"pattern": 5},
        {"pattern": ""},
        {"pattern": "../*"},
        {"pattern": "a/../b"},
        {"pattern": "/etc/*"},
        {"pattern": "a\nb"},
        {"pattern": "*" * 300},
        {"pattern": "**/**/**/**/**/x"},
        {"pattern": "*", "path": 5},
        {"pattern": "*", "path": "../outside"},
        {"pattern": "*", "path": "out_dir_link"},
        {"pattern": "*", "path": ".ssh"},
        {"pattern": "*", "path": "main.py"},
        {"pattern": "*", "path": "missing"},
    ],
)
def test_code_4_bad_patterns_and_folders_that_are_not_allowed_give_a_tool_error(
    args: JsonObject, folders: AllowedFolders
) -> None:
    with pytest.raises(ToolError):
        run(GlobTool(folders), args)


def test_code_6_a_link_to_the_outside_is_never_listed_or_entered(folders: AllowedFolders) -> None:
    names = listed(run(GlobTool(folders), {"pattern": "**/*"}))
    assert not [n for n in names if "link" in n or "secret" in n]


# CODE 5: search


def test_code_5_a_match_is_shown_as_path_line_and_text_sorted_by_path_then_line(
    folders: AllowedFolders,
) -> None:
    out = run(SearchTool(folders, READ_LIMIT), {"text": "NEEDLE", "ignore_case": False})
    assert listed(out) == [
        ".git/HEAD:1: ref: NEEDLE",
        ".gitignore:1: NEEDLE",
        "main.py:2: print('NEEDLE one')",
        "tests/test_mod.py:1: NEEDLE in a test",
    ]


def test_code_5_the_text_is_literal_not_a_pattern(folders: AllowedFolders) -> None:
    tool = SearchTool(folders, READ_LIMIT)
    assert listed(run(tool, {"text": "a.c"})) == ["src/pkg/data.txt:1: a.c abc (paren)"]
    assert listed(run(tool, {"text": "(paren)"})) == ["src/pkg/data.txt:1: a.c abc (paren)"]
    assert listed(run(tool, {"text": ".*"})) == ["(no matches)"]


def test_code_5_ignore_case_finds_the_other_capitals(folders: AllowedFolders) -> None:
    tool = SearchTool(folders, READ_LIMIT)
    assert listed(run(tool, {"text": "needle two"})) == [
        "src/pkg/mod.py:2:     return 'needle two'"
    ]
    both = listed(run(tool, {"text": "NEEDLE TWO", "ignore_case": True}))
    assert both == ["src/pkg/mod.py:2:     return 'needle two'"]
    assert listed(run(tool, {"text": "NEEDLE TWO"})) == ["(no matches)"]


def test_code_5_the_glob_argument_and_the_folder_argument_narrow_the_search(
    folders: AllowedFolders,
) -> None:
    tool = SearchTool(folders, READ_LIMIT)
    assert listed(run(tool, {"text": "NEEDLE", "glob": "tests/**"})) == [
        "tests/test_mod.py:1: NEEDLE in a test"
    ]
    assert listed(run(tool, {"text": "needle", "path": "src"})) == [
        "pkg/mod.py:2:     return 'needle two'"
    ]
    assert listed(run(tool, {"text": "NEEDLE", "path": "main.py"})) == [
        "main.py:2: print('NEEDLE one')"
    ]


def test_code_5_a_long_line_is_cut_at_300_characters_and_marked(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / "docs" / "long.md").write_text("NEEDLE" + "x" * 400 + "\n" + "NEEDLE" + "y" * 294)
    out = listed(run(SearchTool(folders, READ_LIMIT), {"text": "NEEDLE", "glob": "docs/*"}))
    assert out == [
        "docs/long.md:1: NEEDLE" + "x" * 294 + "...",
        "docs/long.md:2: NEEDLE" + "y" * 294,
    ]


def test_code_5_at_most_100_matches_are_given_and_the_output_says_it_stopped(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / "docs" / "many.md").write_text("hit\n" * 150)
    out = listed(run(SearchTool(folders, READ_LIMIT), {"text": "hit", "glob": "docs/*"}))
    assert len(out) == 101
    assert out[99] == "docs/many.md:100: hit"
    assert out[100] == "... stopped after 100 matches"
    (world.work / "docs" / "many.md").write_text("hit\n" * 100)
    assert (
        len(listed(run(SearchTool(folders, READ_LIMIT), {"text": "hit", "glob": "docs/*"}))) == 100
    )


def test_code_5_binary_and_very_large_files_are_skipped(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / "docs" / "blob.bin").write_bytes(b"NEEDLE\x00\x01")
    (world.work / "docs" / "latin.txt").write_bytes(b"NEEDLE \xff\xfe")
    (world.work / "docs" / "huge.txt").write_text("NEEDLE " + "z" * READ_LIMIT)
    out = listed(run(SearchTool(folders, READ_LIMIT), {"text": "NEEDLE", "glob": "docs/*"}))
    assert out == ["(no matches)"]


def test_code_5_protected_files_and_links_to_the_outside_are_never_searched(
    folders: AllowedFolders,
) -> None:
    out = run(SearchTool(folders, READ_LIMIT), {"text": "NEEDLE"}).for_model
    for leaked in ("outside", "NEEDLE=1", "NEEDLE key", "quarantined", "NEEDLE config"):
        assert leaked not in out


def test_code_5_a_matching_line_with_control_characters_is_shown_escaped(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / "docs" / "esc.md").write_text("NEEDLE \x1b[31m red\n")
    out = run(SearchTool(folders, READ_LIMIT), {"text": "NEEDLE", "glob": "docs/*"})
    assert out.for_model == "docs/esc.md:1: NEEDLE \\u001b[31m red"


def test_code_5_the_audit_text_counts_matches_and_never_shows_the_matched_text(
    folders: AllowedFolders,
) -> None:
    out = run(SearchTool(folders, READ_LIMIT), {"text": "NEEDLE", "glob": "tests/**"})
    assert "1 match" in out.for_audit
    assert "NEEDLE" not in out.for_audit
    whole = run(SearchTool(folders, READ_LIMIT), {"text": "NEEDLE"})
    assert "searched 7 files" in whole.for_audit
    assert "4 matches" in whole.for_audit


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"text": ""},
        {"text": 5},
        {"text": "x\ny"},
        {"text": "x", "path": 5},
        {"text": "x", "path": "../outside"},
        {"text": "x", "path": ".env"},
        {"text": "x", "path": "out_file_link.py"},
        {"text": "x", "path": "missing"},
        {"text": "x", "glob": 5},
        {"text": "x", "glob": "../*"},
        {"text": "x", "ignore_case": "yes"},
    ],
)
def test_code_5_bad_arguments_and_paths_that_are_not_allowed_give_a_tool_error(
    args: JsonObject, folders: AllowedFolders
) -> None:
    with pytest.raises(ToolError):
        run(SearchTool(folders, READ_LIMIT), args)


def test_code_6_a_search_names_nothing_that_is_outside(folders: AllowedFolders) -> None:
    out = run(SearchTool(folders, READ_LIMIT), {"text": "outside"}).for_model
    assert out == "(no matches)"


# Both tools


@pytest.mark.parametrize("args", [{"pattern": "*", "text": "x"}, {}, {"path": 5}])
def test_code_4_neither_tool_ever_asks_for_approval(
    args: JsonObject, folders: AllowedFolders
) -> None:
    assert GlobTool(folders).assess(args) == Safe()
    assert SearchTool(folders, READ_LIMIT).assess(args) == Safe()


def test_code_4_both_tools_register_and_describe_their_arguments(folders: AllowedFolders) -> None:
    glob_tool, search_tool = GlobTool(folders), SearchTool(folders, READ_LIMIT)
    registry = ToolRegistry()
    registry.register(glob_tool)
    registry.register(search_tool)
    assert argument_types(glob_tool) == {"": "object", "pattern": "string", "path": "string"}
    assert argument_types(search_tool) == {
        "": "object",
        "text": "string",
        "path": "string",
        "glob": "string",
        "ignore_case": "boolean",
    }
    assert glob_tool.input_schema["required"] == ["pattern"]
    assert search_tool.input_schema["required"] == ["text"]
    assert "**/*.py" in glob_tool.describe({"pattern": "**/*.py"})
    assert "needle" in search_tool.describe({"text": "needle"})


# Limits and edges


def test_code_4_a_pattern_may_be_200_characters_and_have_three_double_stars_but_no_more(
    folders: AllowedFolders,
) -> None:
    tool = GlobTool(folders)
    run(tool, {"pattern": "a" * 200})
    run(tool, {"pattern": "**/**/**/x"})
    for pattern in ("a" * 201, "**/**/**/**/x"):
        with pytest.raises(ToolError):
            run(tool, {"pattern": pattern})


def test_code_4_exactly_200_results_are_all_given_with_no_note_about_more(
    world: World, folders: AllowedFolders
) -> None:
    for number in range(200):
        (world.work / "docs" / f"n{number:03}.md").write_text("")
    out = run(GlobTool(folders), {"pattern": "docs/n*.md"})
    assert len(listed(out)) == 200
    assert "more" not in out.for_model


def test_code_4_the_audit_text_and_the_one_line_summary_count_the_files(
    world: World, folders: AllowedFolders
) -> None:
    out = run(GlobTool(folders), {"pattern": "**/*.py"})
    assert out.for_audit == f"listed 3 files in {world.work}"
    assert out.brief == "Found 3 files"


def test_code_4_the_approval_free_description_names_the_pattern_and_folder(
    folders: AllowedFolders,
) -> None:
    glob_tool = GlobTool(folders)
    assert glob_tool.describe({"pattern": "*.py"}) == "find files matching *.py in ."
    assert glob_tool.describe({"pattern": "*.py", "path": "src"}) == (
        "find files matching *.py in src"
    )
    assert SearchTool(folders, READ_LIMIT).describe({"text": "x"}) == "search for 'x' in ."


def test_code_4_a_folder_that_cannot_be_opened_does_not_stop_the_rest(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / "aaa").mkdir()
    (world.work / "aaa" / "hidden.py").write_text("")
    (world.work / "aaa").chmod(0)
    try:
        out = run(GlobTool(folders), {"pattern": "**/*.py"})
    finally:
        (world.work / "aaa").chmod(0o700)
    assert listed(out) == ["main.py", "src/pkg/mod.py", "tests/test_mod.py"]


def test_code_4_only_30_folder_levels_are_entered(world: World, folders: AllowedFolders) -> None:
    deep = world.work / "deep"
    for level in range(31):
        deep = deep / "d"
        deep.mkdir(parents=True)
        if level in (28, 29):
            (deep / "f.txt").write_text("")
    names = listed(run(GlobTool(folders), {"pattern": "deep/**"}))
    assert names == ["deep/" + "d/" * 29 + "f.txt"]


def test_code_4_a_huge_folder_stops_after_20000_entries_and_says_so(
    world: World, folders: AllowedFolders
) -> None:
    big = world.work / "big"
    big.mkdir()
    for number in range(20_000):
        (big / f"f{number}").touch()
    note = "(stopped after looking at 20000 entries)"
    assert note not in run(GlobTool(folders), {"pattern": "*", "path": "big"}).for_model
    (big / "f_extra").touch()
    assert note in run(GlobTool(folders), {"pattern": "*", "path": "big"}).for_model
    assert note in run(SearchTool(folders, READ_LIMIT), {"text": "x", "path": "big"}).for_model


def test_code_5_text_with_a_carriage_return_is_refused(folders: AllowedFolders) -> None:
    with pytest.raises(ToolError):
        run(SearchTool(folders, READ_LIMIT), {"text": "a\rb"})


def test_code_5_a_binary_or_large_file_does_not_stop_the_search_of_the_files_after_it(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / "docs" / "a.bin").write_bytes(b"NEEDLE\x00")
    (world.work / "docs" / "b.txt").write_text("z" * (READ_LIMIT + 1))
    (world.work / "docs" / "c.txt").write_text("NEEDLE found")
    out = run(SearchTool(folders, READ_LIMIT), {"text": "NEEDLE", "glob": "docs/*"})
    assert out.for_model == "docs/c.txt:1: NEEDLE found"


def test_code_5_a_file_of_exactly_the_read_limit_is_searched_to_its_last_byte(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / "docs" / "edge.txt").write_text("y" * (READ_LIMIT - 7) + "\nNEEDLE")
    out = run(SearchTool(folders, READ_LIMIT), {"text": "NEEDLE", "glob": "docs/edge.txt"})
    assert out.for_model == "docs/edge.txt:2: NEEDLE"
    assert out.for_audit == f"searched 1 files in {world.work}: 1 matches"
    assert out.brief == "Found 1 matches"


def test_code_5_ignore_case_matches_whatever_capitals_the_file_has(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / "docs" / "caps.md").write_text("Some NEEDLE Here\n")
    tool = SearchTool(folders, READ_LIMIT)
    out = run(tool, {"text": "needle here", "glob": "docs/caps.md", "ignore_case": True})
    assert out.for_model == "docs/caps.md:1: Some NEEDLE Here"


def test_code_5_a_path_that_is_neither_a_folder_nor_a_file_is_refused(
    world: World, folders: AllowedFolders
) -> None:
    os.mkfifo(world.work / "pipe")
    with pytest.raises(ToolError):
        run(SearchTool(folders, READ_LIMIT), {"text": "x", "path": "pipe"})

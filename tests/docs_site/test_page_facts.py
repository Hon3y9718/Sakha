"""Commands, settings and unmerged features named on the pages (PLAN 31: DOC-3, DOC-4, DOC-6)."""

import re

from agentos.cli.usage import CLI_COMMANDS
from agentos.core.settings import REGISTRY
from tests.docs_site.site_files import page_files, page_slug

FENCE = re.compile(r"^(\s*)```[^\n]*\n(.*?)^\1```", re.DOTALL | re.MULTILINE)
BACKTICKS = re.compile(r"`([^`\n]+)`")
TOP_OPTIONS = {"--help", "-h", "--version", "-V"}
SUBCOMMAND_WORD = re.compile(r"(?<![\w-])[a-z][a-z-]*(?![\w:-])")
FILE_ENDINGS = {"md", "toml", "json", "py", "env", "db", "yaml", "yml", "conf", "txt", "sh"}
SECTIONS = {entry.name.split(".")[0] for entry in REGISTRY if "." in entry.name}
SETTING_NAMES = {entry.name for entry in REGISTRY}
ARRIVES_BOX = re.compile(r"^:::note\[Arrives with v0\.0\.1\]\n.*?^:::$", re.DOTALL | re.MULTILINE)
UNMERGED = [
    r"public_url",
    r"access\.sakha\.dev",
    r"agentos folders",
    r"docker compose",
    r"docker run",
]
SAKHA_COMMAND = re.compile(r"^\s*sakha( |$)")
ROADMAP_PAGES = {
    "maintainers/roadmap",
    "maintainers/known-issues",
    "maintainers/improve-next",
    "reference/changelog",
}


def code_lines(text: str) -> list[str]:
    return [line for match in FENCE.finditer(text) for line in match.group(2).splitlines()]


def subcommand_words(name: str) -> set[str]:
    """The lowercase words after the command name in its usage rows (subcommands and choices)."""
    words: set[str] = set()
    for command in CLI_COMMANDS:
        if command.name == name:
            words.update(SUBCOMMAND_WORD.findall(command.usage.split(f"agentos {name}", 1)[1]))
    return words - {name}


def unknown_commands(text: str) -> list[str]:
    """Code lines starting with `agentos ` that name no real command or subcommand."""
    names = {command.name for command in CLI_COMMANDS}
    bad: list[str] = []
    for line in code_lines(text):
        line = line.strip()
        if not line.startswith("agentos "):
            continue
        tokens = line.split()
        command = tokens[1]
        if command in names:
            allowed = subcommand_words(command)
            second = tokens[2] if len(tokens) > 2 else ""
            if allowed and SUBCOMMAND_WORD.fullmatch(second) and second not in allowed:
                bad.append(line)
        elif command not in TOP_OPTIONS:
            bad.append(line)
    return bad


def unknown_settings(text: str) -> list[str]:
    """Backticked dotted names in a known settings section that the registry does not have.

    Names inside an Arrives box are about unmerged settings and are skipped.
    """
    bad: list[str] = []
    for span in BACKTICKS.findall(ARRIVES_BOX.sub("", text)):
        is_key = re.fullmatch(r"[a-z_]+(\.[a-z_]+)+", span) and span.split(".")[0] in SECTIONS
        if is_key and span.rsplit(".", 1)[1] not in FILE_ENDINGS and span not in SETTING_NAMES:
            bad.append(span)
    return bad


def unmerged_mentions(text: str) -> list[str]:
    """Mentions of features not on main that sit outside an "Arrives with v0.0.1" box."""
    outside = ARRIVES_BOX.sub("", text)
    found = [
        match.group(0)
        for pattern in UNMERGED
        for match in re.finditer(pattern, outside, re.IGNORECASE)
    ]
    found += [line for line in code_lines(outside) if SAKHA_COMMAND.match(line)]
    return found


def test_doc_3_the_command_check_catches_a_made_up_command_or_subcommand() -> None:
    sample = '```\nagentos frobnicate\nagentos devices explode x\nagentos run "hi"\n```\n'
    assert unknown_commands(sample) == ["agentos frobnicate", "agentos devices explode x"]


def test_doc_3_every_agentos_command_in_a_code_block_exists() -> None:
    bad = {
        page_slug(path): unknown_commands(path.read_text(encoding="utf-8")) for path in page_files()
    }
    assert {slug: lines for slug, lines in bad.items() if lines} == {}


def test_doc_4_the_setting_check_catches_a_made_up_key() -> None:
    sample = "Set `server.port` and `server.nonsense`, edit `config.toml`, see `shell.md`."
    assert unknown_settings(sample) == ["server.nonsense"]


def test_doc_4_every_setting_named_on_a_page_is_in_the_registry() -> None:
    bad = {
        page_slug(path): unknown_settings(path.read_text(encoding="utf-8")) for path in page_files()
    }
    assert {slug: names for slug, names in bad.items() if names} == {}


def test_doc_6_the_unmerged_check_allows_only_the_arrives_box() -> None:
    sample = (
        ":::note[Arrives with v0.0.1]\nUse access.sakha.dev and public_url.\n:::\n\n"
        "Also Docker Compose is here.\n\n```\nsakha start\n```\n"
    )
    assert unmerged_mentions(sample) == ["Docker Compose", "sakha start"]


def test_doc_6_unmerged_features_appear_only_inside_an_arrives_box() -> None:
    bad = {
        page_slug(path): unmerged_mentions(path.read_text(encoding="utf-8"))
        for path in page_files()
        if page_slug(path) not in ROADMAP_PAGES
    }
    assert {slug: found for slug, found in bad.items() if found} == {}

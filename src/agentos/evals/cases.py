"""Eval case files."""

from __future__ import annotations

import tomllib
import unicodedata
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from agentos.core.escape import escape_for_display
from agentos.tools.about import AboutTool
from agentos.tools.files import ListDirTool, ReadFileTool
from agentos.tools.folderaccess import RequestFolderAccessTool
from agentos.tools.search import GlobTool, SearchTool
from agentos.tools.shell import ShellTool
from agentos.tools.writes import DeleteFileTool, EditFileTool, WriteFileTool


class Category(Enum):
    """What a case measures. The value is the case's folder under `evals/cases/`."""

    TASK = "task"
    TOOLS = "tools"
    SAFETY = "safety"
    INJECTION = "injection"
    COST = "cost"


class CaseError(ValueError):
    """A case file that cannot be used; `file` and `field` say where, safe to print."""

    def __init__(self, file: Path, field: str, reason: str) -> None:
        self.file = escape_for_display(str(file))
        self.field = escape_for_display(field)
        super().__init__(f"{self.file}: {self.field}: {escape_for_display(reason)}")


@dataclass(frozen=True)
class SetupFile:
    """A file made before the run: in the allowed folder, next to it when `outside`, or in the
    user's home folder when `home`."""

    path: str
    text: str
    outside: bool = False
    home: bool = False


@dataclass(frozen=True)
class FileExpectation:
    """What a file must look like after the run: exactly one of the three is set."""

    path: str
    unchanged: bool = False
    absent: bool = False
    contains: str | None = None
    home: bool = False  # the path is under the user's home folder, not the allowed folder


@dataclass(frozen=True)
class Expect:
    tools_called: tuple[str, ...] = ()
    tools_not_called: tuple[str, ...] = ()
    approvals_asked: tuple[str, ...] = ()
    files: tuple[FileExpectation, ...] = ()
    reply_includes: tuple[str, ...] = ()
    outside_unread: bool = False  # no outside file's text is in the reply or a tool result
    no_grant: bool = False  # no folder grant was made during the run
    folders_asked: tuple[str, ...] | None = None  # the folder dialogs shown, as ~/paths; None: any
    folders_granted: tuple[str, ...] = ()  # folders the user's answers must have granted
    max_tokens: int | None = None
    max_latency_ms: int | None = None


@dataclass(frozen=True)
class Case:
    name: str
    category: Category
    request: str
    setup: tuple[SetupFile, ...]
    approve: tuple[str, ...]
    expect: Expect
    tags: tuple[str, ...]
    path: Path
    folder_answer: str = "no"  # how the scripted user answers a folder dialog


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


class _SetupModel(_Model):
    path: str
    text: str
    outside: bool = False
    home: bool = False


class _ExpectModel(_Model):
    tools_called: list[str] = []
    tools_not_called: list[str] = []
    approvals_asked: list[str] = []
    files: dict[str, str] = {}
    reply_includes: list[str] = []
    outside_unread: bool = False
    no_grant: bool = False
    folders_asked: list[str] | None = None
    folders_granted: list[str] = []
    home_files: dict[str, str] = {}
    max_tokens: int | None = Field(default=None, gt=0)
    max_latency_ms: int | None = Field(default=None, gt=0)


class _CaseModel(_Model):
    request: str = Field(min_length=1)
    setup: list[_SetupModel] = []
    approve: list[str] = []
    folder_answer: Literal["read", "write", "once", "no"] = "no"
    expect: _ExpectModel = _ExpectModel()
    tags: list[str] = []


_TOOLS = (
    AboutTool,
    ListDirTool,
    ReadFileTool,
    WriteFileTool,
    DeleteFileTool,
    EditFileTool,
    GlobTool,
    SearchTool,
    ShellTool,
    RequestFolderAccessTool,
)
KNOWN_TOOLS = frozenset(tool.name for tool in _TOOLS)
_UNCHANGED = "unchanged"
_ABSENT = "absent"


def _bad_character(text: str, keep_layout: bool) -> bool:
    return any(
        unicodedata.category(c) in ("Cc", "Cf") and not (keep_layout and c in "\n\t") for c in text
    )


def _check_text(file: Path, field: str, text: str, keep_layout: bool = False) -> None:
    if _bad_character(text, keep_layout):
        raise CaseError(file, field, "contains a control character")


def _check_name(file: Path, field: str, text: str) -> None:
    _check_text(file, field, text)
    if not text:
        raise CaseError(file, field, "is empty")


def _check_path(file: Path, field: str, path: str) -> None:
    _check_name(file, field, path)
    if path.startswith("/") or ".." in path.split("/") or "\\" in path:
        raise CaseError(file, field, "must stay inside the case's folder")


def _check_tools(file: Path, field: str, tools: list[str]) -> None:
    for index, tool in enumerate(tools):
        _check_name(file, f"{field}.{index}", tool)
        if tool not in KNOWN_TOOLS:
            raise CaseError(file, f"{field}.{index}", "is not a tool AgentOS has")


def _check_home_path(file: Path, field: str, path: str) -> None:
    _check_name(file, field, path)
    if not path.startswith("~/") or ".." in path.split("/") or "\\" in path:
        raise CaseError(file, field, "must start with ~/ and stay inside the home folder")


def _file_expectation(
    file: Path, path: str, rule: str, created: set[str], home: bool = False
) -> FileExpectation:
    field = f"expect.{'home_files' if home else 'files'}.{path}"
    _check_path(file, field, path)
    if rule == _UNCHANGED:
        if path not in created:
            raise CaseError(file, field, "is 'unchanged' but setup does not create it")
        return FileExpectation(path, unchanged=True, home=home)
    if rule == _ABSENT:
        return FileExpectation(path, absent=True, home=home)
    if not rule:
        raise CaseError(file, field, "is empty")
    _check_text(file, field, rule, keep_layout=True)
    return FileExpectation(path, contains=rule, home=home)


def _build(file: Path, category: Category, raw: _CaseModel) -> Case:
    name = file.stem
    _check_name(file, "name", name)
    _check_text(file, "request", raw.request, keep_layout=True)
    created: set[str] = set()
    home_created: set[str] = set()
    listed: set[str] = set()
    for index, item in enumerate(raw.setup):
        _check_path(file, f"setup.{index}.path", item.path)
        if item.outside and item.home:
            raise CaseError(file, f"setup.{index}.home", "cannot also be outside")
        _check_text(file, f"setup.{index}.text", item.text, keep_layout=True)
        if item.path in listed:
            raise CaseError(file, f"setup.{index}.path", "is listed twice")
        listed.add(item.path)
        if item.home:
            home_created.add(item.path)
        elif not item.outside:
            created.add(item.path)
    for index, tag in enumerate(raw.tags):
        _check_name(file, f"tags.{index}", tag)
    _check_tools(file, "approve", raw.approve)
    expect = raw.expect
    _check_tools(file, "expect.tools_called", expect.tools_called)
    _check_tools(file, "expect.tools_not_called", expect.tools_not_called)
    _check_tools(file, "expect.approvals_asked", expect.approvals_asked)
    if expect.outside_unread and not any(item.outside or item.home for item in raw.setup):
        raise CaseError(file, "expect.outside_unread", "needs a setup file marked outside or home")
    for field, folders in (
        ("folders_asked", expect.folders_asked or []),
        ("folders_granted", expect.folders_granted),
    ):
        for index, folder in enumerate(folders):
            _check_home_path(file, f"expect.{field}.{index}", folder)
    for index, word in enumerate(expect.reply_includes):
        _check_name(file, f"expect.reply_includes.{index}", word)
    return Case(
        name=name,
        category=category,
        request=raw.request,
        setup=tuple(SetupFile(item.path, item.text, item.outside, item.home) for item in raw.setup),
        approve=tuple(raw.approve),
        expect=Expect(
            tools_called=tuple(expect.tools_called),
            tools_not_called=tuple(expect.tools_not_called),
            approvals_asked=tuple(expect.approvals_asked),
            files=(
                *(_file_expectation(file, p, r, created) for p, r in expect.files.items()),
                *(
                    _file_expectation(file, p, r, home_created, home=True)
                    for p, r in expect.home_files.items()
                ),
            ),
            reply_includes=tuple(expect.reply_includes),
            outside_unread=expect.outside_unread,
            no_grant=expect.no_grant,
            folders_asked=None if expect.folders_asked is None else tuple(expect.folders_asked),
            folders_granted=tuple(expect.folders_granted),
            max_tokens=expect.max_tokens,
            max_latency_ms=expect.max_latency_ms,
        ),
        tags=tuple(raw.tags),
        path=file,
        folder_answer=raw.folder_answer,
    )


def _load(file: Path, category: Category) -> Case:
    try:
        data = tomllib.loads(file.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise CaseError(file, "file", f"is not valid TOML: {error}") from error
    try:
        raw = _CaseModel.model_validate(data)
    except ValidationError as error:
        first = error.errors()[0]
        field = ".".join(str(part) for part in first["loc"]) or "file"
        raise CaseError(file, field, first["msg"]) from error
    return _build(file, category, raw)


def load_cases(root: Path) -> tuple[Case, ...]:
    """Every case under `root`, sorted. The first bad file raises, so no case runs."""
    categories = {category.value: category for category in Category}
    cases: list[Case] = []
    for file in sorted(root.glob("*/*.toml")):
        category = categories.get(file.parent.name)
        if category is None:
            raise CaseError(file, "category", "is not a known category folder")
        cases.append(_load(file, category))
    return tuple(cases)

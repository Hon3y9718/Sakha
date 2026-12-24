"""Reading a `SKILL.md`: the header between `---` lines, then the instructions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import cast

import yaml

from agentos.core.config import MAX_SKILL_NAME, SKILL_NAME_PATTERN
from agentos.core.escape import strip_hiding


class SkillError(Exception):
    """A `SKILL.md` is not valid. The message names the field and never repeats its value."""


@dataclass(frozen=True)
class Skill:
    """What a `SKILL.md` says."""

    name: str
    description: str
    when_to_use: str | None
    argument_hint: str | None
    arguments: tuple[str, ...]
    disable_model_invocation: bool
    user_invocable: bool
    license: str | None
    metadata: tuple[tuple[str, str], ...]
    allowed_tools: tuple[str, ...]
    body: str
    runs_commands: bool


MAX_HEADER_BYTES = 16 * 1024
MAX_DESCRIPTION = 1024
_OPENING = re.compile(r"---[ \t]*\r?\n")
_CLOSING = re.compile(r"^---[ \t]*\r?$", re.MULTILINE)
_COMMAND = re.compile(r"!`[^`\n]+`")


def parse_skill(text: str, folder_name: str) -> Skill:
    """The skill in `text`; `SkillError` if it is invalid or its name is not `folder_name`."""
    opening = _OPENING.match(text)
    if opening is None:
        raise SkillError("header: the file must start with a --- line")
    rest = text[opening.end() :]
    closing = _CLOSING.search(rest)
    if closing is None:
        raise SkillError("header: there is no closing --- line")
    header = rest[: closing.start()]
    if len(header.encode("utf-8", "replace")) > MAX_HEADER_BYTES:
        raise SkillError("header: longer than 16 KiB")
    try:
        data: object = yaml.safe_load(header)
    except yaml.YAMLError, ValueError, RecursionError, OverflowError:
        raise SkillError("header: not valid YAML") from None
    if not isinstance(data, dict):
        raise SkillError("header: must be a mapping of fields")
    fields = cast("dict[object, object]", data)
    body = rest[closing.end() :].removeprefix("\n")
    name = _name(fields.get("name"), folder_name)
    description = _text(fields, "description")
    if description is None or not 1 <= len(description) <= MAX_DESCRIPTION:
        raise SkillError("description: must be 1 to 1024 characters")
    return Skill(
        name=name,
        description=description,
        when_to_use=_text(fields, "when_to_use"),
        argument_hint=_text(fields, "argument-hint"),
        arguments=_words(fields, "arguments"),
        disable_model_invocation=_flag(fields, "disable-model-invocation", default=False),
        user_invocable=_flag(fields, "user-invocable", default=True),
        license=_text(fields, "license"),
        metadata=_metadata(fields.get("metadata")),
        allowed_tools=_words(fields, "allowed-tools"),
        body=body,
        runs_commands=_COMMAND.search(body) is not None,
    )


def is_plain(text: str) -> bool:
    """True if `text` has no control or hiding characters, line breaks and tabs included."""
    return "\n" not in text and "\t" not in text and strip_hiding(text)[1] == 0


def _name(value: object, folder_name: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) > MAX_SKILL_NAME
        or re.fullmatch(SKILL_NAME_PATTERN, value) is None
    ):
        raise SkillError("name: must be 1 to 64 lowercase letters, digits and single hyphens")
    if value != folder_name:
        raise SkillError("name: must equal the name of the skill's folder")
    return value


def _plain(fields: dict[object, object], key: str) -> str | None:
    value = fields.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise SkillError(f"{key}: must be text")
    return value


def _text(fields: dict[object, object], key: str) -> str | None:
    """A field shown on screen: no control or hiding characters (a final line end is dropped)."""
    value = _plain(fields, key)
    if value is None:
        return None
    value = value.rstrip("\n")
    if not is_plain(value):
        raise SkillError(f"{key}: must not contain control or hiding characters")
    return value


def _words(fields: dict[object, object], key: str) -> tuple[str, ...]:
    value = fields.get(key)
    if value is None:
        return ()
    if isinstance(value, str):
        return tuple(value.split())
    if isinstance(value, list):
        items = cast("list[object]", value)
        if all(isinstance(item, str) for item in items):
            return tuple(cast("list[str]", items))
    raise SkillError(f"{key}: must be words separated by spaces, or a list of text")


def _flag(fields: dict[object, object], key: str, *, default: bool) -> bool:
    value = fields.get(key, default)
    if not isinstance(value, bool):
        raise SkillError(f"{key}: must be true or false")
    return value


def _metadata(value: object) -> tuple[tuple[str, str], ...]:
    if value is None:
        return ()
    if isinstance(value, dict):
        pairs = cast("dict[object, object]", value)
        if all(isinstance(v, str | int | float | bool) for v in pairs.values()):
            texts = tuple((str(k), str(v)) for k, v in pairs.items())
            if all(is_plain(text) for pair in texts for text in pair):
                return texts
    raise SkillError("metadata: must map names to plain values without control characters")

"""The one way config.toml is changed: edit the text, check it, then replace the file atomically.

Every writer (grants, shell trust, allowed folders and domains, the model, `config set`) goes
through here, so the file is always private to the user, replaced in one step, and changed only
where the writer meant to change it.
"""

from __future__ import annotations

import os
import re
import tempfile
import tomllib
from pathlib import Path
from typing import cast

import tomlkit

__all__ = [
    "ConfigFileError",
    "is_filler",
    "is_table_header",
    "replace_config",
    "with_item",
    "with_value",
]

_ANY_HEADER = re.compile(r"^\s*\[\[?\s*([^\]\s.]+)[^\]]*\]\]?\s*(?:#.*)?$")


class ConfigFileError(OSError):
    """The change cannot be made safely; the file was left as it was."""


def is_table_header(line: str) -> str | None:
    """The first name of a `[table]` or `[[table]]` header line, else None."""
    found = _ANY_HEADER.match(line)
    return None if found is None else found.group(1).strip("\"'")


def is_filler(line: str) -> bool:
    """A blank line or a comment."""
    return not line.strip() or line.lstrip().startswith("#")


def replace_config(path: Path, old: str, new: str, changed: tuple[str, ...]) -> None:
    """Makes `new` the whole content of `path`, which held `old`, all or nothing.

    Only the key at `changed` (a path like `("shell", "trusted")`) may differ between the two
    texts, or `ConfigFileError` is raised and nothing is written. The file is private to the user
    before it holds anything, and a failure at any step leaves the old file and no temporary file.
    """
    try:
        before, after = tomllib.loads(old), tomllib.loads(new)
    except tomllib.TOMLDecodeError:
        raise ConfigFileError("the config file is not valid, so it was left as it was") from None
    _drop(before, changed)
    _drop(after, changed)
    if before != after:
        raise ConfigFileError(
            "the config file could not be changed safely, so it was left as it was"
        )
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".config-")  # mode 0600
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(new)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _drop(data: dict[str, object], path: tuple[str, ...]) -> None:
    head, rest = path[0], path[1:]
    if head not in data:
        return
    inner = data[head]
    if rest and isinstance(inner, dict):
        _drop(cast("dict[str, object]", inner), rest)
        if not inner:
            del data[head]
    else:
        del data[head]


def with_value(text: str, path: tuple[str, ...], value: object) -> str:
    """The text with the key at `path` (one or two names) set; everything else stays as it was.

    A key that is there is changed in place. A missing key goes at the end of its table, above
    the comments that belong to the next one.
    """
    if _present(text, path):
        document = tomlkit.parse(text)
        _table(document, path)[path[-1]] = value
        return tomlkit.dumps(document)
    return _insert(text, path, value)


def with_item(text: str, path: tuple[str, ...], item: str) -> str | None:
    """The text with `item` added to the list at `path`, or None if it is already in it."""
    if not _present(text, path):
        return _insert(text, path, [item])
    document = tomlkit.parse(text)
    values = _table(document, path)[path[-1]]
    if not isinstance(values, list):
        raise TypeError("the setting is not a list")
    values = cast("list[str]", values)
    if item in values:
        return None
    values.append(item)
    return tomlkit.dumps(document)


def _present(text: str, path: tuple[str, ...]) -> bool:
    data: object = tomllib.loads(text)
    for name in path:
        if not isinstance(data, dict) or name not in data:
            return False
        data = cast("dict[str, object]", data)[name]
    return True


def _table(document: tomlkit.TOMLDocument, path: tuple[str, ...]) -> dict[str, object]:
    found: object = document
    for name in path[:-1]:
        found = cast("dict[str, object]", found)[name]
    return cast("dict[str, object]", found)


def _insert(text: str, path: tuple[str, ...], value: object) -> str:
    key = path[-1]
    line = tomlkit.dumps({key: value})
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    table = path[:-1]
    headers = [i for i, entry in enumerate(lines) if is_table_header(entry) is not None]
    if not table:
        end = headers[0] if headers else len(lines)
        start = -1
    else:
        found = [i for i in headers if _is_exactly(lines[i], table)]
        if not found:
            gap = "\n" if lines and lines[-1].strip() else ""
            return "".join(lines) + f"{gap}[{'.'.join(table)}]\n{line}"
        start = found[0]
        later = [i for i in headers if i > start]
        end = later[0] if later else len(lines)
    while end - 1 > start and is_filler(lines[end - 1]):
        end -= 1  # comments just above the next table belong to it
    return "".join([*lines[:end], line, *lines[end:]])


def _is_exactly(line: str, table: tuple[str, ...]) -> bool:
    names = [re.escape(part) for part in table]
    dotted = r"\s*\.\s*".join(rf"(?:\"{n}\"|'{n}'|{n})" for n in names)
    pattern = rf"\s*\[\s*{dotted}\s*\]\s*(#.*)?"
    return re.fullmatch(pattern, line.rstrip("\n")) is not None

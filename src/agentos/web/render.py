"""The one render function. Every value put into a page is escaped; only its own output is not."""

from __future__ import annotations

import html
from collections.abc import Iterable
from functools import cache
from pathlib import Path
from string import Template

from agentos.core.escape import escape_for_display


class Fragment(str):
    """Markup made by `render`. It is put into a page as it is; a plain `str` never is.

    Only `render` makes one (a subclass, not a `NewType`, so that the check is also made when
    the program runs and not only by pyright).
    """

    __slots__ = ()


EMPTY = Fragment("")

_TEMPLATES = Path(__file__).parent / "templates"


@cache
def _template(name: str) -> Template:
    return Template((_TEMPLATES / f"{name}.html").read_text(encoding="utf-8"))


def _value(value: str) -> str:
    if isinstance(value, Fragment):
        return value
    return html.escape(escape_for_display(value), quote=True)


def render(name: str, /, **values: str) -> Fragment:
    """The template `templates/<name>.html` with each `$placeholder` filled in.

    A plain `str` is first written out the way the terminal shows it (control and bidi characters
    visible, line breaks as `\\n`), then HTML-escaped with quotes, so it is only ever text, in
    any place a placeholder can be. A `Fragment` is inserted as it is.
    """
    return Fragment(_template(name).substitute({k: _value(v) for k, v in values.items()}))


def join(parts: Iterable[Fragment]) -> Fragment:
    """Several fragments one after the other."""
    return Fragment("".join(parts))


def layout_text(text: str) -> Fragment:
    """Text as the terminal prints a reply: line breaks and tabs kept, hiding characters shown."""
    return Fragment(html.escape(escape_for_display(text, keep_layout=True), quote=True))


def terminal_text(text: str) -> Fragment:
    """Text the terminal's own functions already wrote out: only HTML-escaped, not escaped twice."""
    return Fragment(html.escape(text, quote=True))

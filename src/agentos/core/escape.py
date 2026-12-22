"""Writing out the characters in outside text that could hide what it says."""

from __future__ import annotations

import unicodedata

_NAMED = {"\\": "\\\\", "\n": "\\n", "\r": "\\r", "\t": "\\t"}
# Control, format (bidi, zero-width, tags), surrogate, private-use, unassigned, line and paragraph
# separator characters. Space-like characters other than the plain space are added in `_show`.
_LAYOUT = frozenset({"\\", "\n", "\t"})  # left alone when text is printed with its layout kept
_HIDING = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})


def _show(char: str, keep_layout: bool) -> str:
    if keep_layout and char in _LAYOUT:
        return char
    if char in _NAMED:
        return _NAMED[char]
    category = unicodedata.category(char)
    if category in _HIDING or (category == "Zs" and char != " "):
        return f"\\u{{{ord(char):04X}}}"
    return char


def escape_for_display(text: str, *, keep_layout: bool = False) -> str:
    """`text` with every hiding place written out, so what you read is what is there.

    By default the escaping is reversible, so two different texts never look the same. With
    `keep_layout` (for printing a reply) backslashes, line breaks and tabs stay as they are and
    only the characters that could hide something are written out.
    """
    return "".join(_show(char, keep_layout) for char in text)

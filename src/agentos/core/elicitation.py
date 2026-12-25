"""The rules for questions an MCP server may put to the user (PLAN.md, ELI 3, 4, 5)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

from agentos.core.escape import escape_for_display
from agentos.core.jsonvalue import JsonObject, JsonValue

MAX_MESSAGE_BYTES = 2048
MAX_CHOICES = 20
MAX_CHOICE_CHARS = 200
MAX_NAME_CHARS = 200
MAX_URL_CHARS = 2048
CUT_MARKER = "[cut]"

_SCHEMA_KEYS = frozenset({"type", "properties", "required"})
_PROPERTY_KEYS = frozenset({"type", "enum"})

type Action = Literal["accept", "decline", "cancel"]


@dataclass(frozen=True, slots=True)
class FormQuestion:
    """A form question. `message` is escaped for display; `choices` are raw (escape to show)."""

    message: str
    field: str | None = None
    choices: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class UrlQuestion:
    """A request to open `url` (shown in full, with `host` set apart)."""

    message: str
    url: str
    host: str
    elicitation_id: str


@dataclass(frozen=True, slots=True)
class QuestionRefused:
    reason: str


type Question = FormQuestion | UrlQuestion


class ElicitationAnswerError(Exception):
    """An answer that does not fit the question (a choice that was not offered)."""


def _show_message(text: str) -> str:
    raw = text.encode()
    if len(raw) > MAX_MESSAGE_BYTES:
        text = raw[:MAX_MESSAGE_BYTES].decode(errors="ignore")
        return escape_for_display(text) + CUT_MARKER
    return escape_for_display(text)


def _plain(text: str) -> bool:
    return text != "" and escape_for_display(text) == text and " " not in text


def _read_choices(prop: JsonValue) -> tuple[str, ...] | str:
    """The choices of one property, or the reason it is refused."""
    if not isinstance(prop, dict) or prop.keys() != _PROPERTY_KEYS or prop["type"] != "string":
        return "the field is not a plain choice from a fixed list"
    choices = prop["enum"]
    if not isinstance(choices, list) or not 1 <= len(choices) <= MAX_CHOICES:
        return "the list of choices is empty or too long"
    texts = tuple(c for c in choices if isinstance(c, str))
    if len(texts) != len(choices) or len(set(texts)) != len(texts):
        return "the choices are not all different strings"
    if any(len(c) > MAX_CHOICE_CHARS for c in texts):
        return "a choice is too long"
    return texts


def _read_form(message: str, schema: JsonValue) -> FormQuestion | QuestionRefused:
    if not isinstance(schema, dict) or schema.get("type") != "object":
        return QuestionRefused("the form is not an object schema")
    if not set(schema) <= _SCHEMA_KEYS:
        return QuestionRefused("the form has an unsupported key")
    props = schema.get("properties", {})
    required = schema.get("required", [])
    if not isinstance(props, dict) or len(props) > 1:
        return QuestionRefused("the form asks for more than one field")
    if not isinstance(required, list) or not all(
        isinstance(r, str) and r in props for r in required
    ):
        return QuestionRefused("the form requires a field it does not have")
    shown = _show_message(message)
    if not props:
        return FormQuestion(shown)
    ((name, prop),) = props.items()
    if not name or len(name) > MAX_NAME_CHARS:
        return QuestionRefused("the field name is empty or too long")
    choices = _read_choices(prop)
    if isinstance(choices, str):
        return QuestionRefused(choices)
    return FormQuestion(shown, name, choices)


def _read_url(message: str, params: JsonObject) -> UrlQuestion | QuestionRefused:
    url, ident = params.get("url"), params.get("elicitationId")
    if not isinstance(url, str) or not isinstance(ident, str):
        return QuestionRefused("the address or the question id is missing")
    if not _plain(ident) or len(ident) > MAX_NAME_CHARS:
        return QuestionRefused("the question id is not plain text")
    if len(url) > MAX_URL_CHARS or not _plain(url):
        return QuestionRefused("the address is too long or has hidden characters")
    parts = urlsplit(url)
    try:
        _ = parts.port
    except ValueError:
        return QuestionRefused("the address has a bad port")
    if parts.scheme not in ("http", "https"):
        return QuestionRefused("the address is not http or https")
    if not parts.hostname or "@" in parts.netloc:
        return QuestionRefused("the address has no host or has a user name in it")
    return UrlQuestion(_show_message(message), url, parts.hostname, ident)


def read_question(params: JsonValue) -> Question | QuestionRefused:
    """The question in the params of an `elicitation/create` request, or why it is refused."""
    if not isinstance(params, dict):
        return QuestionRefused("the request has no parameters")
    message = params.get("message")
    if not isinstance(message, str) or not message:
        return QuestionRefused("the question has no text")
    mode = params.get("mode", "form")
    if mode == "url":
        return _read_url(message, params)
    if mode != "form":
        return QuestionRefused("the question mode is not supported")
    return _read_form(message, params.get("requestedSchema"))


def question_key(server: str, question: Question) -> str:
    """The same for the same server and exact question, different for any change."""
    if isinstance(question, FormQuestion):
        body: JsonValue = ["form", question.message, question.field, list(question.choices)]
    else:
        body = ["url", question.message, question.url]
    canonical = json.dumps([server, body])
    return hashlib.sha256(canonical.encode()).hexdigest()


def answer_result(question: Question, action: Action, choice: str | None = None) -> JsonObject:
    """The result to send back: accept (with the choice, if one was asked), decline or cancel."""
    if action != "accept":
        return {"action": action}
    if isinstance(question, FormQuestion) and question.field is not None:
        if choice not in question.choices:
            raise ElicitationAnswerError("the choice was not one of those offered")
        return {"action": "accept", "content": {question.field: choice}}
    return {"action": "accept"}

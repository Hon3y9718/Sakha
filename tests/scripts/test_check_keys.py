"""Acceptance tests for the provider key check (docs/PLAN.md, KEY 1-4)."""

import io
import json
import urllib.error
import urllib.request
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from scripts.check_keys import (
    TARGETS,
    EnvKey,
    HasStatus,
    Opener,
    Target,
    check,
    main,
    parse_env,
    run,
)

KEY = "k3y-0123456789abcdef"
ALL = {t.names[0]: EnvKey(KEY, ()) for t in TARGETS}


class Response:
    def __init__(self, status: int) -> None:
        self.status = status


def answering(status: int) -> Opener:
    def opener(request: urllib.request.Request) -> AbstractContextManager[HasStatus]:
        return nullcontext(Response(status))

    return opener


def failing(code: int, body: object = None) -> Opener:
    raw = json.dumps(body).encode() if body is not None else b"not json"

    def opener(request: urllib.request.Request) -> AbstractContextManager[HasStatus]:
        raise urllib.error.HTTPError(request.full_url, code, "e", {}, io.BytesIO(raw))  # type: ignore[arg-type]

    return opener


def write_env(tmp_path: Path, env: dict[str, EnvKey]) -> Path:
    path = tmp_path / ".env"
    path.write_text("".join(f"{name}={key.value}\n" for name, key in env.items()))
    return path


# KEY 1

AUTH = {
    "Together": ("https://api.together.xyz/v1/models", {"authorization": f"Bearer {KEY}"}),
    "OpenAI": ("https://api.openai.com/v1/models", {"authorization": f"Bearer {KEY}"}),
    "Groq": ("https://api.groq.com/openai/v1/models", {"authorization": f"Bearer {KEY}"}),
    "Gemini": ("https://generativelanguage.googleapis.com/v1beta/models", {"x-goog-api-key": KEY}),
    "Anthropic": (
        "https://api.anthropic.com/v1/models",
        {"x-api-key": KEY, "anthropic-version": "2023-06-01"},
    ),
}


@pytest.mark.parametrize("target", TARGETS, ids=lambda t: t.label)
def test_key_1_the_key_goes_in_a_header_and_never_in_the_url(target: Target) -> None:
    sent: list[urllib.request.Request] = []

    def recording(request: urllib.request.Request) -> AbstractContextManager[HasStatus]:
        sent.append(request)
        return nullcontext(Response(200))

    check(target, KEY, recording)
    url, headers = AUTH[target.label]
    (request,) = sent
    assert request.get_method() == "GET"
    assert request.full_url.startswith(url)
    assert KEY not in request.full_url
    sent_headers = {name.lower(): value for name, value in request.header_items()}
    assert headers.items() <= sent_headers.items()


# KEY 2


@pytest.mark.parametrize(
    ("opener", "text"),
    [
        (answering(200), "OK (HTTP 200)"),
        (failing(401), "HTTP 401: key rejected"),
        (failing(403), "HTTP 403: key not allowed here"),
        (failing(429), "HTTP 429: rate limit or no quota"),
        (
            failing(429, {"error": {"code": "insufficient_quota", "message": "You are broke"}}),
            "HTTP 429: rate limit or no quota [insufficient_quota]",
        ),
    ],
)
def test_key_2_statuses_get_a_plain_meaning_and_no_error_messages(
    opener: Opener, text: str
) -> None:
    assert check(TARGETS[0], KEY, opener) == text


@pytest.mark.parametrize("error", [urllib.error.URLError("no route"), TimeoutError()])
def test_key_2_connection_failures_say_so(error: Exception) -> None:
    def opener(request: urllib.request.Request) -> AbstractContextManager[HasStatus]:
        raise error

    assert check(TARGETS[0], KEY, opener) == f"could not connect ({type(error).__name__})"


# KEY 3

KEYS = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_", min_size=16
)


@given(KEYS, st.sampled_from([200, 401, 429, 500]))
def test_key_3_output_never_contains_a_key_even_when_the_provider_echoes_it(
    key: str, code: int
) -> None:
    echoing = failing(code, {"error": {"message": f"bad key {key}", "code": key, "type": key}})
    env = {t.names[0]: EnvKey(key, ()) for t in TARGETS}
    for opener in (echoing, answering(code)):
        lines, _ = run(env, opener, dry_run=False)
        assert all(key not in line for line in lines)
    assert all(key not in line for line in run(env, echoing, dry_run=True)[0])


# KEY 4


def test_key_4_stray_quotes_and_spaces_are_cleaned_and_reported() -> None:
    text = '# OLD_KEY=1\nDEBUG=1\nexport OPENAI_API_KEY=" sk-123 "\nGROQ_API_KEY=\n'
    assert parse_env(text) == {
        "OPENAI_API_KEY": EnvKey("sk-123", ("wrapped in quotes", "has leading/trailing spaces")),
        "GROQ_API_KEY": EnvKey("", ("is empty",)),
    }


def test_key_4_missing_and_empty_variables_are_named_and_fail_the_run() -> None:
    env = {**ALL, "OPENAI_API_KEY": EnvKey("", ("is empty",))}
    del env["GROQ_API_KEY"]
    lines, ok = run(env, answering(200), dry_run=False)
    assert not ok
    assert "OpenAI    OPENAI_API_KEY is empty" in lines
    assert "Groq      no GROQ_API_KEY in .env" in lines


def test_key_4_exit_code_is_0_only_when_every_provider_is_ok(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_env(tmp_path, ALL)
    assert main([str(path)], answering(200)) == 0
    assert capsys.readouterr().out.count("OK (HTTP 200)") == 5
    assert main([str(path)], failing(401)) == 1
    assert "HTTP 401: key rejected" in capsys.readouterr().out
    assert (
        main(
            [str(write_env(tmp_path, {k: v for k, v in ALL.items() if k != "GROQ_API_KEY"}))],
            answering(200),
        )
        == 1
    )
    assert main([str(tmp_path / "missing.env")], answering(200)) == 1
    assert "missing.env" in capsys.readouterr().err


def test_key_4_a_dry_run_makes_no_request_and_exits_0_only_with_every_key_present(
    tmp_path: Path,
) -> None:
    def refusing(request: urllib.request.Request) -> AbstractContextManager[HasStatus]:
        raise AssertionError("a dry run must not make a request")

    assert main(["--dry-run", str(write_env(tmp_path, ALL))], refusing) == 0
    assert (
        main(["--dry-run", str(write_env(tmp_path, {"OPENAI_API_KEY": EnvKey(KEY, ())}))], refusing)
        == 1
    )

"""Acceptance tests for a dollar limit needing prices in validate and doctor (PLAN SET 5)."""

from pathlib import Path

from tests.support.terminal import CONFIG, configured

LIMITED = CONFIG + "[server]\ndaily_spend_limit_usd = 1.0\n"
PRICED = LIMITED + '[prices]\n"openai:gpt-test" = { input = 1.0, output = 2.0 }\n'
MESSAGE = "no price for openai:gpt-test while a spend limit is set"


def test_set_5_validate_with_a_limit_and_no_price_names_the_model_and_exits_1(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path, LIMITED)
    assert term.run("config", "validate") == 1
    assert MESSAGE in term.printed
    assert "[prices]" in term.printed


def test_set_5_doctor_with_a_limit_and_no_price_reports_the_same_message(tmp_path: Path) -> None:
    term = configured(tmp_path, LIMITED)
    assert term.run("doctor") == 1
    assert MESSAGE in term.printed


def test_set_5_with_the_limit_and_both_prices_both_commands_are_happy(tmp_path: Path) -> None:
    term = configured(tmp_path, PRICED)
    assert term.run("config", "validate") == 0
    assert term.run("doctor") == 0


def test_set_5_without_a_limit_a_model_with_no_price_is_fine(tmp_path: Path) -> None:
    term = configured(tmp_path)
    assert term.run("config", "validate") == 0
    assert term.run("doctor") == 0

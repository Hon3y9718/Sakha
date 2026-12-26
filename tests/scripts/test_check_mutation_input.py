"""Light tests for the mutation workflow input check (docs/PLAN.md, CIM 2)."""

import pytest

from scripts.check_mutation_input import main


@pytest.mark.parametrize(
    ("ref", "pattern"),
    [
        ("ci-mutation", "agentos.server.mcp.*"),
        ("feature/x_1.2", "agentos.core.gate.x\u01c1PermissionGate\u01c1decide*"),
        ("main", "agentos.core.x__assess*"),
    ],
)
def test_cim_2_good_input_passes(ref: str, pattern: str) -> None:
    assert main([ref, pattern]) == 0


@pytest.mark.parametrize(
    ("ref", "pattern"),
    [
        ("x; rm -rf ~", "agentos.*"),
        ("$(id)", "agentos.*"),
        ("-fsomething", "agentos.*"),
        ("a..b", "agentos.*"),
        ("", "agentos.*"),
        ("main", "agentos.*; curl evil"),
        ("main", "agentos.* $(id)"),
        ("main", "`id`"),
        ("main", "a\nb"),
        ("main", ""),
        ("main", "x" * 201),
    ],
)
def test_cim_2_unsafe_input_is_refused(
    ref: str, pattern: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([ref, pattern]) == 1
    assert capsys.readouterr().err


def test_cim_2_wrong_argument_count_is_refused() -> None:
    assert main(["main"]) == 2

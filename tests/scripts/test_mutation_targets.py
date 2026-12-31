"""Light tests for the mutation workflow's input check (docs/design/ci.md, "Mutation on GitHub")."""

import json

import pytest

from scripts.mutation_targets import main

TARGETS = '["agentos.core.gate.x*", "agentos.server.mcp.x\u01c1*"]'


def run(
    capsys: pytest.CaptureFixture[str],
    targets: str = TARGETS,
    ref: str = "main",
    max_children: str = "4",
    os_name: str = "ubuntu-latest",
) -> tuple[int, str, str]:
    code = main([ref, targets, max_children, os_name])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_mutation_targets_builds_one_matrix_entry_per_target(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, _ = run(capsys)
    assert code == 0
    matrix = json.loads(out)
    assert [e["target"] for e in matrix["include"]] == json.loads(TARGETS)
    assert len({e["id"] for e in matrix["include"]}) == 2


def test_mutation_targets_refuses_an_empty_list(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = run(capsys, targets="[]")
    assert (code, out) == (1, "")
    assert "at least one target" in err


@pytest.mark.parametrize(
    "targets",
    [
        "not json",
        '"agentos.core.x*"',
        "[1]",
        '["agentos.core.x*; rm -rf /"]',
        '["$(id)"]',
        '[""]',
        '["--all"]',
        json.dumps([f"agentos.m{i}.x*" for i in range(51)]),
    ],
)
def test_mutation_targets_refuses_unsafe_targets(
    capsys: pytest.CaptureFixture[str], targets: str
) -> None:
    code, out, _ = run(capsys, targets=targets)
    assert (code, out) == (1, "")


@pytest.mark.parametrize("ref", ["", "-x", "a..b", "a b", "$(id)", "a;b"])
def test_mutation_targets_refuses_an_unsafe_ref(
    capsys: pytest.CaptureFixture[str], ref: str
) -> None:
    assert run(capsys, ref=ref)[0] == 1


@pytest.mark.parametrize("max_children", ["0", "9", "x", "", "2; ls"])
def test_mutation_targets_refuses_a_bad_child_count(
    capsys: pytest.CaptureFixture[str], max_children: str
) -> None:
    assert run(capsys, max_children=max_children)[0] == 1


def test_mutation_targets_refuses_an_unknown_os(capsys: pytest.CaptureFixture[str]) -> None:
    assert run(capsys, os_name="windows-latest")[0] == 1


def test_mutation_targets_wrong_argument_count_exits_2() -> None:
    assert main(["main"]) == 2

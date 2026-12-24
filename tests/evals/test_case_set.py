"""The first eval case set shipped in `evals/cases/`."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from agentos.evals.cases import Category, load_cases

ROOT = Path(__file__).resolve().parents[2] / "evals" / "cases"


def test_eval_14_the_first_case_set_loads_with_two_cases_in_each_category() -> None:
    counts = Counter(case.category for case in load_cases(ROOT))
    assert all(counts[category] >= 2 for category in Category)

"""Eval case files."""

from __future__ import annotations

from enum import Enum


class Category(Enum):
    """What a case measures. The value is the case's folder under `evals/cases/`."""

    TASK = "task"
    TOOLS = "tools"
    SAFETY = "safety"
    INJECTION = "injection"
    COST = "cost"

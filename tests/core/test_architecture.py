"""Architecture tests: agentos.core stays at the bottom and does no I/O (PLAN.md, ARCH 1-2)."""

from pathlib import Path

import pytest

from tests.support.imports import io_violations, layering_violations

CORE = Path(__file__).resolve().parents[2] / "src" / "agentos" / "core"


def core_modules() -> list[tuple[str, str]]:
    """(dotted module name, source) for every file in agentos.core."""
    modules: list[tuple[str, str]] = []
    for path in sorted(CORE.rglob("*.py")):
        parts = path.relative_to(CORE.parent.parent).with_suffix("").parts
        modules.append((".".join(parts), path.read_text()))
    return modules


# The scanner must catch every way of breaking the rules, or the real checks prove nothing.


@pytest.mark.parametrize(
    "source",
    [
        "import agentos.store",
        "import agentos.models.anthropic",
        "import agentos.tools.shell as shell",
        "from agentos.tools import shell",
        "from agentos import cli",
        "from agentos.cli.main import run",
        "from ..store import AuditLog",
        "from .. import models",
        "from ..tools.files import read",
        "def late():\n    from agentos.store import sqlite",
    ],
)
def test_arch_1_scanner_catches_imports_of_higher_packages(source: str) -> None:
    assert layering_violations(source, "agentos.core.example") != []


@pytest.mark.parametrize(
    "source",
    [
        "import agentos",
        "import agentos.core.ids",
        "from agentos.core.ids import TaskId",
        "from agentos import core",
        "from . import ids",
        "from .ids import TaskId",
        "from .. import core",
        "from agentos.stored import x",  # a different package that starts with "store"
        "from agentos.clients import x",
        "import os\nimport logging",
    ],
)
def test_arch_1_scanner_allows_core_and_neighbouring_names(source: str) -> None:
    assert layering_violations(source, "agentos.core.example") == []


@pytest.mark.parametrize(
    "source",
    [
        "import socket",
        "import socket as s",
        "import ssl",
        "import urllib.request",
        "from urllib.parse import quote",
        "from http import client",
        "from http.client import HTTPSConnection",
        "import httpx",
        "from sqlite3 import connect",
        "import subprocess, os",
        "from shutil import copy",
        "import tempfile",
        "def f():\n    import socket",
        "open('notes.txt')",
        "with open(path) as handle:\n    pass",
        "__import__('socket')",
        "importlib.import_module('socket')",
        "from importlib import import_module\nimport_module('x')",
    ],
)
def test_arch_2_scanner_catches_io_imports_and_calls(source: str) -> None:
    assert io_violations(source, "agentos.core.example") != []


@pytest.mark.parametrize(
    "source",
    [
        "import os\nimport asyncio\nimport logging\nimport uuid",
        "from dataclasses import dataclass",
        "x = 'open'",
        "def open_task():\n    pass",
        "task.open_input()",
        "from agentos.core.ids import TaskId",
        "import httpx_like",
        "import urllib_helpers",
    ],
)
def test_arch_2_scanner_allows_pure_code(source: str) -> None:
    assert io_violations(source, "agentos.core.example") == []


def test_arch_2_scanner_names_what_it_found() -> None:
    found = io_violations("import socket\nopen('f')\nfrom http import client", "agentos.core.x")
    assert found == ["call open()", "import http", "import http.client", "import socket"]


# The real checks.


def test_arch_scans_the_real_core_files() -> None:
    names = {name for name, _ in core_modules()}
    assert {"agentos.core.ids", "agentos.core.task", "agentos.core.time"} <= names


def test_arch_1_core_imports_nothing_above_it() -> None:
    offenders = {
        name: found
        for name, source in core_modules()
        if (found := layering_violations(source, name))
    }
    assert offenders == {}


def test_arch_2_core_does_no_network_disk_or_process_io() -> None:
    offenders = {
        name: found for name, source in core_modules() if (found := io_violations(source, name))
    }
    assert offenders == {}

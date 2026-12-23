"""Architecture test: the voice package never reaches models, the store or the network (VOICE 5)."""

import ast
from pathlib import Path

VOICE = Path(__file__).resolve().parents[2] / "src" / "agentos" / "voice"
FORBIDDEN = (
    "agentos.models",
    "agentos.store",
    "httpx",
    "urllib",
    "http",
    "requests",
    "aiohttp",
    "socket",
    "ssl",
)


def imported(source: str) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def forbidden(names: set[str]) -> set[str]:
    return {n for n in names if any(n == f or n.startswith(f + ".") for f in FORBIDDEN)}


def test_voice_5_voice_package_imports_no_models_store_or_http() -> None:
    files = list(VOICE.glob("*.py"))
    assert files
    for path in files:
        assert forbidden(imported(path.read_text())) == set(), path.name


def test_voice_5_the_check_flags_each_kind_of_forbidden_import() -> None:
    source = (
        "import httpx\nfrom urllib.request import urlopen\nimport http.client\n"
        "from agentos.models import anthropic\nfrom agentos.store import audit\nimport socket\n"
        "import json\nfrom agentos.core import task\n"
    )
    assert forbidden(imported(source)) == {
        "httpx",
        "urllib.request",
        "urllib.request.urlopen",
        "http.client",
        "agentos.models",
        "agentos.models.anthropic",
        "agentos.store",
        "agentos.store.audit",
        "socket",
    }

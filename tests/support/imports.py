"""Static import and call scanner for the architecture tests (ARCH 1-2)."""

import ast

# Packages that agentos.core must never import (it sits below them).
FORBIDDEN_PACKAGES = (
    "agentos.store",
    "agentos.models",
    "agentos.tools",
    "agentos.cli",
)
# Network, disk and process modules agentos.core must never import.
FORBIDDEN_IO_MODULES = frozenset(
    {"socket", "ssl", "http", "urllib", "httpx", "sqlite3", "subprocess", "shutil", "tempfile"}
)
# Calls that import by name at runtime and so hide an import from the scanner.
DYNAMIC_IMPORTS = frozenset({"__import__", "import_module"})


def imported_names(source: str, module: str) -> list[str]:
    """Absolute dotted names a module imports, including `from x import y` as `x.y`.

    `module` is the dotted name of the file being scanned, so relative imports resolve.
    """
    package = module.split(".")[:-1]
    names: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - (node.level - 1)] if node.level else []
            target = ".".join([*base, *([node.module] if node.module else [])])
            names.append(target)
            names.extend(f"{target}.{alias.name}" for alias in node.names)
    return names


def _within(name: str, package: str) -> bool:
    return name == package or name.startswith(package + ".")


def layering_violations(source: str, module: str) -> list[str]:
    """Imports of the packages above core."""
    return sorted(
        {
            name
            for name in imported_names(source, module)
            if any(_within(name, package) for package in FORBIDDEN_PACKAGES)
        }
    )


def io_violations(source: str, module: str) -> list[str]:
    """Imports of network, disk or process modules, `open()` calls and dynamic imports."""
    found = {
        f"import {name}"
        for name in imported_names(source, module)
        if name.split(".")[0] in FORBIDDEN_IO_MODULES
    }
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        function = node.func
        called = (
            function.id
            if isinstance(function, ast.Name)
            else function.attr
            if isinstance(function, ast.Attribute)
            else None
        )
        if isinstance(function, ast.Name) and called == "open":
            found.add("call open()")
        if called in DYNAMIC_IMPORTS:
            found.add(f"call {called}()")
    return sorted(found)

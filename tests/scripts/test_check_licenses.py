"""Acceptance tests for the license checker (docs/PLAN.md, LIC 1-6)."""

import contextlib
import json
from importlib.metadata import version as installed_version
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from scripts.check_licenses import (
    Finding,
    LicenseError,
    Override,
    Package,
    check,
    collect_python,
    evaluate_expression,
    installed_metadata,
    license_from_metadata,
    load_overrides,
    main,
    read_npm_lock,
    read_uv_lock,
    run,
)

UV_LOCK = """\
version = 1
revision = 5

[[package]]
name = "agentos"
version = "0.1.0"
source = { editable = "." }

[package.dev-dependencies]
dev = [{ name = "pytest" }]

[[package]]
name = "httpx"
version = "0.28.1"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "pytest"
version = "9.2.0"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "colorama"
version = "0.4.6"
source = { registry = "https://pypi.org/simple" }
"""

NPM_LOCK = json.dumps(
    {
        "name": "srt-runner",
        "lockfileVersion": 3,
        "packages": {
            "": {"name": "srt-runner", "license": "PolyForm-Noncommercial-1.0.0"},
            "node_modules/zod": {"version": "3.25.0", "license": "MIT"},
            "node_modules/@scope/pkg": {"version": "1.2.3", "license": "(BSD-3-Clause OR GPL-2.0)"},
            "node_modules/mystery": {"version": "0.1.0"},
        },
    }
)


def metadata(
    expression: str | None = None, classifiers: tuple[str, ...] = (), free: str = ""
) -> str:
    lines = ["Metadata-Version: 2.4", "Name: foo", "Version: 1.0"]
    if expression is not None:
        lines.append(f"License-Expression: {expression}")
    if free:
        lines.append(f"License: {free}")
    lines.extend(f"Classifier: {c}" for c in classifiers)
    return "\n".join(lines) + "\n"


def pkg(license: str | None, name: str = "foo", version: str = "1.0") -> Package:
    return Package("python", name, version, license)


def override(
    name: str = "foo", version: str = "1.0", license: str = "MIT", reason: str = "checked LICENSE"
) -> Override:
    return Override("python", name, version, license, reason)


def messages(findings: list[Finding]) -> str:
    return "\n".join(f.message for f in findings)


# LIC 1


def test_lic_1_every_locked_python_package_is_checked_installed_or_not() -> None:
    seen: list[tuple[str, str]] = []

    def lookup(name: str, version: str) -> str | None:
        seen.append((name, version))
        return metadata("MIT") if name != "colorama" else None

    packages = collect_python(UV_LOCK, lookup)

    assert sorted(seen) == [
        ("colorama", "0.4.6"),
        ("httpx", "0.28.1"),
        ("pytest", "9.2.0"),
    ]
    assert {(p.name, p.license) for p in packages} == {
        ("colorama", None),
        ("httpx", "MIT"),
        ("pytest", "MIT"),
    }


def test_lic_1_locked_package_without_metadata_fails() -> None:
    findings = check([pkg(None, "colorama", "0.4.6")], [])
    assert len(findings) == 1
    assert "colorama" in findings[0].message
    assert "0.4.6" in findings[0].message


def test_lic_1_npm_lock_packages_are_all_read_except_the_root() -> None:
    packages = read_npm_lock(NPM_LOCK)
    assert {(p.ecosystem, p.name, p.version, p.license) for p in packages} == {
        ("npm", "zod", "3.25.0", "MIT"),
        ("npm", "@scope/pkg", "1.2.3", "(BSD-3-Clause OR GPL-2.0)"),
        ("npm", "mystery", "0.1.0", None),
    }


def test_lic_1_npm_package_without_a_license_fails() -> None:
    findings = check(read_npm_lock(NPM_LOCK), [])
    assert len(findings) == 1
    assert "mystery" in findings[0].message


def test_lic_1_run_checks_both_lock_files_and_the_overrides(tmp_path: Path) -> None:
    (tmp_path / "uv.lock").write_text(UV_LOCK)
    (tmp_path / "srt-runner").mkdir()
    (tmp_path / "srt-runner" / "package-lock.json").write_text(NPM_LOCK)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "license_overrides.toml").write_text(
        '[[override]]\nname = "colorama"\nversion = "0.4.6"\nlicense = "BSD-3-Clause"\n'
        'reason = "Windows-only; not installed on macOS or Linux"\n'
    )

    def lookup(name: str, version: str) -> str | None:
        return None if name == "colorama" else metadata("MIT")

    findings = run(tmp_path, lookup)

    assert len(findings) == 1
    assert "mystery" in findings[0].message


def test_lic_1_run_works_without_the_npm_lock_or_overrides(tmp_path: Path) -> None:
    (tmp_path / "uv.lock").write_text(UV_LOCK)
    assert run(tmp_path, lambda name, version: metadata("MIT")) == []


def test_lic_1_installed_metadata_matches_name_and_version() -> None:
    text = installed_metadata("pytest", installed_version("pytest"))
    assert text is not None
    assert "Name: pytest" in text
    assert installed_metadata("pytest", "0.0.0") is None
    assert installed_metadata("no-such-package-xyz", "1.0") is None


# LIC 2


def test_lic_2_license_expression_is_read_first() -> None:
    text = metadata("MIT", ("License :: OSI Approved :: Apache Software License",), free="GPL")
    assert license_from_metadata(text) == "MIT"


def test_lic_2_falls_back_to_the_license_classifier() -> None:
    text = metadata(None, ("License :: OSI Approved :: MIT License",))
    assert license_from_metadata(text) == "MIT"


def test_lic_2_classifiers_that_name_one_license_are_mapped() -> None:
    cases = {
        "License :: OSI Approved :: Apache Software License": "Apache-2.0",
        "License :: OSI Approved :: ISC License (ISCL)": "ISC",
        "License :: OSI Approved :: Python Software Foundation License": "PSF-2.0",
        "License :: OSI Approved :: Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    }
    for classifier, expected in cases.items():
        assert license_from_metadata(metadata(None, (classifier,))) == expected


def test_lic_2_several_license_classifiers_must_all_be_allowed() -> None:
    text = metadata(
        None,
        (
            "License :: OSI Approved :: MIT License",
            "License :: OSI Approved :: Apache Software License",
        ),
    )
    expression = license_from_metadata(text)
    assert expression is not None
    assert evaluate_expression(expression)
    assert not evaluate_expression(expression, frozenset({"MIT"}))


@pytest.mark.parametrize(
    "text",
    [
        metadata(),  # neither expression nor classifier
        metadata(None, (), free="MIT"),  # free-text License field alone is ambiguous
        metadata(None, ("License :: OSI Approved :: BSD License",)),  # which BSD?
        metadata(None, ("License :: OSI Approved",)),  # names no license
        metadata(None, ("License :: Other/Proprietary License",)),
        metadata(None, ("License :: OSI Approved :: MIT License", "License :: OSI Approved")),
        metadata("  "),  # blank expression
    ],
)
def test_lic_2_ambiguous_or_missing_license_is_none_and_fails(text: str) -> None:
    assert license_from_metadata(text) is None
    assert len(check([pkg(license_from_metadata(text))], [])) == 1


# LIC 3


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("MIT", True),
        ("GPL-3.0-only", False),
        ("MIT OR GPL-3.0-only", True),
        ("GPL-3.0-only OR MIT", True),
        ("MIT AND GPL-3.0-only", False),
        ("MIT AND ISC", True),
        ("(MIT OR GPL-2.0-only) AND BSD-3-Clause", True),
        ("(GPL-2.0-only OR GPL-3.0-only) AND MIT", False),
        ("MIT AND (GPL-3.0-only OR ISC)", True),
        ("GPL-3.0-only OR MIT AND ISC", True),  # AND binds tighter than OR
        ("MIT OR GPL-3.0-only AND ISC", True),
        ("GPL-3.0-only AND MIT OR GPL-2.0-only", False),
        ("(BSD-3-Clause OR GPL-2.0-only)", True),
        ("Apache-2.0 WITH LLVM-exception", True),
        ("Apache-2.0 WITH Bogus-exception", False),
        ("GPL-2.0-only WITH Classpath-exception-2.0", False),
        ("GPL-2.0-only WITH LLVM-exception", False),
        ("mit", True),  # SPDX ids are case-insensitive
        ("MIT+", False),  # an unlisted id, not the listed one
    ],
)
def test_lic_3_spdx_expressions(expression: str, expected: bool) -> None:
    assert evaluate_expression(expression) is expected


@pytest.mark.parametrize(
    "expression",
    [
        "",
        "  ",
        "MIT OR",
        "OR MIT",
        "(MIT",
        "MIT)",
        "MIT MIT",
        "MIT AND AND ISC",
        "MIT or ISC",
        "()",
    ],
)
def test_lic_3_malformed_expressions_raise_and_fail_the_check(expression: str) -> None:
    with pytest.raises(LicenseError):
        evaluate_expression(expression)
    findings = check([pkg(expression)], [])
    assert len(findings) == 1


type Tree = str | tuple[str, Tree, Tree]

LEAVES = ["MIT", "ISC", "Apache-2.0", "GPL-3.0-only", "AGPL-3.0-only", "SSPL-1.0"]


def render(tree: Tree) -> str:
    if isinstance(tree, str):
        return tree
    op, left, right = tree
    return f"({render(left)} {op} {render(right)})"


def truth(tree: Tree) -> bool:
    if isinstance(tree, str):
        return tree in {"MIT", "ISC", "Apache-2.0"}
    op, left, right = tree
    return (truth(left) and truth(right)) if op == "AND" else (truth(left) or truth(right))


trees: st.SearchStrategy[Tree] = st.recursive(
    st.sampled_from(LEAVES),
    lambda inner: st.tuples(st.sampled_from(["AND", "OR"]), inner, inner),
    max_leaves=8,
)


@given(trees)
def test_lic_3_any_nesting_of_and_or_matches_boolean_logic(tree: Tree) -> None:
    assert evaluate_expression(render(tree)) is truth(tree)


@given(st.text())
def test_lic_3_any_text_gives_a_bool_or_a_license_error(text: str) -> None:
    with contextlib.suppress(LicenseError):
        assert isinstance(evaluate_expression(text), bool)


# LIC 4


RULE_13 = [
    "MIT",
    "Apache-2.0",
    "Apache-2.0 WITH LLVM-exception",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "ISC",
    "Zlib",
    "Unicode-3.0",
    "PSF-2.0",
    "Unlicense",
    "CC0-1.0",
    "MPL-2.0",
]


@pytest.mark.parametrize("license", RULE_13)
def test_lic_4_every_license_on_the_allowlist_passes(license: str) -> None:
    assert check([pkg(license)], []) == []


@pytest.mark.parametrize(
    "license",
    [
        "GPL-2.0-only",
        "GPL-3.0-or-later",
        "LGPL-2.1-only",
        "AGPL-3.0-only",
        "SSPL-1.0",
        "BSD-4-Clause",
        "LicenseRef-Proprietary",
        "Proprietary",
    ],
)
def test_lic_4_other_licenses_fail_and_name_package_version_and_license(license: str) -> None:
    findings = check([pkg(license, "badpkg", "2.3.4")], [])
    assert len(findings) == 1
    text = findings[0].message
    assert "badpkg" in text
    assert "2.3.4" in text
    assert license in text


def test_lic_4_one_finding_per_failing_package() -> None:
    packages = [pkg("MIT", "a"), pkg("GPL-3.0-only", "b"), pkg(None, "c"), pkg("ISC", "d")]
    findings = check(packages, [])
    assert len(findings) == 2
    assert "b" in findings[0].message
    assert "c" in findings[1].message


# LIC 5


def test_lic_5_override_supplies_the_license_for_the_exact_version() -> None:
    assert check([pkg(None)], [override(license="Apache-2.0")]) == []


def test_lic_5_override_does_not_apply_to_another_version() -> None:
    findings = check([pkg(None, version="1.1")], [override(version="1.0")])
    text = messages(findings)
    assert len(findings) == 2
    assert "foo" in text
    assert "1.1" in text
    assert "stale" in text


def test_lic_5_override_does_not_apply_to_another_package() -> None:
    findings = check([pkg(None, name="bar")], [override(name="foo")])
    assert len(findings) == 2


def test_lic_5_override_license_must_itself_be_allowed() -> None:
    findings = check([pkg(None)], [override(license="GPL-3.0-only")])
    assert len(findings) == 1
    assert "GPL-3.0-only" in findings[0].message


def test_lic_5_override_replaces_a_disallowed_license_only_when_reviewed() -> None:
    assert check([pkg("GPL-3.0-only")], [override(license="MIT")]) == []


def test_lic_5_override_for_a_version_not_in_the_lock_is_stale_and_fails() -> None:
    findings = check([pkg("MIT", "foo", "2.0")], [override(version="1.0")])
    assert len(findings) == 1
    assert "stale" in findings[0].message
    assert "foo" in findings[0].message
    assert "1.0" in findings[0].message


def test_lic_5_python_names_match_after_normalization() -> None:
    assert (
        check([pkg(None, "Typing_Extensions", "4.16.0")], [override("typing-extensions", "4.16.0")])
        == []
    )


def test_lic_5_npm_overrides_do_not_cross_ecosystems() -> None:
    npm = Package("npm", "foo", "1.0", None)
    findings = check([npm], [override()])
    assert len(findings) == 2
    assert check([npm], [Override("npm", "foo", "1.0", "MIT", "read the LICENSE file")]) == []


def test_lic_5_load_overrides_reads_all_fields() -> None:
    text = (
        '[[override]]\nname = "coverage"\nversion = "7.18.0"\nlicense = "Apache-2.0"\n'
        'reason = "License field says Apache-2.0"\n\n'
        '[[override]]\necosystem = "npm"\nname = "zod"\nversion = "3.25.0"\nlicense = "MIT"\n'
        'reason = "package.json says MIT"\n'
    )
    assert load_overrides(text) == [
        Override("python", "coverage", "7.18.0", "Apache-2.0", "License field says Apache-2.0"),
        Override("npm", "zod", "3.25.0", "MIT", "package.json says MIT"),
    ]


def test_lic_5_empty_file_means_no_overrides() -> None:
    assert load_overrides("") == []


@pytest.mark.parametrize(
    "entry",
    [
        'version = "1.0"\nlicense = "MIT"\nreason = "r"',  # no name
        'name = "foo"\nlicense = "MIT"\nreason = "r"',  # no exact version
        'name = "foo"\nversion = "1.0"\nreason = "r"',  # no license
        'name = "foo"\nversion = "1.0"\nlicense = "MIT"',  # no reason
        'name = "foo"\nversion = "1.0"\nlicense = "MIT"\nreason = "  "',  # blank reason
        'name = "foo"\nversion = ">=1.0"\nlicense = "MIT"\nreason = "r"',  # not an exact version
        'name = "foo"\nversion = "1.0"\nlicense = "MIT"\nreason = "r"\necosystem = "cargo"',
        'name = "foo"\nversion = "1.0"\nlicense = "MIT"\nreason = "r"\nextra = 1',  # unknown key
    ],
)
def test_lic_5_incomplete_override_entries_are_rejected(entry: str) -> None:
    with pytest.raises(LicenseError):
        load_overrides(f"[[override]]\n{entry}\n")


def test_lic_5_two_overrides_for_the_same_package_version_are_rejected() -> None:
    entry = '[[override]]\nname = "foo"\nversion = "1.0"\nlicense = "MIT"\nreason = "r"\n'
    with pytest.raises(LicenseError):
        load_overrides(entry + "\n" + entry)


# LIC 6


def test_lic_6_the_project_itself_is_not_checked() -> None:
    names = [name for name, _ in read_uv_lock(UV_LOCK)]
    assert "agentos" not in names
    assert names == ["httpx", "pytest", "colorama"]


def test_lic_6_project_license_is_not_a_finding(tmp_path: Path) -> None:
    (tmp_path / "uv.lock").write_text(UV_LOCK)
    (tmp_path / "srt-runner").mkdir()
    (tmp_path / "srt-runner" / "package-lock.json").write_text(
        json.dumps(
            {"lockfileVersion": 3, "packages": {"": {"license": "PolyForm-Noncommercial-1.0.0"}}}
        )
    )
    assert run(tmp_path, lambda name, version: metadata("MIT")) == []


# command line


def test_lic_command_exit_code_and_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "uv.lock").write_text(UV_LOCK)

    clean = main(["--root", str(tmp_path)], lambda name, version: metadata("MIT"))
    assert clean == 0

    def lookup(name: str, version: str) -> str | None:
        return metadata("GPL-3.0-only") if name == "httpx" else metadata("MIT")

    failed = main(["--root", str(tmp_path)], lookup)
    captured = capsys.readouterr()
    assert failed == 1
    assert "httpx" in captured.err
    assert "0.28.1" in captured.err
    assert "GPL-3.0-only" in captured.err

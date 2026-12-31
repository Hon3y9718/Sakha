"""Acceptance tests for the license checker (docs/PLAN.md, LIC 1-6)."""

import contextlib
import hashlib
import json
from importlib.metadata import version as installed_version
from pathlib import Path
from typing import cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

from scripts.check_licenses import (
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


def npm_lock(packages: dict[str, dict[str, object]]) -> str:
    return json.dumps({"lockfileVersion": 3, "packages": {"": {}, **packages}})


NPM_LOCK = npm_lock(
    {
        "node_modules/zod": {"version": "3.25.0", "license": "MIT"},
        "node_modules/@scope/pkg": {"version": "1.2.3", "license": "(BSD-3-Clause OR GPL-2.0)"},
        "node_modules/mystery": {"version": "0.1.0"},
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


def pkg(spdx: str | None, name: str = "foo", version: str = "1.0") -> Package:
    return Package("python", name, version, spdx)


def override(
    name: str = "foo", version: str = "1.0", spdx: str = "MIT", reason: str = "checked LICENSE"
) -> Override:
    return Override("python", name, version, spdx, reason)


# LIC 1


def test_lic_1_every_locked_python_package_is_checked_installed_or_not() -> None:
    seen: list[tuple[str, str]] = []

    def lookup(name: str, version: str) -> str | None:
        seen.append((name, version))
        return metadata("MIT") if name != "colorama" else None

    packages = collect_python(UV_LOCK, lookup)

    assert sorted(seen) == [("colorama", "0.4.6"), ("httpx", "0.28.1"), ("pytest", "9.2.0")]
    assert {(p.name, p.license) for p in packages} == {
        ("colorama", None),
        ("httpx", "MIT"),
        ("pytest", "MIT"),
    }


def test_lic_1_a_package_without_a_license_fails_and_is_named() -> None:
    (finding,) = check([pkg(None, "colorama", "0.4.6")], [])
    assert "colorama" in finding
    assert "0.4.6" in finding


def test_lic_1_a_failing_package_does_not_stop_the_check_of_later_packages() -> None:
    missing_first = check([pkg(None, "a"), pkg("GPL-3.0-only", "b")], [])
    unreadable_first = check([pkg("MIT OR", "a"), pkg("GPL-3.0-only", "b")], [])
    assert len(missing_first) == len(unreadable_first) == 2
    assert "b" in missing_first[1]
    assert "b" in unreadable_first[1]


def test_lic_1_npm_lock_packages_are_all_read_except_the_root() -> None:
    packages = read_npm_lock(NPM_LOCK)
    assert {(p.ecosystem, p.name, p.version, p.license) for p in packages} == {
        ("npm", "zod", "3.25.0", "MIT"),
        ("npm", "@scope/pkg", "1.2.3", "(BSD-3-Clause OR GPL-2.0)"),
        ("npm", "mystery", "0.1.0", None),
    }


def test_lic_1_nested_npm_packages_are_named_by_their_own_folder() -> None:
    lock = npm_lock(
        {
            "node_modules/a": {"version": "1.0.0", "license": "MIT"},
            "node_modules/a/node_modules/b": {"version": "2.0.0", "license": "MIT"},
            "node_modules/@s/c/node_modules/@t/d": {"version": "3.0.0", "license": "MIT"},
        }
    )
    assert [p.name for p in read_npm_lock(lock)] == ["a", "b", "@t/d"]


@pytest.mark.parametrize("value", ["", "   ", {"type": "MIT"}, ["MIT"], 7])
def test_lic_1_npm_license_that_is_not_a_plain_string_counts_as_missing(value: object) -> None:
    packages = read_npm_lock(npm_lock({"node_modules/x": {"version": "1.0.0", "license": value}}))
    assert packages == [Package("npm", "x", "1.0.0", None)]
    assert len(check(packages, [])) == 1


def test_lic_1_npm_link_entries_are_skipped_and_entries_without_a_version_are_errors() -> None:
    assert read_npm_lock(npm_lock({"node_modules/x": {"link": True, "resolved": "../x"}})) == []
    with pytest.raises(LicenseError):
        read_npm_lock(npm_lock({"node_modules/x": {"license": "MIT"}}))


@pytest.mark.parametrize(
    "text", ["not json", "[]", json.dumps({"lockfileVersion": 1, "dependencies": {}})]
)
def test_lic_1_an_unreadable_npm_lock_is_an_error(text: str) -> None:
    with pytest.raises(LicenseError):
        read_npm_lock(text)


@pytest.mark.parametrize(
    "entry",
    ['name = "x"', 'version = "1.0"', "name = 3\nversion = '1.0'", "name = 'x'\nversion = 1"],
)
def test_lic_1_a_uv_lock_entry_without_a_name_or_version_is_an_error(entry: str) -> None:
    with pytest.raises(LicenseError):
        read_uv_lock(f"[[package]]\n{entry}\n")
    with pytest.raises(LicenseError):
        read_uv_lock("[[package")


def test_lic_1_empty_metadata_means_no_license() -> None:
    lock = '[[package]]\nname = "x"\nversion = "1.0"\nsource = { registry = "r" }\n'
    assert collect_python(lock, lambda name, version: "") == [pkg(None, "x", "1.0")]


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

    (finding,) = run(tmp_path, lookup)
    assert "mystery" in finding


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


def test_lic_2_classifiers_that_name_one_license_are_mapped() -> None:
    cases = {
        "License :: OSI Approved :: MIT License": "MIT",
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
        ("GPL-3.0-only OR MIT AND ISC", True),  # AND binds tighter than OR
        ("GPL-3.0-only AND MIT OR GPL-2.0-only", False),
        ("(GPL-2.0-only OR GPL-3.0-only) AND MIT", False),
        ("Apache-2.0 WITH LLVM-exception", True),
        ("Apache-2.0 WITH Bogus-exception", False),
        ("GPL-2.0-only WITH LLVM-exception", False),
        ("mit", True),  # SPDX ids are case-insensitive
        ("MIT+", False),  # an unlisted id, not the listed one
    ],
)
def test_lic_3_spdx_precedence_exceptions_and_case(expression: str, expected: bool) -> None:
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
        "()",
        "MIT MIT",
        "MIT or ISC",
        "MIT AND AND",
        "MIT OR OR",
        "MIT WITH AND",
        "MIT WITH",
        "MIT WITH (ISC)",
        "AND",
        "OR",
        "WITH",
    ],
)
def test_lic_3_malformed_expressions_raise_and_fail_the_check(expression: str) -> None:
    with pytest.raises(LicenseError):
        evaluate_expression(expression)
    assert len(check([pkg(expression)], [])) == 1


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


def test_lic_3_expressions_are_checked_against_the_given_allowlist() -> None:
    assert evaluate_expression("ISC", frozenset({"ISC"}))
    assert not evaluate_expression("MIT", frozenset({"ISC"}))
    assert check([pkg("MIT")], [], frozenset({"ISC"})) != []
    assert check([pkg("ISC")], [], frozenset({"ISC"})) == []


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


def test_lic_4_every_license_on_the_allowlist_passes() -> None:
    assert check([pkg(spdx, f"p{i}") for i, spdx in enumerate(RULE_13)], []) == []


def test_lic_4_blue_oak_and_zero_clause_bsd_pass_as_the_owner_approved() -> None:
    assert check([pkg("BlueOak-1.0.0", "a"), pkg("0BSD", "b")], []) == []


@pytest.mark.parametrize(
    "spdx",
    ["GPL-2.0-only", "LGPL-2.1-only", "AGPL-3.0-only", "SSPL-1.0", "BSD-4-Clause", "Proprietary"],
)
def test_lic_4_other_licenses_fail_and_name_package_version_and_license(spdx: str) -> None:
    (finding,) = check([pkg(spdx, "badpkg", "2.3.4")], [])
    assert "badpkg" in finding
    assert "2.3.4" in finding
    assert spdx in finding


def test_lic_4_an_unreadable_expression_finding_names_the_package_and_the_expression() -> None:
    (finding,) = check([pkg("MIT OR", "badpkg", "9.9")], [])
    assert "badpkg" in finding
    assert "9.9" in finding
    assert "MIT OR" in finding


# LIC 5


def test_lic_5_an_override_supplies_the_license_for_the_exact_version_only() -> None:
    assert check([pkg(None)], [override(spdx="Apache-2.0")]) == []
    other_version = check([pkg(None, version="1.1")], [override(version="1.0")])
    assert len(other_version) == 2
    assert "1.1" in other_version[0]
    assert "stale" in other_version[1]
    assert len(check([pkg(None, name="bar")], [override(name="foo")])) == 2


def test_lic_5_an_override_replaces_the_license_but_must_itself_be_allowed() -> None:
    assert check([pkg("GPL-3.0-only")], [override(spdx="MIT")]) == []
    (rejected,) = check([pkg(None)], [override(spdx="GPL-3.0-only")])
    assert "GPL-3.0-only" in rejected
    assert "override" in rejected
    (unreadable,) = check([pkg(None)], [override(spdx="MIT OR")])
    assert "override" in unreadable


def test_lic_5_an_override_for_a_version_not_in_the_lock_is_stale_and_fails() -> None:
    (finding,) = check([pkg("MIT", "foo", "2.0")], [override(version="1.0")])
    assert "stale" in finding
    assert "foo" in finding
    assert "1.0" in finding


def test_lic_5_python_names_match_after_normalization() -> None:
    assert (
        check([pkg(None, "Typing_Extensions", "4.16.0")], [override("typing-extensions", "4.16.0")])
        == []
    )


def test_lic_5_overrides_do_not_cross_ecosystems() -> None:
    npm = Package("npm", "foo", "1.0", None)
    assert len(check([npm], [override()])) == 2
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


def test_lic_5_each_package_version_has_at_most_one_override() -> None:
    def entry(version: str, ecosystem: str = "python") -> str:
        return (
            f'[[override]]\necosystem = "{ecosystem}"\nname = "foo"\nversion = "{version}"\n'
            'license = "MIT"\nreason = "r"\n'
        )

    assert len(load_overrides(entry("1.0") + entry("2.0") + entry("1.0", "npm"))) == 3
    with pytest.raises(LicenseError):
        load_overrides(entry("1.0") + entry("1.0"))
    for text in ('extra = 1\n[[override]]\nname = "x"', "[[override"):
        with pytest.raises(LicenseError):
            load_overrides(text)


# LIC 6


def test_lic_6_the_project_itself_is_not_checked() -> None:
    assert [name for name, _ in read_uv_lock(UV_LOCK)] == ["httpx", "pytest", "colorama"]
    virtual = (
        '[[package]]\nname = "me"\nversion = "0.1.0"\nsource = { virtual = "." }\n\n'
        '[[package]]\nname = "x"\nversion = "1.0"\nsource = { editable = "../x" }\n'
    )
    assert read_uv_lock(virtual) == [("x", "1.0")]


def test_lic_6_the_project_license_is_not_a_finding(tmp_path: Path) -> None:
    (tmp_path / "uv.lock").write_text(UV_LOCK)
    (tmp_path / "srt-runner").mkdir()
    (tmp_path / "srt-runner" / "package-lock.json").write_text(
        json.dumps(
            {"lockfileVersion": 3, "packages": {"": {"license": "PolyForm-Noncommercial-1.0.0"}}}
        )
    )
    assert run(tmp_path, lambda name, version: metadata("MIT")) == []


# command line


def test_lic_the_command_reports_findings_and_sets_the_exit_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "uv.lock").write_text(UV_LOCK)
    assert main(["--root", str(tmp_path)], lambda name, version: metadata("MIT")) == 0
    assert "licenses ok" in capsys.readouterr().out

    def lookup(name: str, version: str) -> str | None:
        return metadata("GPL-3.0-only") if name == "httpx" else metadata("MIT")

    assert main(["--root", str(tmp_path)], lookup) == 1
    err = capsys.readouterr().err
    assert "httpx" in err
    assert "0.28.1" in err
    assert "GPL-3.0-only" in err


def test_lic_the_command_fails_with_a_reason_when_the_project_cannot_be_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--root", str(tmp_path)], lambda name, version: None) == 1
    assert "uv.lock" in capsys.readouterr().err


def test_lic_4_mit_0_is_allowed_by_the_owners_decision_of_2026_12_22() -> None:
    assert check([pkg("MIT-0", "cffi")], []) == []
    assert check([pkg("MIT-0 OR GPL-2.0-only", "x")], []) == []


# vendored files (web fonts and script copied into static/vendor)

VENDOR = "src/agentos/web/static/vendor"
VENDORED = "src/agentos/web/vendored.toml"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def vendored_project(
    root: Path,
    *,
    files: dict[str, bytes] | None = None,
    entries: list[dict[str, object]] | None = None,
    spdx: str = "MIT",
    license_file: str = "LICENSE.md",
) -> None:
    """A project with a vendor folder and its list; by default one MIT script and its license."""
    files = files if files is not None else {"lib.js": b"code", "LICENSE.md": b"text"}
    (root / VENDOR).mkdir(parents=True)
    for name, data in files.items():
        (root / VENDOR / name).write_bytes(data)
    if entries is None:
        entries = [
            {
                "name": "lib",
                "version": "1.0.0",
                "license": spdx,
                "license_file": license_file,
                "files": [{"path": n, "sha256": sha(d)} for n, d in files.items()],
            }
        ]
    lines: list[str] = []
    for entry in entries:
        lines += [
            "[[package]]",
            f'name = "{entry["name"]}"',
            f'version = "{entry["version"]}"',
            f'license = "{entry["license"]}"',
            f'license_file = "{entry["license_file"]}"',
        ]
        for item in cast("list[dict[str, str]]", entry["files"]):
            lines += [
                "[[package.file]]",
                f'path = "{item["path"]}"',
                f'sha256 = "{item["sha256"]}"',
            ]
    (root / "src/agentos/web").mkdir(parents=True, exist_ok=True)
    (root / VENDORED).write_text("\n".join(lines))


def vendor_findings(root: Path) -> list[str]:
    (root / "uv.lock").write_text(UV_LOCK)
    return run(root, lambda name, version: metadata("MIT"))


def test_lic_7_listed_vendored_files_with_an_allowed_license_and_matching_hash_pass(
    tmp_path: Path,
) -> None:
    vendored_project(tmp_path)
    assert vendor_findings(tmp_path) == []


def test_lic_7_a_vendored_file_changed_after_it_was_listed_fails_and_is_named(
    tmp_path: Path,
) -> None:
    vendored_project(tmp_path)
    (tmp_path / VENDOR / "lib.js").write_bytes(b"tampered")
    findings = vendor_findings(tmp_path)
    assert len(findings) == 1
    assert "lib.js" in findings[0]
    assert "changed" in findings[0]


def test_lic_7_a_listed_file_that_is_missing_fails(tmp_path: Path) -> None:
    vendored_project(tmp_path)
    (tmp_path / VENDOR / "lib.js").unlink()
    findings = vendor_findings(tmp_path)
    assert len(findings) == 1
    assert "lib.js" in findings[0]
    assert "missing" in findings[0]


def test_lic_7_a_file_in_the_vendor_folder_that_is_not_listed_fails(tmp_path: Path) -> None:
    vendored_project(tmp_path)
    (tmp_path / VENDOR / "sub").mkdir()
    (tmp_path / VENDOR / "sub" / "extra.js").write_bytes(b"x")
    findings = vendor_findings(tmp_path)
    assert len(findings) == 1
    assert "sub/extra.js" in findings[0]
    assert "not listed" in findings[0]


def test_lic_7_a_vendor_folder_without_a_list_fails(tmp_path: Path) -> None:
    vendored_project(tmp_path)
    (tmp_path / VENDORED).unlink()
    findings = vendor_findings(tmp_path)
    assert any("lib.js" in f and "not listed" in f for f in findings)


def test_lic_7_an_empty_list_means_every_vendored_file_is_unlisted(tmp_path: Path) -> None:
    vendored_project(tmp_path)
    (tmp_path / VENDORED).write_text("")
    assert len(vendor_findings(tmp_path)) == 2


def test_lic_7_a_license_not_on_the_allowlist_fails_and_names_package_and_license(
    tmp_path: Path,
) -> None:
    vendored_project(tmp_path, spdx="GPL-3.0-only")
    findings = vendor_findings(tmp_path)
    assert len(findings) == 1
    assert "lib" in findings[0]
    assert "1.0.0" in findings[0]
    assert "GPL-3.0-only" in findings[0]


def test_lic_7_ofl_is_allowed_for_font_files_only(tmp_path: Path) -> None:
    fonts = {"f.woff2": b"font", "OFL.txt": b"text"}
    vendored_project(tmp_path / "fonts", files=fonts, spdx="OFL-1.1", license_file="OFL.txt")
    assert vendor_findings(tmp_path / "fonts") == []
    script = {"lib.js": b"code", "LICENSE.md": b"text"}
    vendored_project(tmp_path / "script", files=script, spdx="OFL-1.1")
    findings = vendor_findings(tmp_path / "script")
    assert len(findings) == 1
    assert "OFL-1.1" in findings[0]
    assert "lib.js" in findings[0]


def test_lic_7_ofl_does_not_widen_the_allowlist_for_other_licenses(tmp_path: Path) -> None:
    vendored_project(
        tmp_path,
        files={"f.woff2": b"font", "OFL.txt": b"t"},
        spdx="OFL-1.1 AND GPL-3.0-only",
        license_file="OFL.txt",
    )
    assert len(vendor_findings(tmp_path)) == 1


def test_lic_7_the_license_file_must_be_one_of_the_listed_files(tmp_path: Path) -> None:
    vendored_project(
        tmp_path,
        entries=[
            {
                "name": "lib",
                "version": "1",
                "license": "MIT",
                "license_file": "NOPE.md",
                "files": [{"path": "lib.js", "sha256": sha(b"code")}],
            }
        ],
        files={"lib.js": b"code"},
    )
    findings = vendor_findings(tmp_path)
    assert any("NOPE.md" in f for f in findings)


@pytest.mark.parametrize(
    "text",
    [
        "not toml [",
        "[[package]]\nname = 'a'\n",
        "[[package]]\nname = 'a'\nversion = '1'\nlicense = 'MIT'\nlicense_file = 'L'\n",
        "[extra]\nx = 1\n",
    ],
)
def test_lic_7_an_unreadable_vendored_list_is_an_error(tmp_path: Path, text: str) -> None:
    vendored_project(tmp_path)
    (tmp_path / VENDORED).write_text(text)
    with pytest.raises(LicenseError):
        vendor_findings(tmp_path)


def test_lic_1_run_also_checks_the_documentation_site_lock_file(tmp_path: Path) -> None:
    (tmp_path / "uv.lock").write_text(UV_LOCK)
    (tmp_path / "docs-site").mkdir()
    (tmp_path / "docs-site" / "package-lock.json").write_text(NPM_LOCK)
    (finding,) = run(tmp_path, lambda name, version: metadata("MIT"))
    assert "mystery" in finding

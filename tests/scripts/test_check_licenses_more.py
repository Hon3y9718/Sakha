"""Mutation-driven additions to the license checker tests (docs/PLAN.md, LIC 1-5)."""

import json
from pathlib import Path

import pytest

from scripts.check_licenses import (
    LicenseError,
    Override,
    Package,
    check,
    collect_python,
    evaluate_expression,
    load_overrides,
    main,
    read_npm_lock,
    read_uv_lock,
)


def pkg(license: str | None, name: str = "foo", version: str = "1.0") -> Package:
    return Package("python", name, version, license)


def npm_lock(packages: dict[str, dict[str, object]]) -> str:
    return json.dumps({"lockfileVersion": 3, "packages": {"": {}, **packages}})


# LIC 1


def test_lic_1_a_failing_package_does_not_stop_the_check_of_later_packages() -> None:
    missing_first = check([pkg(None, "a"), pkg("GPL-3.0-only", "b")], [])
    unreadable_first = check([pkg("MIT OR", "a"), pkg("GPL-3.0-only", "b")], [])
    assert len(missing_first) == 2
    assert len(unreadable_first) == 2
    assert "b" in missing_first[1].message
    assert "b" in unreadable_first[1].message


def test_lic_1_nested_npm_packages_are_named_by_their_own_folder() -> None:
    lock = npm_lock(
        {
            "node_modules/a": {"version": "1.0.0", "license": "MIT"},
            "node_modules/a/node_modules/b": {"version": "2.0.0", "license": "MIT"},
            "node_modules/@s/c/node_modules/@t/d": {"version": "3.0.0", "license": "MIT"},
        }
    )
    assert [p.name for p in read_npm_lock(lock)] == ["a", "b", "@t/d"]


@pytest.mark.parametrize("license", ["", "   ", {"type": "MIT"}, ["MIT"], 7])
def test_lic_1_npm_license_that_is_not_a_plain_string_counts_as_missing(license: object) -> None:
    packages = read_npm_lock(npm_lock({"node_modules/x": {"version": "1.0.0", "license": license}}))
    assert packages == [Package("npm", "x", "1.0.0", None)]
    assert len(check(packages, [])) == 1


def test_lic_1_npm_lock_entry_without_a_version_is_an_error() -> None:
    with pytest.raises(LicenseError):
        read_npm_lock(npm_lock({"node_modules/x": {"license": "MIT"}}))


def test_lic_1_npm_link_entries_are_skipped() -> None:
    lock = npm_lock({"node_modules/x": {"link": True, "resolved": "../x"}})
    assert read_npm_lock(lock) == []


def test_lic_1_npm_lock_that_is_not_json_or_has_no_packages_table_is_an_error() -> None:
    for text in ("not json", "[]", json.dumps({"lockfileVersion": 1, "dependencies": {}})):
        with pytest.raises(LicenseError):
            read_npm_lock(text)


@pytest.mark.parametrize(
    "entry",
    ['name = "x"', 'version = "1.0"', "name = 3\nversion = '1.0'", "name = 'x'\nversion = 1"],
)
def test_lic_1_uv_lock_entry_missing_a_name_or_version_is_an_error(entry: str) -> None:
    with pytest.raises(LicenseError):
        read_uv_lock(f"[[package]]\n{entry}\n")


def test_lic_1_uv_lock_that_is_not_toml_is_an_error() -> None:
    with pytest.raises(LicenseError):
        read_uv_lock("[[package")


def test_lic_1_empty_metadata_means_no_license() -> None:
    lock = '[[package]]\nname = "x"\nversion = "1.0"\nsource = { registry = "r" }\n'
    assert collect_python(lock, lambda name, version: "") == [pkg(None, "x", "1.0")]


def test_lic_1_virtual_project_root_is_not_checked() -> None:
    lock = (
        '[[package]]\nname = "me"\nversion = "0.1.0"\nsource = { virtual = "." }\n\n'
        '[[package]]\nname = "x"\nversion = "1.0"\nsource = { editable = "../x" }\n'
    )
    assert read_uv_lock(lock) == [("x", "1.0")]


# LIC 3


@pytest.mark.parametrize(
    "expression",
    ["MIT AND AND", "MIT OR OR", "MIT WITH AND", "MIT WITH", "MIT WITH (ISC)", "AND", "OR", "WITH"],
)
def test_lic_3_doubled_or_dangling_keywords_are_malformed(expression: str) -> None:
    with pytest.raises(LicenseError):
        evaluate_expression(expression)


def test_lic_3_expressions_are_checked_against_the_given_allowlist() -> None:
    assert evaluate_expression("ISC", frozenset({"ISC"}))
    assert not evaluate_expression("MIT", frozenset({"ISC"}))
    assert check([pkg("MIT")], [], frozenset({"ISC"})) != []
    assert check([pkg("ISC")], [], frozenset({"ISC"})) == []


# LIC 4


def test_lic_4_unreadable_expression_finding_names_the_package_and_the_expression() -> None:
    findings = check([pkg("MIT OR", "badpkg", "9.9")], [])
    text = findings[0].message
    assert "badpkg" in text
    assert "9.9" in text
    assert "MIT OR" in text


# LIC 5


def test_lic_5_findings_say_when_the_license_came_from_an_override() -> None:
    from_override = check([pkg(None)], [Override("python", "foo", "1.0", "GPL-3.0-only", "r")])
    plain = check([pkg("GPL-3.0-only")], [])
    assert "override" in from_override[0].message
    assert "override" not in plain[0].message


def test_lic_5_unreadable_override_license_is_a_finding_naming_the_override() -> None:
    findings = check([pkg(None)], [Override("python", "foo", "1.0", "MIT OR", "r")])
    assert len(findings) == 1
    assert "override" in findings[0].message


def test_lic_5_same_package_in_other_versions_or_ecosystems_can_each_have_an_override() -> None:
    entry = 'name = "foo"\nversion = "{}"\nlicense = "MIT"\nreason = "r"\n{}'
    text = "\n".join(
        [
            f"[[override]]\n{entry.format('1.0', '')}",
            f"[[override]]\n{entry.format('2.0', '')}",
            f"[[override]]\n{entry.format('1.0', 'ecosystem = ' + chr(34) + 'npm' + chr(34))}",
        ]
    )
    assert len(load_overrides(text)) == 3


def test_lic_5_override_file_with_unknown_top_level_keys_or_bad_toml_is_rejected() -> None:
    for text in ('extra = 1\n[[override]]\nname = "x"', "[[override"):
        with pytest.raises(LicenseError):
            load_overrides(text)


# command line


def test_lic_command_unreadable_project_exits_1_and_says_why(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--root", str(tmp_path)], lambda name, version: None) == 1
    assert "uv.lock" in capsys.readouterr().err


def test_lic_command_prints_ok_when_every_license_is_allowed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "uv.lock").write_text("version = 1\n")
    assert main(["--root", str(tmp_path)], lambda name, version: None) == 0
    assert "licenses ok" in capsys.readouterr().out

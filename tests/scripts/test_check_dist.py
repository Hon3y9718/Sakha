"""Light tests for the release archive check (docs/PLAN.md, REL 1-3)."""

import io
import tarfile
import zipfile
from pathlib import Path

import pytest

from scripts.check_dist import main

VERSION = "0.0.0.1"
WHEEL = {
    "agentos/__init__.py": "",
    "agentos/web/static/agentos.js": "",
    f"agentos-{VERSION}.dist-info/METADATA": "Name: agentos\n",
}
SDIST = {
    "PKG-INFO": "Name: agentos\n",
    "pyproject.toml": "",
    "pyproject.toml.orig": "",
    "LICENSE": "",
    "Readme.md": "",
    "src/agentos/__init__.py": "",
}
# Built at run time so no key-shaped text sits in the repository.
FAKE_KEY = "sk-" + "a1" * 12


def project(tmp_path: Path, version: str = VERSION) -> Path:
    (tmp_path / "pyproject.toml").write_text(
        f'[project]\nname = "agentos"\nversion = "{version}"\n'
    )
    dist = tmp_path / "dist"
    dist.mkdir()
    return dist


def wheel(dist: Path, files: dict[str, str], version: str = VERSION) -> None:
    with zipfile.ZipFile(dist / f"agentos-{version}-py3-none-any.whl", "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)


def sdist(dist: Path, files: dict[str, str], version: str = VERSION) -> None:
    with tarfile.open(dist / f"agentos-{version}.tar.gz", "w:gz") as archive:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(f"agentos-{version}/{name}")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))


def run(tmp_path: Path, *args: str) -> int:
    return main([str(tmp_path / "dist"), "--pyproject", str(tmp_path / "pyproject.toml"), *args])


def clean(tmp_path: Path, version: str = VERSION) -> Path:
    dist = project(tmp_path, version)
    wheel(dist, {name.replace(VERSION, version): text for name, text in WHEEL.items()}, version)
    sdist(dist, SDIST, version)
    return dist


# REL 1, 2


@pytest.mark.parametrize(("version", "tag"), [("0.0.0.1", "v0.0.0.1"), ("1.2.3", "v1.2.3")])
def test_rel_2_a_tag_equal_to_the_version_passes(tmp_path: Path, version: str, tag: str):
    clean(tmp_path, version)
    assert run(tmp_path, "--tag", tag) == 0


@pytest.mark.parametrize("tag", ["v0.0.0.2", "0.0.0.1", "v0.0.1", "v0.0.0.1.0", "v0.0.0.1rc1", ""])
def test_rel_2_a_tag_that_differs_or_has_another_shape_fails(
    tmp_path: Path, tag: str, capsys: pytest.CaptureFixture[str]
):
    clean(tmp_path)
    assert run(tmp_path, "--tag", tag) == 1
    assert "tag" in capsys.readouterr().err


def test_rel_2_a_version_of_two_parts_fails_even_with_a_matching_tag(tmp_path: Path):
    clean(tmp_path, "1.2")
    assert run(tmp_path, "--tag", "v1.2") == 1


# REL 3


def test_rel_3_clean_archives_pass_without_a_tag(tmp_path: Path):
    clean(tmp_path)
    assert run(tmp_path) == 0


@pytest.mark.parametrize(
    ("in_wheel", "name"),
    [
        (True, "agentos/.env"),
        (True, "agentos/id_ed25519"),
        (False, "src/agentos/server.pem"),
        (False, ".env.production"),
        (True, "notes.txt"),
        (False, "tests/test_x.py"),
    ],
)
def test_rel_3_a_secret_named_or_unexpected_file_fails_and_is_named(
    tmp_path: Path, in_wheel: bool, name: str, capsys: pytest.CaptureFixture[str]
):
    dist = project(tmp_path)
    wheel(dist, {**WHEEL, name: ""} if in_wheel else WHEEL)
    sdist(dist, SDIST if in_wheel else {**SDIST, name: ""})
    assert run(tmp_path) == 1
    assert name in capsys.readouterr().err


@pytest.mark.parametrize("in_wheel", [True, False])
def test_rel_3_key_shaped_text_fails_without_printing_it(
    tmp_path: Path, in_wheel: bool, capsys: pytest.CaptureFixture[str]
):
    dist = project(tmp_path)
    text = f"token = {FAKE_KEY!r}\n"
    wheel(dist, {**WHEEL, "agentos/config.py": text} if in_wheel else WHEEL)
    sdist(dist, SDIST if in_wheel else {**SDIST, "src/agentos/config.py": text})
    assert run(tmp_path) == 1
    out = capsys.readouterr()
    assert "config.py" in out.err
    assert FAKE_KEY not in out.err + out.out


@pytest.mark.parametrize("missing", ["wheel", "sdist"])
def test_rel_3_a_missing_archive_fails(tmp_path: Path, missing: str):
    dist = project(tmp_path)
    if missing != "wheel":
        wheel(dist, WHEEL)
    if missing != "sdist":
        sdist(dist, SDIST)
    assert run(tmp_path) == 1


def test_rel_3_a_second_wheel_fails(tmp_path: Path):
    dist = clean(tmp_path)
    (dist / f"agentos-{VERSION}-py3-none-any.whl").rename(dist / "agentos-0.0.0.0-py3-none-any.whl")
    wheel(dist, WHEEL)
    assert run(tmp_path) == 1


# INS 1

RUNNER = {
    "srt-runner/runner.mjs": "",
    "srt-runner/denials.mjs": "",
    "srt-runner/protocol.mjs": "",
    "srt-runner/package.json": "{}",
    "srt-runner/package-lock.json": "{}",
    "srt-runner/node_modules/zod/index.js": "",
}


def with_runner(tmp_path: Path, extra: dict[str, str] | None = None) -> Path:
    dist = project(tmp_path)
    files = {**RUNNER, **(extra or {})}
    wheel(dist, {**WHEEL, **{f"agentos/{n}": t for n, t in files.items()}})
    sdist(dist, {**SDIST, **{f"src/agentos/{n}": t for n, t in files.items()}})
    return dist


def test_ins_1_the_runner_with_its_dependencies_passes(tmp_path: Path):
    with_runner(tmp_path)
    assert run(tmp_path) == 0


@pytest.mark.parametrize(
    "name",
    [
        "srt-runner/tests/runner.test.mjs",
        "srt-runner/.env",
        "srt-runner/notes.md",
        "srt-runner/node_modules/pem/server.pem",
    ],
)
def test_ins_1_other_files_in_the_runner_folder_fail_and_are_named(
    tmp_path: Path, name: str, capsys: pytest.CaptureFixture[str]
):
    with_runner(tmp_path, {name: ""})
    assert run(tmp_path) == 1
    assert name in capsys.readouterr().err


def test_ins_1_key_shaped_text_inside_the_runner_dependencies_fails(tmp_path: Path):
    with_runner(tmp_path, {"srt-runner/node_modules/zod/index.js": f"x = {FAKE_KEY!r}\n"})
    assert run(tmp_path) == 1

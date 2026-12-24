"""Acceptance tests for the install check and the content hash (docs/PLAN.md, CHAT 3 and 4)."""

import contextlib
import os
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.skills.checks import (
    MAX_BYTES,
    CheckedSkill,
    CheckError,
    Entry,
    Kind,
    check,
    check_entries,
    content_hash,
)

SKILL_MD = "---\nname: report\ndescription: Write the weekly report.\n---\nDo the thing.\n"


GOOD = ("SKILL.md", SKILL_MD.encode(), None)


def make_folder(root: Path, files: Mapping[str, bytes | str], name: str = "report") -> Path:
    folder = root / name
    folder.mkdir()
    for path, data in files.items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data.encode() if isinstance(data, str) else data)
    return folder


def make_zip(
    root: Path, entries: Sequence[tuple[str, bytes, int | None]], name: str = "report.zip"
) -> Path:
    """A zip whose entries are (name, data, unix mode); a mode of None leaves it unset."""
    path = root / name
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for entry_name, data, mode in entries:
            info = zipfile.ZipInfo(entry_name)
            info.compress_type = zipfile.ZIP_DEFLATED
            if mode is not None:
                info.external_attr = mode << 16
            archive.writestr(info, data)
    return path


def file_entry(
    name: str, data: bytes = b"x", executable: bool = False, kind: Kind = Kind.FILE
) -> Entry:
    return Entry(name, kind, executable, lambda limit: data[:limit])


def with_skill(*entries: Entry) -> list[Entry]:
    return [file_entry("SKILL.md", SKILL_MD.encode()), *entries]


# CHAT 3: what is accepted


def test_chat_3_a_folder_gives_its_files_hash_and_parsed_skill(tmp_path: Path) -> None:
    folder = make_folder(
        tmp_path, {"SKILL.md": SKILL_MD, "notes/ref.md": "ref", "run.sh": "#!/bin/sh\necho\n"}
    )
    (folder / "tool.py").write_text("print(1)\n")
    (folder / "tool.py").chmod(0o755)
    checked = check(folder)
    assert checked.skill.name == "report"
    assert [f.path for f in checked.files] == ["SKILL.md", "notes/ref.md", "run.sh", "tool.py"]
    assert {f.path: f.script for f in checked.files} == {
        "SKILL.md": False,
        "notes/ref.md": False,
        "run.sh": True,  # a #! first line
        "tool.py": True,  # an executable bit
    }
    assert dict((f.path, f.data) for f in checked.files)["notes/ref.md"] == b"ref"
    assert checked.hash == content_hash((f.path, f.data) for f in checked.files)


def test_chat_3_a_zip_gives_the_same_result_as_the_folder_it_came_from(tmp_path: Path) -> None:
    folder = make_folder(tmp_path, {"SKILL.md": SKILL_MD, "notes/ref.md": "ref"})
    archive = make_zip(
        tmp_path,
        [
            ("notes/", b"", 0o40755),
            ("notes/ref.md", b"ref", 0o100644),
            ("SKILL.md", SKILL_MD.encode(), 0o100644),
        ],
    )
    assert check(archive).hash == check(folder).hash
    assert check(archive).skill.name == "report"


def test_chat_3_any_executable_bit_marks_a_script_and_a_write_bit_does_not(tmp_path: Path) -> None:
    folder = make_folder(tmp_path, {"SKILL.md": SKILL_MD, "a": "x", "b": "x", "c": "x"})
    for name, mode in (("a", 0o601), ("b", 0o646), ("c", 0o610)):
        (folder / name).chmod(mode)
    archive = make_zip(
        tmp_path,
        [GOOD, ("a", b"x", 0o100601), ("b", b"x", 0o100646), ("c", b"x", 0o100610)],
    )
    for source in (folder, archive):
        scripts = {f.path: f.script for f in check(source).files}
        assert scripts == {"SKILL.md": False, "a": True, "b": False, "c": True}


def test_chat_3_a_zip_folder_entry_is_a_folder_by_its_name_or_by_its_mode(tmp_path: Path) -> None:
    by_name = make_zip(tmp_path, [GOOD, ("notes/", b"", None), ("notes/a.md", b"a", None)])
    assert [f.path for f in check(by_name).files] == ["SKILL.md", "notes/a.md"]
    (tmp_path / "second").mkdir()
    entries = [GOOD, ("notes", b"", 0o40755), ("notes/a.md", b"a", None)]
    assert len(check(make_zip(tmp_path / "second", entries)).files) == 2


def test_chat_3_a_zip_is_read_only_up_to_the_cap_so_damage_past_it_is_never_reached(
    tmp_path: Path,
) -> None:
    archive = tmp_path / "report.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as z:
        z.writestr("SKILL.md", SKILL_MD)
        z.writestr("big", b"x" * (2 * MAX_BYTES))
    raw = bytearray(archive.read_bytes())
    last = raw.rindex(b"PK\x01\x02")  # the entry of "big"
    raw[last + 16] ^= 0xFF  # a wrong checksum is only noticed at the end of a file
    archive.write_bytes(bytes(raw))
    with pytest.raises(CheckError, match="1 MiB"):
        check(archive)


def test_chat_3_a_zip_made_without_unix_modes_is_accepted(tmp_path: Path) -> None:
    archive = make_zip(tmp_path, [GOOD])
    assert [f.path for f in check(archive).files] == ["SKILL.md"]


def test_chat_3_exactly_100_files_and_exactly_1_mib_are_accepted(tmp_path: Path) -> None:
    skill = SKILL_MD.encode()
    filler = b"x" * (MAX_BYTES - len(skill) - 98)
    entries = [("SKILL.md", skill, None), ("big", filler, None)]
    entries += [(f"f{i}", b"y", None) for i in range(98)]
    checked = check(make_zip(tmp_path, entries))
    assert len(checked.files) == 100
    assert sum(len(f.data) for f in checked.files) == MAX_BYTES


# CHAT 3: what is refused, and that nothing is kept


@pytest.mark.parametrize(
    ("entries", "problem"),
    [
        ([("notes.md", b"x", None)], "SKILL.md"),
        ([("sub/SKILL.md", SKILL_MD.encode(), None)], "SKILL.md"),
        ([("skill.md", SKILL_MD.encode(), None)], "SKILL.md"),
        ([GOOD, ("../evil", b"x", None)], "unsafe"),
        ([GOOD, ("a/../../evil", b"x", None)], "unsafe"),
        ([GOOD, ("a/..", b"x", None)], "unsafe"),
        ([GOOD, ("/etc/evil", b"x", None)], "unsafe"),
        ([GOOD, ("C:evil", b"x", None)], "unsafe"),
        ([GOOD, ("a\\..\\evil", b"x", None)], "unsafe"),
        ([GOOD, ("./x", b"x", None)], "unsafe"),
        ([GOOD, ("a//x", b"x", None)], "unsafe"),
        ([GOOD, ("bad\x07name", b"x", None)], "control"),
        ([GOOD, ("bad\u202ename", b"x", None)], "control"),
        ([GOOD, ("a\nb", b"x", None)], "control"),
        ([GOOD, ("link", b"SKILL.md", 0o120777)], "regular"),
        ([GOOD, ("dev", b"", 0o020666)], "regular"),
        ([GOOD, ("pipe", b"", 0o010644)], "regular"),
        ([GOOD, ("A.txt", b"1", None), ("a.TXT", b"2", None)], "same"),
        ([GOOD, ("x", b"1", None), ("x", b"2", None)], "same"),
        ([GOOD, ("x", b"1", None), ("x/y", b"2", None)], "same"),
        ([GOOD, ("a/b", b"1", None), ("a/b/c/d", b"2", None)], "same"),
        ([GOOD, ("a/b/c/d", b"1", None), ("a/b", b"2", None)], "same"),
        ([GOOD, ("x", b"1", None), ("x/", b"", None)], "same"),
        ([GOOD, ("x/y", b"1", None), ("x", b"2", None)], "same"),
        ([GOOD, ("x/", b"", None), ("x", b"2", None)], "same"),
        ([GOOD, ("é", b"1", None), ("é", b"2", None)], "same"),
        ([("SKILL.md", b"\xff\xfe", None)], "SKILL.md"),
        ([("SKILL.md", b"no header at all", None)], "header"),
        ([("SKILL.md", SKILL_MD.replace("report", "other").encode(), None)], "name"),
    ],
)  # fmt: skip
@pytest.mark.filterwarnings("ignore:Duplicate name")
def test_chat_3_a_bad_zip_is_refused_naming_the_first_problem(
    tmp_path: Path, entries: list[tuple[str, bytes, int | None]], problem: str
) -> None:
    with pytest.raises(CheckError, match=problem) as error:
        check(make_zip(tmp_path, entries))
    assert not any(ord(c) < 32 and c != " " for c in str(error.value))
    assert "\u202e" not in str(error.value)


def test_chat_3_the_problem_names_the_offending_path_written_out_safely() -> None:
    with pytest.raises(CheckError) as error:
        check_entries([*with_skill(), file_entry("bad\x07name")], "report")
    assert "bad\\u{0007}name" in str(error.value)
    with pytest.raises(CheckError) as error:
        check_entries([*with_skill(), file_entry("a/../evil")], "report")
    assert "a/../evil" in str(error.value)
    link = Entry("lnk", Kind.OTHER, False, lambda limit: b"")
    with pytest.raises(CheckError) as error:
        check_entries([*with_skill(), link], "report")
    assert "lnk" in str(error.value)


def test_chat_3_a_zip_with_101_files_or_one_byte_over_1_mib_is_refused(tmp_path: Path) -> None:
    many = [GOOD] + [(f"f{i}", b"", None) for i in range(100)]
    with pytest.raises(CheckError, match="100 files"):
        check(make_zip(tmp_path, many))
    filler = b"x" * (MAX_BYTES - len(SKILL_MD) + 1)
    with pytest.raises(CheckError, match="1 MiB"):
        check(make_zip(tmp_path, [GOOD, ("big", filler, None)]))


def test_chat_3_a_compression_bomb_is_stopped_at_the_cap_not_unpacked(tmp_path: Path) -> None:
    archive = make_zip(tmp_path, [GOOD, ("bomb", b"\0" * (40 * 1024**2), None)])
    assert archive.stat().st_size < 1024**2
    with pytest.raises(CheckError, match="1 MiB"):
        check(archive)


@pytest.mark.parametrize("big_first", [True, False])
def test_chat_3_reading_asks_for_no_more_than_the_cap_allows(big_first: bool) -> None:
    asked: list[int] = []

    def endless(limit: int) -> bytes:
        asked.append(limit)
        return b"x" * limit

    big = Entry("big", Kind.FILE, False, endless)
    entries = [big, *with_skill()] if big_first else [*with_skill(), big]
    with pytest.raises(CheckError, match="1 MiB"):
        check_entries([*entries, file_entry("never-read")], "report")
    assert len(asked) == 1
    assert max(asked) <= MAX_BYTES + 1


def test_chat_3_a_source_with_more_than_100_folders_is_refused() -> None:
    folders = [Entry(f"d{i}", Kind.DIR, False, lambda limit: b"") for i in range(101)]
    with pytest.raises(CheckError, match="100 folders"):
        check_entries([*with_skill(), *folders], "report")


def test_chat_3_a_source_that_is_not_a_zip_or_a_folder_is_refused(tmp_path: Path) -> None:
    broken = tmp_path / "report.zip"
    broken.write_bytes(b"PK\x03\x04 not really")
    with pytest.raises(CheckError):
        check(broken)
    with pytest.raises(CheckError):
        check(tmp_path / "missing")
    plain = tmp_path / "report.txt"
    plain.write_text("x")
    with pytest.raises(CheckError, match="folder"):
        check(plain)


def test_chat_3_a_corrupted_or_locked_zip_is_refused(tmp_path: Path) -> None:
    archive = make_zip(tmp_path, [("SKILL.md", SKILL_MD.encode() * 20, None)])
    raw = bytearray(archive.read_bytes())
    raw[raw.index(b"\x08\x00") + 40] ^= 0xFF  # damage the packed data
    archive.write_bytes(bytes(raw))
    with pytest.raises(CheckError):
        check(archive)


@pytest.mark.parametrize("kind", ["symlink to file", "symlink to folder", "dangling", "fifo"])
def test_chat_3_a_folder_with_anything_but_files_and_folders_is_refused(
    tmp_path: Path, kind: str
) -> None:
    folder = make_folder(tmp_path, {"SKILL.md": SKILL_MD, "real.txt": "x", "sub/a.txt": "x"})
    if kind == "symlink to file":
        (folder / "link").symlink_to(folder / "real.txt")
    elif kind == "symlink to folder":
        (folder / "link").symlink_to(folder / "sub")
    elif kind == "dangling":
        (folder / "link").symlink_to(tmp_path / "nowhere")
    else:
        os.mkfifo(folder / "link")
    with pytest.raises(CheckError, match="regular"):
        check(folder)


def test_chat_3_a_hard_link_in_a_folder_is_refused(tmp_path: Path) -> None:
    folder = make_folder(tmp_path, {"SKILL.md": SKILL_MD, "real.txt": "x"})
    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    os.link(outside, folder / "linked.txt")
    with pytest.raises(CheckError, match="regular"):
        check(folder)


def test_chat_3_a_skill_folder_that_is_itself_a_symlink_is_refused(tmp_path: Path) -> None:
    real = make_folder(tmp_path, {"SKILL.md": SKILL_MD})
    link = tmp_path / "linked"
    link.symlink_to(real)
    with pytest.raises(CheckError, match="regular"):
        check(link)


def test_chat_3_a_folder_with_too_many_files_or_bytes_is_refused(tmp_path: Path) -> None:
    files: dict[str, bytes | str] = {"SKILL.md": SKILL_MD}
    files.update({f"d{i}/f": b"" for i in range(100)})
    with pytest.raises(CheckError, match="100 files"):
        check(make_folder(tmp_path, files))
    big = {"SKILL.md": SKILL_MD, "big": b"x" * MAX_BYTES}
    with pytest.raises(CheckError, match="1 MiB"):
        check(make_folder(tmp_path, big, name="other"))


def test_chat_3_a_folder_without_skill_md_is_refused(tmp_path: Path) -> None:
    with pytest.raises(CheckError, match=r"SKILL\.md"):
        check(make_folder(tmp_path, {"notes.md": "x"}))


def test_chat_3_a_folder_whose_name_differs_from_the_skill_name_is_refused(tmp_path: Path) -> None:
    with pytest.raises(CheckError, match="name"):
        check(make_folder(tmp_path, {"SKILL.md": SKILL_MD}, name="other"))


# CHAT 3: property over generated archives

_PARTS = st.sampled_from(
    ["a", "A", "b", "x.txt", "X.TXT", "..", ".", "", "SKILL.md", "\x07", "\u202e", "\\", "C:", "é"]
)  # fmt: skip
_NAMES = st.lists(_PARTS, min_size=1, max_size=3).map("/".join)
_ENTRIES = st.builds(
    file_entry, _NAMES, st.binary(max_size=40), st.booleans(), kind=st.sampled_from(Kind)
)


@settings(max_examples=300)
@given(st.lists(_ENTRIES, max_size=12), st.booleans())
def test_chat_3_any_archive_is_accepted_only_if_every_rule_holds(
    entries: list[Entry], with_skill_md: bool
) -> None:
    given_entries = [*with_skill(), *entries] if with_skill_md else entries
    try:
        checked = check_entries(given_entries, "report")
    except CheckError:
        return
    assert isinstance(checked, CheckedSkill)
    paths = [f.path for f in checked.files]
    assert "SKILL.md" in paths
    assert len(paths) <= 100
    assert sum(len(f.data) for f in checked.files) <= MAX_BYTES
    assert len({p.casefold() for p in paths}) == len(paths)
    for path in paths:
        parts = path.split("/")
        assert not path.startswith("/")
        assert all(part not in ("", ".", "..") for part in parts)
        assert "\\" not in path
        assert all(ord(c) >= 32 and c not in "\x7f\u202e" for c in path)
    assert all(e.kind is Kind.FILE for e in given_entries if e.name in paths)


@settings(max_examples=100, deadline=None)
@given(st.binary(max_size=200))
def test_chat_3_any_bytes_given_as_a_zip_are_a_check_error_or_a_skill(
    tmp_path_factory: pytest.TempPathFactory, data: bytes
) -> None:
    path = tmp_path_factory.mktemp("junk") / "report.zip"
    path.write_bytes(data)
    with contextlib.suppress(CheckError):
        assert check(path).skill.name == "report"


# CHAT 4: the content hash

_FILES = st.dictionaries(st.text(min_size=1, max_size=6), st.binary(max_size=8), max_size=5)


def test_chat_4_the_hash_is_64_hex_digits_and_ignores_the_order_of_files() -> None:
    first = content_hash([("a", b"1"), ("b", b"2")])
    assert len(first) == 64
    assert int(first, 16) >= 0
    assert first == content_hash([("b", b"2"), ("a", b"1")])


def test_chat_4_the_hash_of_known_files_never_changes_so_installed_skills_stay_valid() -> None:
    known = "fbbc5277d3a9da27537155d2e00aef7267ba55fe083d34618d6a43874a461f7d"
    assert content_hash([("b", b""), ("a", b"bc")]) == known


def test_chat_4_moving_a_byte_between_a_name_and_its_content_changes_the_hash() -> None:
    assert content_hash([("a", b"bc")]) != content_hash([("ab", b"c")])
    assert content_hash([("a", b"b"), ("c", b"")]) != content_hash([("a", b""), ("bc", b"")])
    assert content_hash([("a", b"b"), ("c", b"d")]) != content_hash([("a", b"bc"), ("d", b"")])


@given(_FILES, _FILES)
def test_chat_4_two_sets_of_files_have_the_same_hash_only_if_they_are_the_same(
    one: dict[str, bytes], two: dict[str, bytes]
) -> None:
    same = content_hash(one.items()) == content_hash(two.items())
    assert same == (one == two)


def test_chat_4_the_hash_of_a_checked_skill_changes_with_any_name_or_byte(tmp_path: Path) -> None:
    base = {"SKILL.md": SKILL_MD, "ref.md": "ref"}
    variants = [base, {**base, "ref.md": "reg"}, {"SKILL.md": SKILL_MD, "ref2.md": "ref"}, base]
    hashes: list[str] = []
    for i, files in enumerate(variants):
        (tmp_path / str(i)).mkdir()
        hashes.append(check(make_folder(tmp_path / str(i), files)).hash)
    assert hashes[0] == hashes[3]
    assert len(set(hashes)) == 3

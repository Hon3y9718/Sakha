"""Acceptance tests for allowed-folder resolution (docs/PLAN.md, FILE 1-3, 9, 10, 12-15, 19)."""

import fcntl
import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from sakha.cli.oldnames import OLD_QUARANTINE_NAME
from sakha.core.gate import NeedsGrant
from sakha.core.models import ToolCall
from sakha.core.tools import ToolError
from sakha.tools.folders import AllowedFolders, Target, folder_refusal


@dataclass(frozen=True)
class World:
    base: Path
    work: Path  # the first allowed folder
    work2: Path  # the second
    outside: Path
    home: Path
    sakha: Path  # Sakha's own folder, inside `work` here so the deny rule can be seen


def build(base: Path) -> World:
    base = base.resolve()
    w = World(
        base,
        base / "work",
        base / "work2",
        base / "outside",
        base / "home",
        base / "work" / ".sakha",
    )
    for folder in (w.work / "sub" / "deep", w.work2, w.outside, w.home, w.sakha / "state"):
        folder.mkdir(parents=True)
    for folder in (".ssh", ".git", ".sakha-quarantine/u1", ".envs"):
        (w.work / folder).mkdir(parents=True)
    files = {
        w.work / "a.txt": "A",
        w.work / "sub" / "b.txt": "B",
        w.work2 / "c.txt": "C",
        w.outside / "secret.txt": "SECRET",
        w.home / "notes.txt": "N",
        w.work / ".env": "KEY=1",
        w.work / ".env.local": "KEY=2",
        w.work / ".ssh" / "id_rsa": "PRIVATE",
        w.work / ".git" / "config": "[core]",
        w.work / ".git" / "HEAD": "ref",
        w.work / "login.keychain-db": "chain",
        w.work / ".sakha-quarantine" / "u1" / "f": "gone",
        w.work / "env.txt": "fine",
        w.sakha / "config.toml": "model = 'x'",
    }
    for path, text in files.items():
        path.write_text(text)
    (w.work / "inside_link").symlink_to("sub")
    (w.work / "a_link").symlink_to("a.txt")
    (w.work / "out_link").symlink_to(w.outside)
    (w.work / "out_file_link").symlink_to(w.outside / "secret.txt")
    return w


@pytest.fixture
def world(tmp_path: Path) -> World:
    return build(tmp_path)


@pytest.fixture(scope="module")
def shared_world(tmp_path_factory: pytest.TempPathFactory) -> World:
    return build(tmp_path_factory.mktemp("shared"))


def folders_for(w: World, home: Path | None = None) -> AllowedFolders:
    return AllowedFolders([w.work, w.work2], home=home or w.home, sakha_home=w.sakha)


@pytest.fixture
def folders(world: World) -> Iterator[AllowedFolders]:
    allowed = folders_for(world)
    yield allowed
    allowed.close()


def put(raw: str, w: World) -> str:
    return raw.replace("<base>", str(w.base))


def read(target: Target) -> str:
    with os.fdopen(target.open(os.O_RDONLY)) as stream:
        return stream.read()


def real_path_of(fd: int) -> str:
    if hasattr(fcntl, "F_GETPATH"):  # macOS
        return os.fsdecode(fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024)).split(b"\0")[0])
    return os.readlink(f"/proc/self/fd/{fd}")


# FILE 1 and 14


@pytest.mark.parametrize(
    "raw",
    [
        "<base>/outside/secret.txt",
        "<base>/work/../outside/secret.txt",
        "../outside/secret.txt",
        "sub/../../outside/secret.txt",
        "~/notes.txt",
        "/etc/passwd",
        "<base>/workshop/a.txt",
        "<base>/work2x/c.txt",
    ],
)
def test_file_1_paths_outside_the_allowed_folders_are_refused(
    raw: str, world: World, folders: AllowedFolders
) -> None:
    with pytest.raises(ToolError):
        folders.resolve(put(raw, world))


@pytest.mark.parametrize(
    "raw",
    ["", "a\x00b", "a\nb", "a\x7fb", "a\x85b", "x" * 4097, "a/../a.txt", "\udc80"],
)
def test_file_14_odd_paths_are_refused_not_cleaned_up(raw: str, folders: AllowedFolders) -> None:
    with pytest.raises(ToolError):
        folders.resolve(raw)


@pytest.mark.parametrize(
    ("raw", "text"),
    [
        ("a.txt", "A"),
        ("sub/b.txt", "B"),
        ("./sub//b.txt", "B"),
        ("<base>/work/a.txt", "A"),
        ("<base>/work2/c.txt", "C"),
    ],
)
def test_file_14_relative_paths_start_in_the_first_folder_and_absolute_ones_in_any(
    raw: str, text: str, world: World, folders: AllowedFolders
) -> None:
    with folders.resolve(put(raw, world)) as target:
        assert read(target) == text


def test_file_14_the_folder_itself_and_a_file_not_yet_created_resolve(
    world: World, folders: AllowedFolders
) -> None:
    for raw, expected in ((".", world.work), (str(world.work2), world.work2)):
        with folders.resolve(raw) as target:
            assert target.path == str(expected)
            os.close(target.open(os.O_RDONLY | os.O_DIRECTORY))
    with folders.resolve("sub/new.txt") as target:
        assert target.path == str(world.work / "sub" / "new.txt")
        with pytest.raises(ToolError):
            target.open(os.O_RDONLY)


def test_file_14_tilde_means_the_users_home(world: World) -> None:
    allowed = folders_for(world, home=world.work)
    with allowed.resolve("~/a.txt") as target:
        assert read(target) == "A"
    allowed.close()


def test_file_14_with_no_allowed_folders_every_path_is_refused(world: World) -> None:
    allowed = AllowedFolders([], home=world.home, sakha_home=world.sakha)
    for raw in ("a.txt", str(world.work / "a.txt")):
        with pytest.raises(ToolError):
            allowed.resolve(raw)


# FILE 2


@pytest.mark.parametrize(
    "raw",
    [
        "inside_link",
        "inside_link/b.txt",
        "a_link",
        "out_link",
        "out_link/secret.txt",
        "out_file_link",
    ],
)
def test_file_2_a_symlink_anywhere_in_the_path_is_refused(
    raw: str, folders: AllowedFolders
) -> None:
    with pytest.raises(ToolError):
        folders.resolve(raw)


def test_file_2_a_symlink_swapped_in_for_the_file_after_resolving_is_never_followed(
    world: World, folders: AllowedFolders
) -> None:
    with folders.resolve("sub/b.txt") as target:
        (world.work / "sub" / "b.txt").unlink()
        (world.work / "sub" / "b.txt").symlink_to(world.outside / "secret.txt")
        with pytest.raises(ToolError):
            target.open(os.O_RDONLY)


def test_file_2_a_folder_swapped_for_a_symlink_after_resolving_does_not_redirect_the_open(
    world: World, folders: AllowedFolders
) -> None:
    with folders.resolve("sub/b.txt") as target:
        (world.work / "sub").rename(world.work / "sub_moved")
        (world.work / "sub").symlink_to(world.outside)
        assert read(target) == "B"


def test_file_2_an_allowed_folder_the_user_chose_may_itself_be_a_symlink(world: World) -> None:
    link = world.work / "inside_link"
    allowed = AllowedFolders([link], home=world.home, sakha_home=world.sakha)
    for raw in ("b.txt", str(link / "b.txt")):
        with allowed.resolve(raw) as target:
            assert read(target) == "B"
    allowed.close()


# FILE 3, 10 and 12

DENIED = [
    ".env",
    ".env.local",
    "sub/.env",
    ".ssh/id_rsa",
    ".git/config",
    "sub/.git/config",
    ".git/config/x",
    "login.keychain-db",
    "x.keychain",
    ".sakha",
    ".sakha/config.toml",
    ".sakha-quarantine",
    ".sakha-quarantine/u1/f",
    "sub/.sakha-quarantine/x",
    # the same names as a case-insensitive macOS volume would read them (FILE 12)
    ".ENV",
    ".Ssh/id_rsa",
    ".GIT/CONFIG",
    "LOGIN.KEYCHAIN-DB",
    ".Sakha/config.toml",
    ".SAKHA-QUARANTINE/u1/f",
    ".\u017fsh/id_rsa",  # long s folds to s
    "login.\u212aeychain-db",  # Kelvin sign folds to k
]


@pytest.mark.parametrize("raw", DENIED)
def test_file_3_deny_listed_paths_are_refused(raw: str, folders: AllowedFolders) -> None:
    with pytest.raises(ToolError):
        folders.resolve(raw)


@pytest.mark.parametrize("raw", [OLD_QUARANTINE_NAME, f"{OLD_QUARANTINE_NAME}/u1/f"])
def test_file_3_the_old_builds_quarantine_folder_is_still_refused(
    raw: str, folders: AllowedFolders
) -> None:
    with pytest.raises(ToolError):
        folders.resolve(raw)


@pytest.mark.parametrize(
    "raw", ["env.txt", "a.env", ".git/HEAD", "config", ".gitignore", "ssh", "sub/b.txt"]
)
def test_file_3_names_that_only_look_similar_are_not_refused(
    raw: str, world: World, folders: AllowedFolders
) -> None:
    with folders.resolve(raw) as target:
        assert target.path == str(world.work / raw)


# FILE 13


def _missing(w: World) -> Path:
    return w.base / "missing"


def _a_file(w: World) -> Path:
    return w.work / "a.txt"


def _ssh(w: World) -> Path:
    return w.work / ".ssh"


def _env_dir(w: World) -> Path:
    return w.work / ".envs"


def _sakha(w: World) -> Path:
    return w.sakha


def _inside_sakha(w: World) -> Path:
    return w.sakha / "state"


def _relative(_: World) -> Path:
    return Path("work")


@pytest.mark.parametrize(
    "bad", [_missing, _a_file, _ssh, _env_dir, _sakha, _inside_sakha, _relative]
)
def test_file_13_an_unusable_allowed_folder_is_refused_at_setup(
    bad: Callable[[World], Path], world: World
) -> None:
    with pytest.raises(ToolError):
        AllowedFolders([world.work, bad(world)], home=world.home, sakha_home=world.sakha)


# FILE 15


def open_fds() -> int:
    return len(os.listdir("/dev/fd"))


def test_file_15_resolving_leaves_no_file_handle_open(world: World) -> None:
    before = open_fds()
    allowed = folders_for(world)
    for raw in ("sub/b.txt", ".", "sub/deep/new.txt"):
        with allowed.resolve(raw):
            pass
    for raw in (".env", "inside_link/b.txt", "sub/missing/x.txt", "sub/b.txt/x", "../x"):
        with pytest.raises(ToolError):
            allowed.resolve(raw)
    allowed.close()
    assert open_fds() == before


# FILE 9

PIECES = [
    "..",
    ".",
    "",
    "a.txt",
    "sub",
    "b.txt",
    "out_link",
    "inside_link",
    ".env",
    "~",
    "work",
    "outside",
    "secret.txt",
    "\x00",
    "é",
    "x" * 300,
]
PATHS = st.one_of(
    st.text(max_size=40),
    st.lists(st.sampled_from(PIECES), max_size=7).map("/".join),
    st.lists(st.sampled_from(PIECES), max_size=6).map(lambda p: "/" + "/".join(p)),
    st.lists(st.sampled_from(PIECES), max_size=6).map(lambda p: "<base>/work/" + "/".join(p)),
)


@settings(max_examples=300, deadline=None)
@given(raw=PATHS)
def test_file_9_no_path_string_leads_outside_the_allowed_folders(
    raw: str, shared_world: World
) -> None:
    w = shared_world
    allowed = folders_for(w, home=w.work)
    try:
        target = allowed.resolve(put(raw, w))
    except ToolError:
        return
    finally:
        allowed.close()
    with target:
        folder = real_path_of(target.parent_fd)
        assert folder in (str(w.work), str(w.work2)) or folder.startswith(
            (f"{w.work}/", f"{w.work2}/")
        )
        assert target.name != ".."
        assert "/" not in target.name
        assert target.path.startswith((f"{w.work}", f"{w.work2}"))


# FILE 19


def test_file_19_a_file_created_through_a_target_is_private_to_its_owner(
    world: World, folders: AllowedFolders
) -> None:
    with folders.resolve("new.txt") as target:
        os.close(target.open(os.O_WRONLY | os.O_CREAT | os.O_EXCL))
    assert (world.work / "new.txt").stat().st_mode & 0o777 == 0o600


def test_file_19_handles_are_not_inherited_by_child_processes(folders: AllowedFolders) -> None:
    with folders.resolve("a.txt") as target:
        fd = target.open(os.O_RDONLY)
        for handle in (fd, target.parent_fd):
            assert fcntl.fcntl(handle, fcntl.F_GETFD) & fcntl.FD_CLOEXEC
        os.close(fd)


def test_file_19_closing_a_target_twice_does_nothing_the_second_time(
    folders: AllowedFolders,
) -> None:
    target = folders.resolve("a.txt")
    target.close()
    target.close()
    os.fstat(1)  # a second close must not have closed some other handle


def test_file_3_a_git_config_is_protected_wherever_it_is_and_whatever_is_below_it(
    world: World, folders: AllowedFolders
) -> None:
    (world.work / "sub" / ".git" / "config").mkdir(parents=True)
    (world.work / "sub" / ".git" / "config" / "x").write_text("")
    for raw in ("sub/.git/config", "sub/.git/config/x"):
        with pytest.raises(ToolError):
            folders.resolve(raw)
    with folders.resolve("sub/.git") as target:
        assert target.name == ".git"


def test_file_1_a_write_into_a_read_only_folder_is_refused_as_read_only_not_as_outside(
    world: World,
) -> None:
    allowed = AllowedFolders([world.work], world.home, world.sakha)
    allowed.add(world.outside, "read")
    try:
        with allowed.resolve(str(world.outside / "secret.txt")) as target:
            assert target.path == str(world.outside / "secret.txt")
        with pytest.raises(ToolError, match="only granted for reading"):
            allowed.resolve(str(world.outside / "secret.txt"), write=True)
        with pytest.raises(ToolError, match="outside the allowed folders"):
            allowed.resolve(str(world.base / "elsewhere.txt"), write=True)
    finally:
        allowed.close()


def test_file_1_a_call_with_no_path_means_the_first_folder_and_a_write_there_needs_write_access(
    world: World,
) -> None:
    allowed = AllowedFolders([], world.home, world.sakha)
    allowed.add(world.outside, "read")
    try:
        need = allowed.outside(ToolCall("c1", "write_file", {}))
        assert need == NeedsGrant(str(world.outside), True)
        assert allowed.outside(ToolCall("c2", "list_dir", {})) is None
    finally:
        allowed.close()


# Folders from the config follow the same never-grant rules as a granted folder.


@pytest.mark.parametrize("place", ["/", "/etc", "/usr/local"])
def test_file_13_a_system_folder_from_the_config_is_refused_at_setup(
    place: str, world: World
) -> None:
    with pytest.raises(ToolError):
        AllowedFolders([Path(place)], home=world.home, sakha_home=world.sakha)


@pytest.mark.parametrize("name", [".aws", ".gnupg", "Library"])
def test_file_13_a_folder_of_credentials_in_the_home_from_the_config_is_refused(
    name: str, world: World
) -> None:
    (world.home / name).mkdir()
    with pytest.raises(ToolError):
        AllowedFolders([world.home / name], home=world.home, sakha_home=world.sakha)


def test_file_13_the_sakha_folder_from_the_config_is_refused(world: World) -> None:
    with pytest.raises(ToolError):
        AllowedFolders([world.sakha], home=world.home, sakha_home=world.sakha)


def test_file_13_folder_refusal_says_why_for_a_folder_that_may_never_be_allowed(
    world: World,
) -> None:
    assert folder_refusal(Path("/etc"), user_home=world.home, sakha_home=world.sakha)
    assert folder_refusal(world.outside, user_home=world.home, sakha_home=world.sakha) is None


# Credential file names are refused in every allowed folder, for reading and writing.

CREDENTIAL_NAMES = [
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
    "server.pem",
    "tls.key",
    "cert.p12",
    "cert.pfx",
    "vault.kdbx",
    "client_secret_123.json",
    "client_secret.json",
    ".netrc",
    ".git-credentials",
    ".pypirc",
    ".npmrc",
    ".aws/credentials",
    "sub/ID_RSA",
    "sub/Server.PEM",
]


@pytest.mark.parametrize("name", CREDENTIAL_NAMES)
@pytest.mark.parametrize("write", [False, True])
def test_file_3_credential_files_are_refused_in_every_allowed_folder(
    name: str, write: bool, folders: AllowedFolders, world: World
) -> None:
    (world.work / name).parent.mkdir(parents=True, exist_ok=True)
    (world.work / name).write_text("secret")
    with pytest.raises(ToolError, match="protected"):
        folders.resolve(str(world.work / name), write=write)


def test_file_3_names_that_only_look_like_credentials_are_allowed(
    folders: AllowedFolders, world: World
) -> None:
    for name in ("id_rsa.pub", "keys.txt", "client_notes.json", "pem.txt", "credentials"):
        (world.work / name).write_text("fine")
        with folders.resolve(str(world.work / name)) as target:
            assert target.name == name


def test_file_3_a_listing_leaves_out_credential_files(
    folders: AllowedFolders, world: World
) -> None:
    (world.work / "id_rsa").write_text("secret")
    with folders.resolve(str(world.work)) as target:
        assert target.hides("id_rsa")
        assert not target.hides("a.txt")

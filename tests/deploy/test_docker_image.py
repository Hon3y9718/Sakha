"""The Docker image: static checks on its files, and a build test where Docker runs."""

from __future__ import annotations

import re
import shutil
import stat
import subprocess
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "Dockerfile"
ENTRYPOINT = ROOT / "deploy" / "docker" / "entrypoint.sh"
DOCKERIGNORE = ROOT / ".dockerignore"
KEY_WORDS = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|\.env", re.IGNORECASE)


def _instructions() -> list[tuple[str, str]]:
    """Every Dockerfile instruction as (NAME, arguments), continuation lines joined."""
    text = DOCKERFILE.read_text(encoding="utf-8").replace("\\\n", " ")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    pairs = [line.split(None, 1) for line in lines if not line.startswith("#")]
    return [(p[0].upper(), p[1] if len(p) > 1 else "") for p in pairs]


def _final_stage() -> list[tuple[str, str]]:
    items = _instructions()
    last = max(i for i, (name, _) in enumerate(items) if name == "FROM")
    return items[last:]


def _arg_defaults() -> dict[str, str]:
    defaults: dict[str, str] = {}
    for name, args in _instructions():
        if name == "ARG" and "=" in args:
            key, _, value = args.partition("=")
            defaults[key] = value
    return defaults


def _resolved(text: str) -> str:
    defaults = _arg_defaults()
    return re.sub(r"\$\{(\w+)\}", lambda m: defaults.get(m.group(1), m.group(0)), text)


def test_dkr_1_final_stage_runs_as_the_fixed_non_root_user_10001() -> None:
    users = [args for name, args in _final_stage() if name == "USER"]
    assert users, "the final stage never sets a user"
    assert _resolved(users[-1]) == "10001:10001"


def test_dkr_1_runtime_installs_the_sandbox_tools() -> None:
    installs = " ".join(args for name, args in _final_stage() if name == "RUN")
    for package in ("bubblewrap", "socat", "ripgrep"):
        assert re.search(rf"apt-get install .*\b{package}\b", installs), package


def test_dkr_1_runtime_has_node_22() -> None:
    assert _arg_defaults()["NODE_VERSION"] == "22"
    assert any(name == "COPY" and "/usr/local/bin/node" in args for name, args in _final_stage())


def test_dkr_1_wheel_is_built_after_staging_the_runner() -> None:
    build = " ".join(args for name, args in _instructions() if name == "RUN")
    assert build.index("scripts/stage_runner.py") < build.index("uv build --wheel")


def test_dkr_2_data_is_a_volume_owned_by_the_user_and_the_working_folder() -> None:
    final = _final_stage()
    data = _arg_defaults()["DATA_DIR"]
    assert data == "/data"
    assert ("VOLUME", "${DATA_DIR}") in final
    assert ("WORKDIR", "${DATA_DIR}") in final
    env = " ".join(args for name, args in final if name == "ENV")
    assert _resolved(env).split().count("HOME=/data") == 1
    assert "SAKHA_HOME=/data/.sakha" in _resolved(env)
    runs = " ".join(args for name, args in final if name == "RUN")
    assert "chown ${APP_UID}:${APP_UID} ${DATA_DIR}" in runs


def test_dkr_2_the_port_is_8765_and_never_80_or_443() -> None:
    exposed = [args for name, args in _instructions() if name == "EXPOSE"]
    assert [_resolved(e) for e in exposed] == ["8765"]


def test_dkr_2_image_holds_no_key_or_env_file() -> None:
    for name, args in _instructions():
        if name in ("ENV", "ARG"):
            assert not KEY_WORDS.search(args.partition("=")[0]), f"{name} {args}"
        if name in ("COPY", "ADD"):
            assert ".env" not in args, f"{name} {args}"
            assert "secret" not in args.lower(), f"{name} {args}"


def test_dkr_2_dockerignore_keeps_env_files_and_secrets_out_of_the_build() -> None:
    lines = DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
    for pattern in (".env", ".env.*", "secrets", ".git"):
        assert pattern in lines


def test_dkr_2_entrypoint_is_executable_and_stops_on_errors() -> None:
    assert ENTRYPOINT.stat().st_mode & stat.S_IXUSR
    lines = ENTRYPOINT.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "#!/bin/sh"
    assert "set -eu" in lines


def test_dkr_2_entrypoint_ends_by_handing_over_to_the_server() -> None:
    lines = [ln for ln in ENTRYPOINT.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert lines[-1] == "exec sakha serve --foreground"


def test_dkr_2_entrypoint_never_sets_the_listen_address_to_every_address() -> None:
    code = [
        line
        for line in ENTRYPOINT.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    ]
    assert "0.0.0.0" not in "\n".join(code)


def _docker_works() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=20).returncode == 0
    except OSError, subprocess.TimeoutExpired:
        return False


IMAGE = "sakha-test-build"


def _docker(*args: str, check: bool = True) -> str:
    done = subprocess.run(
        ["docker", *args], capture_output=True, text=True, check=check, timeout=900
    )
    return done.stdout.strip()


@pytest.mark.skipif(not _docker_works(), reason="Docker is not running here")
def test_dkr_1_and_2_and_7_image_builds_and_keeps_data_in_the_volume() -> None:
    volume = f"sakha-test-{uuid.uuid4().hex[:8]}"
    # A stand-in `sakha` on the tmpfs lets the entrypoint run without starting the server.
    stub = (
        "mkdir /tmp/bin && printf '#!/bin/sh\\necho started\\n' > /tmp/bin/sakha "
        "&& chmod +x /tmp/bin/sakha && PATH=/tmp/bin:$PATH /usr/local/bin/entrypoint.sh "
        "&& cat /data/.sakha/config.toml && ls -A /data"
    )
    # The default tmpfs is noexec, so the stand-in program above would not run.
    run = ["run", "--rm", "--read-only", "--tmpfs", "/tmp:exec", "-v", f"{volume}:/data"]
    try:
        _docker("build", "-t", IMAGE, str(ROOT))
        assert re.match(
            r"sakha \d", _docker("run", "--rm", "--entrypoint", "sakha", IMAGE, "--version")
        )
        assert _docker("run", "--rm", "--entrypoint", "id", IMAGE, "-u") == "10001"
        first = _docker(*run, "--entrypoint", "sh", IMAGE, "-c", stub)
        second = _docker(*run, "--entrypoint", "sh", IMAGE, "-c", stub)
        assert first == second
        assert re.search(r'^listen = "(10|172|192)\.', first, re.MULTILINE)
        assert first.splitlines()[-1] == ".sakha"
    finally:
        subprocess.run(["docker", "volume", "rm", "-f", volume], capture_output=True)
        subprocess.run(["docker", "rmi", "-f", IMAGE], capture_output=True)

"""Static checks of the shipped compose file and seccomp profile (no Docker needed)."""

import copy
import json
import re
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any, cast

import yaml
from hypothesis import given
from hypothesis import strategies as st

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "agentos-"
BAD_MOUNTS = ("/", "/etc", "/var/run", "/run", "/var/run/docker.sock")
# The only relaxations the owner approved, for the shell sandbox inside the container.
ALLOWED_UNCONFINED = ("apparmor=unconfined", "systempaths=unconfined")
KEY_LIKE = re.compile(r"sk-|gsk_|AIza|[A-Za-z0-9_\-]{32,}")
SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD", re.I)
NEEDED_BY_BWRAP = {"unshare", "clone", "clone3", "setns", "mount", "umount2", "pivot_root"}
MUST_DENY = {
    "ptrace",
    "bpf",
    "keyctl",
    "kexec_load",
    "init_module",
    "finit_module",
    "open_by_handle_at",
    "perf_event_open",
}


def port_problem(entry: Any) -> str | None:
    """Return why a port entry is not localhost-only on a non-80/443 port, or None."""
    if isinstance(entry, dict):
        long = cast(dict[str, Any], entry)
        host_ip = str(long.get("host_ip", ""))
        host, target = str(long.get("published", "")), str(long.get("target", ""))
    else:
        parts = re.sub(r"/\w+$", "", str(entry)).rsplit(":", 2)
        if len(parts) == 3:
            host_ip, host, target = parts
        elif len(parts) == 2:
            host_ip, host, target = "", parts[0], parts[1]
        else:
            host_ip, host, target = "", "", parts[0]
        host_ip = host_ip.strip("[]")
    if host_ip.strip("[]") not in ("127.0.0.1", "::1"):
        return f"port {entry!r} is not bound to localhost"
    if host in ("80", "443") or target in ("80", "443"):
        return f"port {entry!r} uses 80 or 443"
    return None


def check_compose(data: dict[str, Any]) -> list[str]:
    """List every way the compose document breaks the hardening rules."""
    problems: list[str] = []
    for name in (*data.get("networks", {}), *data.get("volumes", {})):
        spec: dict[str, Any] = (data.get("networks", {}) | data.get("volumes", {}))[name] or {}
        if not str(spec.get("name", "")).startswith(PREFIX):
            problems.append(f"{name} needs an explicit name starting with {PREFIX}")
    for svc_name, svc in data.get("services", {}).items():
        if not str(svc.get("container_name", "")).startswith(PREFIX):
            problems.append(f"{svc_name}: container_name must start with {PREFIX}")
        if not re.fullmatch(r"[1-9]\d*(:\d+)?", str(svc.get("user", ""))):
            problems.append(f"{svc_name}: user must be a numeric non-root uid")
        if svc.get("read_only") is not True:
            problems.append(f"{svc_name}: read_only must be true")
        if "ALL" not in svc.get("cap_drop", []):
            problems.append(f"{svc_name}: cap_drop must include ALL")
        if svc.get("cap_add"):
            problems.append(f"{svc_name}: cap_add must not be used")
        opts = [str(o) for o in svc.get("security_opt", [])]
        if not any(o.startswith("no-new-privileges") and not o.endswith("false") for o in opts):
            problems.append(f"{svc_name}: no-new-privileges missing")
        seccomp = [o for o in opts if o.startswith("seccomp")]
        if not seccomp or any("unconfined" in o for o in seccomp):
            problems.append(f"{svc_name}: a seccomp profile is required, not unconfined")
        for o in opts:
            if "unconfined" in o.lower() and o not in ALLOWED_UNCONFINED:
                problems.append(f"{svc_name}: {o} is not an accepted relaxation")
        if svc.get("privileged"):
            problems.append(f"{svc_name}: privileged is forbidden")
        if svc.get("network_mode") == "host":
            problems.append(f"{svc_name}: network_mode host is forbidden")
        for key in ("pid", "ipc", "userns_mode"):
            if svc.get(key) == "host":
                problems.append(f"{svc_name}: {key} host is forbidden")
        if not (
            svc.get("mem_limit")
            or svc.get("deploy", {}).get("resources", {}).get("limits", {}).get("memory")
        ):
            problems.append(f"{svc_name}: memory limit missing")
        if not svc.get("pids_limit"):
            problems.append(f"{svc_name}: pids_limit missing")
        for vol in svc.get("volumes", []):
            if isinstance(vol, dict):
                long = cast(dict[str, Any], vol)
                source, target = str(long.get("source", "")), str(long.get("target", ""))
            else:
                source, _, rest = str(vol).partition(":")
                target = rest.split(":")[0]
            if (
                "docker.sock" in source
                or PurePosixPath(source).as_posix() in BAD_MOUNTS
                or target in BAD_MOUNTS
            ):
                problems.append(f"{svc_name}: dangerous mount {vol!r}")
        for entry in svc.get("ports", []):
            if (problem := port_problem(entry)) is not None:
                problems.append(f"{svc_name}: {problem}")
        env = svc.get("environment", {})
        if isinstance(env, dict):
            pairs = [(str(k), str(v)) for k, v in cast(dict[Any, Any], env).items()]
        else:
            pairs = [(k, v) for k, _, v in (str(e).partition("=") for e in env)]
        for k, v in pairs:
            if v and (SECRET_NAME.search(str(k)) or KEY_LIKE.search(str(v))):
                problems.append(f"{svc_name}: environment {k} carries a secret value")
    if KEY_LIKE.search(yaml.safe_dump(data)):
        problems.append("a key-like value appears in the file")
    return problems


def real() -> dict[str, Any]:
    return yaml.safe_load((ROOT / "compose.yaml").read_text())


def broken(change: Callable[[dict[str, Any]], object]) -> list[str]:
    data = copy.deepcopy(real())
    change(data["services"]["agentos"])
    return check_compose(data)


def test_dkr_3_shipped_compose_has_no_problems() -> None:
    assert check_compose(real()) == []


def test_dkr_3_no_bind_mounts_by_default() -> None:
    vols = real()["services"]["agentos"]["volumes"]
    assert all(not v.startswith(("/", ".", "~")) for v in vols)


def test_dkr_3_keys_come_from_an_optional_env_file() -> None:
    svc = real()["services"]["agentos"]
    assert svc["env_file"] == [{"path": "./agentos.env", "required": False}]
    assert "environment" not in svc


def test_dkr_3_checker_rejects_weakened_settings() -> None:
    cases: dict[str, Callable[[dict[str, Any]], object]] = {
        "root user": lambda s: s.update(user="0"),
        "named user": lambda s: s.update(user="root"),
        "no user": lambda s: s.pop("user"),
        "writable root": lambda s: s.update(read_only=False),
        "caps kept": lambda s: s.pop("cap_drop"),
        "caps added": lambda s: s.update(cap_add=["SYS_ADMIN"]),
        "privs": lambda s: s.update(security_opt=["seccomp=./deploy/docker/seccomp.json"]),
        "privileged": lambda s: s.update(privileged=True),
        "host net": lambda s: s.update(network_mode="host"),
        "host pid": lambda s: s.update(pid="host"),
        "host ipc": lambda s: s.update(ipc="host"),
        "host userns": lambda s: s.update(userns_mode="host"),
        "no mem": lambda s: s.pop("mem_limit"),
        "no pids": lambda s: s.pop("pids_limit"),
        "unconfined": lambda s: s.update(
            security_opt=["no-new-privileges:true", "seccomp=unconfined"]
        ),
        "unconfined with a spelling twist": lambda s: s["security_opt"].append(
            "apparmor=Unconfined"
        ),
        "no seccomp": lambda s: s.update(security_opt=["no-new-privileges:true"]),
        "socket": lambda s: s["volumes"].append("/var/run/docker.sock:/var/run/docker.sock"),
        "host root": lambda s: s["volumes"].append(
            {"type": "bind", "source": "/", "target": "/host"}
        ),
        "etc": lambda s: s["volumes"].append("/etc:/etc:ro"),
        "all interfaces": lambda s: s.update(ports=["8765:8765"]),
        "port 443": lambda s: s.update(ports=["127.0.0.1:443:8765"]),
        "key in env": lambda s: s.update(environment={"OPENAI_API_KEY": "abc"}),
        "key-like value": lambda s: s.update(environment=["X=sk-abcdef"]),
        "bad name": lambda s: s.update(container_name="web"),
    }
    for label, change in cases.items():
        assert broken(change), label


def test_dkr_3_checker_rejects_unprefixed_network_and_volume_names() -> None:
    data = real()
    data["networks"]["agentos-net"]["name"] = "default"
    data["volumes"]["agentos-data"] = None
    assert len(check_compose(data)) == 2


@given(
    ip=st.sampled_from(["", "127.0.0.1", "::1", "0.0.0.0", "192.168.1.5"]),
    host=st.sampled_from(["80", "443", "8765", "9000"]),
    target=st.sampled_from(["80", "443", "8765"]),
)
def test_dkr_3_port_accepted_only_on_localhost_and_not_80_or_443(
    ip: str, host: str, target: str
) -> None:
    entry = (
        f"[{ip}]:{host}:{target}"
        if ip == "::1"
        else (f"{ip}:{host}:{target}" if ip else f"{host}:{target}")
    )
    accepted = port_problem(entry) is None
    assert accepted == (
        ip in ("127.0.0.1", "::1") and "80" not in (host, target) and "443" not in (host, target)
    )


def test_dkr_3_long_form_port_on_all_interfaces_is_rejected() -> None:
    assert port_problem({"target": 8765, "published": 8765, "host_ip": "0.0.0.0"})
    assert port_problem({"target": 8765, "published": 8765}) is not None
    assert port_problem({"target": 8765, "published": 8765, "host_ip": "127.0.0.1"}) is None


def seccomp_rules() -> tuple[dict[str, Any], dict[str, str]]:
    profile = json.loads((ROOT / "deploy/docker/seccomp.json").read_text())
    return profile, {n: r["action"] for r in profile["syscalls"] for n in r["names"]}


def test_dkr_5_seccomp_denies_dangerous_calls() -> None:
    profile, actions = seccomp_rules()
    assert profile["defaultAction"] in ("SCMP_ACT_ALLOW", "SCMP_ACT_ERRNO")
    for name in MUST_DENY:
        assert actions.get(name) == "SCMP_ACT_ERRNO", name


def test_dkr_5_seccomp_leaves_what_bubblewrap_needs() -> None:
    profile, actions = seccomp_rules()
    assert profile["defaultAction"] == "SCMP_ACT_ALLOW"
    for name in NEEDED_BY_BWRAP:
        assert actions.get(name) != "SCMP_ACT_ERRNO", name


def test_dkr_5_compose_relaxes_only_apparmor_and_systempaths_for_the_sandbox() -> None:
    opts = real()["services"]["agentos"]["security_opt"]
    assert {o for o in opts if "unconfined" in o} == set(ALLOWED_UNCONFINED)
    assert "seccomp=./deploy/docker/seccomp.json" in opts


def test_dkr_5_dockerfile_tells_the_runner_it_is_in_a_container() -> None:
    text = (ROOT / "Dockerfile").read_text()
    assert "AGENTOS_IN_CONTAINER=1" in text

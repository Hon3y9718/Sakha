import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.config import ConfigError, parse_config

BASE = 'model = "ollama:llama"\n[files]\nallowed = ["/work", "~/docs"]\n'


def parse(body: str):
    return parse_config(BASE + body)


def server(name: str = "files", **extra: str) -> str:
    lines = [f"[connectors.mcp.{name}]"]
    if "command" not in extra and "url" not in extra:
        extra = {"command": '["npx", "pkg@1.2.3"]', **extra}
    lines += [f"{k} = {v}" for k, v in extra.items()]
    return "\n".join(lines) + "\n"


def refused(body: str, key: str) -> None:
    with pytest.raises(ConfigError, match=key):
        parse(body)


def test_conn_2_no_connectors_is_the_default() -> None:
    assert parse_config('model = "ollama:llama"\n').connectors.mcp == {}


def test_conn_2_a_server_is_off_and_has_safe_defaults() -> None:
    one = parse(server()).connectors.mcp["files"]
    assert one.enabled is False
    assert one.command == ("npx", "pkg@1.2.3")
    assert one.url is None
    assert one.hosts == one.read == one.write == one.trusted_tools == ()
    assert one.secrets == {}
    assert one.timeout_secs == 60
    assert one.elicitation == "refuse"


def test_conn_2_all_keys_are_read() -> None:
    body = (
        "[connectors.mcp.files]\n"
        'url = "https://mcp.example.com/mcp"\n'
        "enabled = true\n"
        'hosts = ["mcp.example.com", "*.cdn.example.com", "api.example.com:8443"]\n'
        'read = ["/work/a"]\nwrite = ["~/docs/out"]\n'
        'secrets = { TOKEN = "Authorization" }\n'
        'timeout_secs = 600\ntrusted_tools = ["list_files"]\nelicitation = "allow"\n'
    )
    one = parse(body).connectors.mcp["files"]
    assert one.enabled
    assert one.url == "https://mcp.example.com/mcp"
    assert one.read == ("/work/a",)
    assert one.write == ("~/docs/out",)
    assert one.secrets == {"TOKEN": "Authorization"}
    assert one.timeout_secs == 600
    assert one.trusted_tools == ("list_files",)
    assert one.elicitation == "allow"


def test_conn_2_command_secret_goes_to_an_environment_variable() -> None:
    one = parse(server(secrets='{ GITHUB_TOKEN = "GH_TOKEN" }')).connectors.mcp["files"]
    assert one.secrets == {"GITHUB_TOKEN": "GH_TOKEN"}


@pytest.mark.parametrize(
    "extra",
    [
        {"command": '["npx", "pkg@1.2.3"]', "url": '"https://a.example.com"'},
        {"enabled": "true"} | {"command": "[]"},
        {"command": '"npx pkg@1.2.3"'},
        {"command": '["npx", ""]'},
        {"command": '[""]'},
        {"command": '["npx", "pkg"]'},
        {"command": '["python3", 1]'},
        {"url": '"http://a.example.com/mcp"'},
        {"url": '"https:///mcp"'},
        {"url": '"https://user@a.example.com/mcp"'},
        {"url": '"https://user:pw@a.example.com/mcp"'},
        {"url": '"https://a.example.com/mcp#x"'},
        {"url": '"ftp://a.example.com"'},
        {"url": '"https://a.example.com/\\nmcp"'},
        {"command": '["python3"]', "colour": '"red"'},
        {"command": '["python3"]', "enabled": '"yes"'},
        {"command": '["python3"]', "elicitation": '"ask"'},
        {"command": '["python3"]', "timeout_secs": "0"},
        {"command": '["python3"]', "timeout_secs": "601"},
        {"command": '["python3"]', "timeout_secs": "1.5"},
        {"command": '["python3"]', "hosts": '["bad host"]'},
        {"command": '["python3"]', "hosts": '["http://x.com"]'},
        {"command": '["python3"]', "trusted_tools": '["a b"]'},
        {"command": '["python3"]', "secrets": '{ "bad name" = "TOKEN" }'},
        {"command": '["python3"]', "secrets": '{ TOKEN = "lower" }'},
        {"url": '"https://a.example.com"', "secrets": '{ TOKEN = "bad header" }'},
        {"url": '"https://a.example.com"', "secrets": '{ TOKEN = "" }'},
    ],
)
def test_conn_2_a_bad_server_is_refused_naming_the_key(extra: dict[str, str]) -> None:
    with pytest.raises(ConfigError, match=r"connectors\.mcp\.files"):
        parse(server(**extra))


def test_conn_2_neither_command_nor_url_is_refused() -> None:
    refused("[connectors.mcp.files]\nenabled = true\n", r"connectors\.mcp\.files")


@pytest.mark.parametrize("name", ["google", "Bad", "has space", "a" * 33, "under_score"])
def test_conn_2_a_bad_connector_name_is_refused(name: str) -> None:
    refused(server(f'"{name}"'), r"connectors\.mcp")


@given(st.from_regex(r"[a-z0-9-]{1,32}", fullmatch=True).filter(lambda n: n != "google"))
def test_conn_2_any_valid_name_is_accepted(name: str) -> None:
    assert name in parse(server(f'"{name}"')).connectors.mcp


@given(st.integers(min_value=-5, max_value=700))
def test_conn_2_timeout_is_one_to_six_hundred(secs: int) -> None:
    body = server(timeout_secs=str(secs))
    if 1 <= secs <= 600:
        assert parse(body).connectors.mcp["files"].timeout_secs == secs
    else:
        with pytest.raises(ConfigError, match=r"connectors\.mcp\.files\.timeout_secs"):
            parse(body)


@pytest.mark.parametrize("key", ["read", "write"])
@pytest.mark.parametrize("folder", ["/work", "/work/sub/dir", "~/docs/x"])
def test_conn_2_folders_inside_files_allowed_are_accepted(key: str, folder: str) -> None:
    assert getattr(parse(server(**{key: f'["{folder}"]'})).connectors.mcp["files"], key)


@pytest.mark.parametrize("key", ["read", "write"])
@pytest.mark.parametrize(
    "folder", ["/other", "/workshop", "/work/../etc", "/", "/work/../../x", "relative"]
)
def test_conn_2_folders_outside_files_allowed_are_refused(key: str, folder: str) -> None:
    refused(server(**{key: f'["{folder}"]'}), rf"connectors\.mcp\.files\.{key}")


def test_conn_2_no_folder_is_inside_when_files_allowed_is_empty() -> None:
    with pytest.raises(ConfigError, match=r"connectors\.mcp\.files\.read"):
        parse_config('model = "ollama:llama"\n' + server(read='["/work"]'))


def test_conn_4_a_launcher_without_an_exact_version_is_refused() -> None:
    refused(server(command='["npx", "pkg"]'), r"connectors\.mcp\.files\.command")


def test_conn_2_a_key_like_header_or_value_is_refused_like_other_config() -> None:
    refused(server(command='["python3", "sk-abc"]'), r"connectors\.mcp\.files\.command")


def test_conn_2_when_the_whole_disk_is_allowed_every_folder_is_inside() -> None:
    text = 'model = "ollama:llama"\n[files]\nallowed = ["/"]\n' + server(write='["/any/where"]')
    assert parse_config(text).connectors.mcp["files"].write == ("/any/where",)

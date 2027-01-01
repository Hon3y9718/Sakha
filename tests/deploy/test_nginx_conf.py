"""PRX 6: the nginx files for the public address are TLS only and proxy to the local server."""

import re
from pathlib import Path

DEPLOY = Path(__file__).parents[2] / "docs" / "deploy"
SITE = (DEPLOY / "nginx-access.conf").read_text()
PROXY = (DEPLOY / "nginx-sakha-proxy.conf").read_text()


def code(text: str) -> str:
    return re.sub(r"#.*", "", text)


def blocks(text: str, head: str) -> list[str]:
    """The bodies of the brace blocks whose opening line starts with `head`, braces balanced."""
    found: list[str] = []
    for start in re.finditer(rf"^\s*{head}[^{{;]*\{{", text, re.MULTILINE):
        depth, i = 1, start.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        found.append(text[start.end() : i - 1])
    return found


def servers() -> list[str]:
    return blocks(code(SITE), "server")


def listens(server: str) -> list[str]:
    return re.findall(r"^\s*listen\s+([^;]+);", server, re.MULTILINE)


def test_prx_6_port_443_is_tls_and_nothing_serves_content_in_the_clear() -> None:
    tls = [s for s in servers() if any(spec.split()[0].endswith("443") for spec in listens(s))]
    assert tls
    for server in tls:
        assert all("ssl" in spec.split() for spec in listens(server))
        assert "ssl_certificate " in server
        assert re.search(r"ssl_protocols\s+TLSv1\.2 TLSv1\.3;", server)
    plain = [s for s in servers() if s not in tls]
    assert plain
    for server in plain:
        assert all(spec.split()[0].endswith("80") for spec in listens(server))
        assert "proxy_pass" not in server
        assert "include" not in server


def test_prx_6_plain_http_only_redirects_to_https_or_answers_the_certificate_check() -> None:
    [plain] = [s for s in servers() if any(spec.split()[0].endswith("80") for spec in listens(s))]
    locations = blocks(plain, "location")
    assert any(re.search(r"return\s+301\s+https://\$host\$request_uri;", b) for b in locations)
    others = [b for b in locations if "return 301" not in b]
    assert all("root" in b and "proxy_pass" not in b for b in others)


def proxy_targets() -> list[str]:
    return re.findall(r"proxy_pass\s+([^;]+);", code(SITE) + code(PROXY))


def test_prx_6_every_proxy_target_is_the_local_server_and_nothing_else() -> None:
    assert proxy_targets() == ["http://127.0.0.1:8765"]
    assert "0.0.0.0" not in code(SITE) + code(PROXY)
    assert not re.search(r"^\s*upstream\b", code(SITE) + code(PROXY), re.MULTILINE)


def test_prx_6_pairing_and_sign_in_paths_are_rate_limited() -> None:
    [tls] = [s for s in servers() if "ssl_certificate " in s]
    limited = {
        header: body
        for header in re.findall(r"^\s*location\s+([^{]+)\{", tls, re.MULTILINE)
        for body in blocks(tls, f"location\\s+{re.escape(header.strip())}")
    }
    assert "limit_req_zone" in code(SITE)
    for path in ("/pair", "/session", "/api/pair", "/login"):
        covering = [
            body
            for header, body in limited.items()
            if header.strip().startswith("~") and re.match(header.strip()[1:].strip(), path)
        ]
        assert covering, path
        assert all("limit_req zone=" in body for body in covering), path
    assert all("limit_req" in body for body in limited.values()), (
        "every location in the TLS server is limited"
    )

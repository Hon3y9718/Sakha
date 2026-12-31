#!/bin/sh
# Installs AgentOS from a release: checks the wheel against SHA256SUMS first, then `uv tool install`.
#
#   sh install.sh [--version X.Y.Z] [--base URL_OR_FOLDER]
#
# --version  default AGENTOS_VERSION, else the constant below.
# --base     default AGENTOS_RELEASE_BASE, else the GitHub release for that version. A local
#            folder holding the wheel and SHA256SUMS works too (used by the tests).
# Needs no root rights. Writes only under ~/.local. Reads no secrets, does not touch ~/.agentos, sends no data.
# Everything sits in one function, called on the last line, so a cut-off download runs nothing.

main() {
    default_version="0.0.1"
    version="${AGENTOS_VERSION:-$default_version}"
    base="${AGENTOS_RELEASE_BASE:-}"

    while [ $# -gt 0 ]; do
        case "$1" in
            --version) version="${2:?--version needs a value}"; shift 2 ;;
            --base) base="${2:?--base needs a value}"; shift 2 ;;
            *) echo "install.sh: unknown option $1" >&2; return 2 ;;
        esac
    done
    case "$version" in
        *[!0-9a-zA-Z.]* | "") echo "install.sh: bad version: $version" >&2; return 2 ;;
    esac
    if [ -z "$base" ]; then
        base="https://github.com/Sakha-AI/Sakha/releases/download/v$version/"
    fi
    case "$base" in
        https://*) remote=1 ;;
        http://*) echo "install.sh: refusing a plain http address: $base" >&2; return 2 ;;
        *) remote=0 ;;
    esac
    base="${base%/}"
    wheel="agentos-$version-py3-none-any.whl"

    # Everything lands under ~/.local, including uv's own files.
    local_dir="$HOME/.local"
    export XDG_DATA_HOME="$local_dir/share" XDG_CACHE_HOME="$local_dir/cache"
    export XDG_STATE_HOME="$local_dir/state"
    export UV_TOOL_DIR="$local_dir/share/uv/tools" UV_TOOL_BIN_DIR="$local_dir/bin"
    export UV_CACHE_DIR="$local_dir/cache/uv" UV_PYTHON_INSTALL_DIR="$local_dir/share/uv/python"
    export UV_NO_MODIFY_PATH=1 UV_INSTALL_DIR="$local_dir/bin"
    mkdir -p "$local_dir/bin" "$local_dir/tmp" || return 1
    original_path="$PATH"
    PATH="$local_dir/bin:$PATH"

    echo "This will:"
    if ! command -v uv >/dev/null 2>&1; then
        echo "  - install uv from https://astral.sh/uv (it is not installed yet)"
    fi
    echo "  - fetch $wheel and SHA256SUMS from $base"
    echo "  - check the wheel's SHA-256 against SHA256SUMS, and stop if it differs"
    echo "  - install AgentOS $version with uv under $local_dir (no root rights, nothing else is touched)"

    work="$(TMPDIR="$local_dir/tmp" mktemp -d)" || return 1
    trap 'rm -rf "$work"' EXIT INT TERM

    fetch() {
        if [ "$remote" = 1 ]; then
            curl -fsSL --proto '=https' --proto-redir '=https' -o "$work/$1" "$base/$1"
        else
            cp "$base/$1" "$work/$1"
        fi
    }

    if ! command -v uv >/dev/null 2>&1; then
        curl -fsSL --proto '=https' --proto-redir '=https' -o "$work/uv-install.sh" \
            https://astral.sh/uv/install.sh || { echo "install.sh: could not download uv" >&2; return 1; }
        sh "$work/uv-install.sh" >/dev/null || { echo "install.sh: the uv installer failed" >&2; return 1; }
    fi

    fetch "$wheel" || { echo "install.sh: could not get $wheel from $base" >&2; return 1; }
    fetch SHA256SUMS || { echo "install.sh: could not get SHA256SUMS from $base" >&2; return 1; }

    expected="$(awk -v f="$wheel" '$2 == f || $2 == "*" f { print $1 }' "$work/SHA256SUMS")"
    if command -v sha256sum >/dev/null 2>&1; then
        actual="$(sha256sum "$work/$wheel" | awk '{ print $1 }')"
    else
        actual="$(shasum -a 256 "$work/$wheel" | awk '{ print $1 }')"
    fi
    if [ -z "$expected" ]; then
        echo "install.sh: $wheel is not listed in SHA256SUMS. Nothing was installed." >&2
        return 1
    fi
    if [ "$expected" != "$actual" ]; then
        echo "install.sh: the checksum of $wheel does not match SHA256SUMS." >&2
        echo "  expected $expected" >&2
        echo "  got      $actual" >&2
        echo "Nothing was installed." >&2
        return 1
    fi

    uv tool install --force "$work/$wheel" >/dev/null || { echo "install.sh: uv could not install the wheel" >&2; return 1; }
    installed="$("$local_dir/bin/agentos" --version 2>/dev/null)" || installed="AgentOS $version"
    echo "Installed: $installed"
    case ":$original_path:" in
        *":$local_dir/bin:"*) ;;
        *) echo "Add $local_dir/bin to your PATH to run agentos." ;;
    esac
}

main "$@"

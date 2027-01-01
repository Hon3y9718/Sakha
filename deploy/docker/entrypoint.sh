#!/bin/sh
# Starts the headless server in the container.
#
# The server refuses 0.0.0.0 and public addresses, and Docker publishes a port to the container's
# own private address (not its loopback), so on every start the config's [server] listen is set
# to that address. The first start in an empty volume also writes the default config.toml.
# Provider keys come from the environment (see the Dockerfile); none are kept here.
set -eu

python -I - "${AGENTOS_HOME:?AGENTOS_HOME is not set}" <<'PY'
import socket
import sys
import tomllib
from pathlib import Path

from agentos.cli.home import CONFIG_NAME, HomeError, parse_home_config, prepare_home, starting_config
from agentos.core.config import ConfigError
from agentos.store.configfile import replace_config, with_value

home = Path(sys.argv[1])
try:
    address = socket.gethostbyname(socket.gethostname())
    prepare_home(home)
    old = starting_config(home)
    new = with_value(old, ("server", "listen"), address)
    parse_home_config(home, new)
    if new != old or not (home / CONFIG_NAME).exists():
        replace_config(home / CONFIG_NAME, old, new, ("server", "listen"))
except (OSError, HomeError, ConfigError, tomllib.TOMLDecodeError) as error:
    sys.exit(f"cannot set the listen address in {home / CONFIG_NAME}: {error}")
PY

exec agentos serve --foreground

#!/bin/bash
# One throwaway container, `sakha-test`, with Sakha installed from the release script, to test by hand.
# Usage: scripts/container_test.sh up --version X [--dry-run]
#        scripts/container_test.sh down [--dry-run]
# It creates and removes only that one container. It mounts nothing and prunes nothing.
set -euo pipefail

NAME=sakha-test
IMAGE=node:22-bookworm
PORT=18765
RELEASES=https://github.com/Sakha-AI/Sakha/releases

refuse() {
  echo "container_test: $1" >&2
  echo "usage: container_test.sh up --version X [--dry-run] | down [--dry-run]" >&2
  exit 2
}

[ $# -ge 1 ] || refuse "say up or down"
command=$1
shift
case $command in up | down) ;; *) refuse "unknown command: $command" ;; esac

dry=0
version=
while [ $# -gt 0 ]; do
  case $1 in
    --dry-run) dry=1 ;;
    --version)
      [ "$command" = up ] || refuse "--version is only for up"
      [ $# -ge 2 ] || refuse "--version needs a value"
      version=$2
      shift
      [[ $version =~ ^[0-9A-Za-z.+-]+$ ]] || refuse "a version is letters, digits and . + - only"
      ;;
    *) refuse "unknown option: $1" ;;
  esac
  shift
done

if [ "$command" = up ]; then
  [ -n "$version" ] || refuse "up needs --version (GitHub has no latest release while releases are pre-releases)"
fi

docker_run() {
  if [ "$dry" = 1 ]; then echo "docker $*"; else docker "$@"; fi
}

if [ "$command" = down ]; then
  docker_run rm -f "$NAME"
  exit 0
fi

if [ "$dry" = 0 ] && [ -n "$(docker ps -a --filter "name=^${NAME}\$" --quiet)" ]; then
  echo "container_test: $NAME already exists; run '$0 down' first" >&2
  exit 1
fi

url=$RELEASES/download/v$version/install.sh

docker_run run -d --name "$NAME" --hostname "$NAME" -p "127.0.0.1:$PORT:8765" "$IMAGE" sleep infinity
docker_run exec -u root "$NAME" sh -c \
  'apt-get update -qq && apt-get install -y -qq --no-install-recommends bubblewrap socat ripgrep git curl ca-certificates'
docker_run exec -u node -w /home/node -e HOME=/home/node "$NAME" sh -c \
  "curl -fsSL $url -o install.sh && sh install.sh"
echo "Open a shell:  docker exec -it -u node $NAME bash"
echo "Then run:      export PATH=\$HOME/.local/bin:\$PATH; sakha --version"
echo "Web port:      http://127.0.0.1:$PORT (once the server runs inside)"
echo "Remove it:     $0 down"

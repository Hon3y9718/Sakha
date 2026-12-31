#!/bin/sh
# Fails unless the tagged commit ($GITHUB_SHA) is already on origin/main.
if ! git merge-base --is-ancestor "$GITHUB_SHA" origin/main; then
  echo "The tagged commit is not on main, so it will not be released." >&2
  exit 1
fi

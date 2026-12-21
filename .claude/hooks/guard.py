#!/usr/bin/env python3
"""PreToolUse guard for AgentOS: blocks git commit and git push (exit 2, reason on stderr)."""
import json
import re
import sys

# git, then any global options (-C path, -c key=value, --flag), then the commit or push subcommand.
GIT_WRITE = re.compile(r"\bgit(\s+(-[cC]\s+\S+|--?[\w-]+(=\S+)?))*\s+(commit|push)\b")


def main():
    data = json.load(sys.stdin)
    if data.get("tool_name") != "Bash":
        return
    if GIT_WRITE.search((data.get("tool_input") or {}).get("command", "")):
        print("Blocked by AgentOS guard: git commit and git push are not allowed. "
              "Ask the user to commit.", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()

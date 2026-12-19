#!/usr/bin/env python3
"""PreToolUse guard for AgentOS.

Asks the user to approve (permission prompt):
- edits or overwrites of existing test, eval case and fixture files
- adding skip/xfail markers (pytest, unittest, node:test, dart) anywhere
- shell commands that modify protected test paths

Blocks outright (exit 2, reason on stderr):
- git commit / git push
"""
import json
import os
import re
import sys

PROTECTED = [
    re.compile(r"(^|/)tests?/"),            # tests/ (pytest, node:test), Dart test/
    re.compile(r"(^|/)conftest\.py$"),      # pytest fixtures
    re.compile(r"\.test\.(js|mjs)$"),       # node:test files
    re.compile(r"_tests?\.(py|dart|js|mjs)$"),  # foo_test.py, foo_test.dart
    re.compile(r"(^|/)test_[^/]*\.py$"),    # pytest files
    re.compile(r"(^|/)evals/(cases|fixtures)/"),
]

SKIP_MARKERS = [
    re.compile(r"pytest\.mark\.(skip|skipif|xfail)"),
    re.compile(r"pytest\.(skip|xfail)\s*\("),
    re.compile(r"unittest\.(skip|skipIf|skipUnless|expectedFailure)"),
    re.compile(r"\b(test|it|describe)\.(skip|todo)\s*\("),
    re.compile(r"\bskip:\s*(true|['\"])"),
]

GIT_WRITE = re.compile(r"\bgit\b[^;&|\n]*\b(commit|push)\b")
SHELL_WRITE = re.compile(r"(\bsed\s+-i|\bperl\s+-i|>|\btee\b|\bmv\b|\brm\b|\bcp\b|\btruncate\b|\bgit\s+(checkout|restore)\b)")


def block(msg):
    print(f"Blocked by AgentOS guard: {msg}", file=sys.stderr)
    sys.exit(2)


def ask(msg):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "ask",
        "permissionDecisionReason": f"AgentOS guard: {msg}",
    }}))
    sys.exit(0)


def rel(path, root):
    path = os.path.abspath(os.path.join(root, path))
    return os.path.relpath(path, root).replace(os.sep, "/")


def is_protected(path):
    return any(p.search(path) for p in PROTECTED)


def main():
    data = json.load(sys.stdin)
    tool = data.get("tool_name", "")
    inp = data.get("tool_input", {}) or {}
    root = os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or os.getcwd()

    if tool == "Bash":
        cmd = inp.get("command", "")
        if GIT_WRITE.search(cmd):
            block("git commit and git push are not allowed. Ask the user to commit.")
        if SHELL_WRITE.search(cmd):
            for token in re.split(r"[\s;&|<>'\"]+", cmd):
                if token and is_protected(token.lstrip("./")):
                    ask(f"shell command changes test file {token}. Approve only if the test itself is wrong.")
        return

    path = inp.get("file_path") or inp.get("notebook_path")
    if not path:
        return
    r = rel(path, root)

    if tool == "Write":
        texts = [inp.get("content", "")]
    elif tool == "MultiEdit":
        texts = [e.get("new_string", "") for e in inp.get("edits", [])]
    else:
        texts = [inp.get("new_string", "") or inp.get("new_source", "")]
    text = "\n".join(t or "" for t in texts)

    if any(m.search(text) for m in SKIP_MARKERS):
        ask(f"adds a skip/ignore marker in {r}. Approve only if skipping is intended.")
    if is_protected(r) and os.path.exists(os.path.join(root, r)):
        ask(f"changes existing test file {r}. Approve only if the test itself is wrong, "
            "not to make code pass.")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""PreToolUse guard for AgentOS: keeps the agent's git and gh commands off `main`.

Commits, merges and pushes are allowed on other branches. Anything that would change `main`,
force a push, delete a remote branch, push a secret or call GitHub in an unlisted way is refused
(exit 2, reason on stderr). It is a guardrail for an honest agent; the real wall is GitHub's
branch protection on `main`.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable

PROTECTED = {"main", "master"}
CHANGES_BRANCH = {"commit", "merge", "rebase", "cherry-pick", "am", "revert", "reset", "pull"}
PUSH_FLAGS = {"-u", "--set-upstream", "-q", "--quiet", "-v", "--verbose", "-n", "--dry-run"}
GH_ALLOWED = {
    ("pr", "create"), ("pr", "view"), ("pr", "list"), ("pr", "diff"), ("pr", "review"),
    ("pr", "comment"), ("pr", "checks"), ("pr", "status"), ("pr", "edit"), ("pr", "ready"),
    ("pr", "close"), ("pr", "merge"), ("repo", "view"), ("auth", "status"),
    ("issue", "view"), ("issue", "list"), ("run", "view"), ("run", "list"),
    ("workflow", "run"),
}
MUTATION_INPUTS = {"ref", "targets", "max_children", "os"}
MUTATION_RUNS_AT_ONCE = 3
SHELLS = {"sh", "bash", "zsh"}
WRAPPERS = {"env", "command", "exec", "nohup", "time", "nice"}  # run the next word as a command
KEY_TEXT = re.compile(
    r"sk-[A-Za-z0-9]{20,}|sk-(proj|ant)-[\w-]{20,}|gsk_\w{40,}|tgp_v1_[\w-]{30,}"
    r"|AIza[0-9A-Za-z_-]{35}|gh[opsu]_[A-Za-z0-9]{30,}|github_pat_\w{40,}"
    r"|xox[baprs]-[\w-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)
KEY_FILE = re.compile(
    r"(^|/)(\.env(\.(?!example$).*)?|id_(rsa|ed25519)|.*\.(pem|key|p12|keychain|keychain-db))$"
)


def words(command: str) -> list[list[str]]:
    """The command split into simple commands (at ; & | and newlines), quotes kept whole."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        tokens = command.split()
    simple: list[list[str]] = [[]]
    skip = False  # the word after a bare redirect such as `>` is its target, not an argument
    for token in tokens:
        if set(token) <= set(";&|()\n"):
            simple.append([])
            skip = False
        elif skip:
            skip = False
        elif re.fullmatch(r"\d*[<>]+", token):
            skip = True
        elif not re.match(r"\d*[<>]", token):
            simple[-1].append(token)
    return [part for part in simple if part]


def check(
    command: str,
    branch: str,
    pr_base: Callable[[list[str]], str | None] = lambda args: None,
    pushed: Callable[[], str | None] = lambda: None,
    branch_of: Callable[[str], str] | None = None,
    live_runs: Callable[[], int | None] = lambda: None,
) -> str | None:
    """Why the command is refused, or None. `branch` is the checked-out branch.

    `branch_of(path)` names the branch checked out in another folder (after `cd` or `git -C`).
    `live_runs()` counts the mutation runs queued or running on GitHub, or None if unknown.
    """
    here = branch
    for part in words(command):
        part = bare(part)
        if not part:
            continue
        program = os.path.basename(part[0])
        flags = [i for i, a in enumerate(part) if i and re.fullmatch(r"-[a-z]*c[a-z]*", a)]
        if program == "cd" and len(part) > 1 and branch_of:
            here = branch_of(part[1])
            reason = None
        elif program in SHELLS and flags and flags[0] + 1 < len(part):
            reason = check(part[flags[0] + 1], here, pr_base, pushed, branch_of, live_runs)
        elif program == "git":
            reason = git(part[1:], here, pushed, branch_of)
        elif program == "gh":
            reason = gh(part[1:], pr_base, live_runs)
        else:
            reason = None
        if reason:
            return reason
    return None


def bare(part: list[str]) -> list[str]:
    """The command with leading `VAR=x` words and wrappers such as `env` or `nohup` removed."""
    while part:
        if re.fullmatch(r"\w+=.*", part[0]):
            part = part[1:]
        elif os.path.basename(part[0]) in WRAPPERS:
            part = part[1:]
            while part and part[0].startswith("-"):
                part = part[1:]
        else:
            break
    return part


def subcommand(args: list[str]) -> tuple[str, list[str]]:
    """The git subcommand and its arguments, after any global options."""
    index = 0
    while index < len(args) and args[index].startswith("-"):
        index += 2 if args[index] in ("-C", "-c") else 1
    return (args[index], args[index + 1 :]) if index < len(args) else ("", [])


def git(
    args: list[str],
    branch: str,
    pushed: Callable[[], str | None],
    branch_of: Callable[[str], str] | None = None,
) -> str | None:
    for i, arg in enumerate(args[:-1]):
        if arg == "-c" and args[i + 1].lower().startswith("alias."):
            return "git aliases are not allowed here"
        if arg == "-C" and branch_of:
            branch = branch_of(args[i + 1])
    sub, rest = subcommand(args)
    if sub in CHANGES_BRANCH and branch in PROTECTED:
        return f"git {sub} is not allowed on {branch}: it changes only through a pull request the user merges"
    if sub in ("checkout", "switch") and PROTECTED & set(rest):
        return "do not check out main: the user merges into it through a pull request"
    if sub in ("branch", "update-ref", "symbolic-ref") and any(
        a in PROTECTED or a.endswith(tuple(f"/{name}" for name in PROTECTED)) for a in rest
    ):
        return "do not move, rename or delete main"
    if sub == "push":
        return push(rest, branch) or pushed()
    return None


def push(args: list[str], branch: str) -> str | None:
    for flag in (a for a in args if a.startswith("-")):
        if flag not in PUSH_FLAGS:
            return f"git push {flag} is not allowed (no forced, deleting or mirroring pushes)"
    places = [a for a in args if not a.startswith("-")]
    if places and places[0] != "origin":
        return "push only to origin"
    targets = places[1:] or [branch]
    for spec in targets:
        if spec.startswith("+"):
            return "forced pushes are not allowed"
        if spec.startswith(":"):
            return "deleting a remote branch is not allowed"
        if "*" in spec:
            return "wildcard pushes are not allowed"
        destination = spec.split(":")[-1].removeprefix("refs/heads/").removeprefix("heads/")
        if destination.startswith("refs/"):
            return "push only plain branch names"
        if destination == "HEAD":
            destination = branch
        if not destination or destination.lower() in PROTECTED:
            return "only a pull request changes main; push a branch and open one"
    return None


def mutation_run(args: list[str], live_runs: Callable[[], int | None]) -> str | None:
    """Only `gh workflow run mutation.yml -f key=value ...` with known keys, 3 runs at most."""
    if args[:3] != ["workflow", "run", "mutation.yml"]:
        return "only the mutation.yml workflow may be started"
    rest = args[3:]
    for flag, pair in zip(rest[0::2], rest[1::2], strict=False):
        if flag not in {"-f", "--raw-field"} or pair.partition("=")[0] not in MUTATION_INPUTS:
            return f"mutation.yml takes only -f with {', '.join(sorted(MUTATION_INPUTS))}"
    if len(rest) % 2:
        return "mutation.yml takes only -f key=value pairs"
    live = live_runs()
    if live is None:
        return "could not count the mutation runs on GitHub"
    if live >= MUTATION_RUNS_AT_ONCE:
        return f"{live} mutation runs are already queued or running (3 at most)"
    return None


def gh(
    args: list[str],
    pr_base: Callable[[list[str]], str | None],
    live_runs: Callable[[], int | None] = lambda: None,
) -> str | None:
    plain = [a for a in args if not a.startswith("-")]
    if tuple(plain[:2]) not in GH_ALLOWED:
        return f"gh {' '.join(plain[:2])} is not on the allowed list"
    if plain[:2] == ["workflow", "run"]:
        return mutation_run(args, live_runs)
    if plain[:2] == ["auth", "status"] and ("-t" in args or "--show-token" in args):
        return "do not print the token"
    if plain[:2] == ["pr", "merge"]:
        base = pr_base(plain[2:])
        if base is None or base in PROTECTED:
            return "a pull request into main is merged by the user, not here"
    return None


def pushed_secrets(cwd: str) -> str | None:
    """A reason if the commits about to be pushed add a secret file or key-like text."""
    def git_out(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", cwd, *args], capture_output=True, text=True, check=False
        ).stdout

    for name in git_out("log", "--name-only", "--format=", "HEAD", "--not", "--remotes").split("\n"):
        if name and KEY_FILE.search(name):
            return f"the push would add {name}, which looks like a secret file"
    current = ""
    for line in git_out("log", "-p", "--format=", "HEAD", "--not", "--remotes").split("\n"):
        if line.startswith("+++ "):
            current = line[6:]
        elif line.startswith("+") and not current.startswith("tests/") and KEY_TEXT.search(line):
            return f"the push would add text that looks like a key to {current}"
    return None


def main() -> None:
    data = json.load(sys.stdin)
    if data.get("tool_name") != "Bash":
        return
    command = (data.get("tool_input") or {}).get("command", "")
    cwd = data.get("cwd") or os.getcwd()
    named = subprocess.run(
        ["git", "-C", cwd, "rev-parse", "--abbrev-ref", "HEAD"],
        capture_output=True, text=True, check=False,
    ).stdout.strip()
    branch = named if named and named != "HEAD" else "main"  # unknown counts as main

    def pr_base(args: list[str]) -> str | None:
        program = shutil.which("gh") or "/opt/homebrew/bin/gh"
        try:
            view = subprocess.run(
                [program, "pr", "view", *args, "--json", "baseRefName", "--jq", ".baseRefName"],
                cwd=cwd, capture_output=True, text=True, check=False,
            )
        except OSError:
            return None
        if view.returncode != 0:
            print(f"gh could not read the pull request: {view.stderr.strip()[:200]}", file=sys.stderr)
        return view.stdout.strip() if view.returncode == 0 and view.stdout.strip() else None

    def live_runs() -> int | None:
        program = shutil.which("gh") or "/opt/homebrew/bin/gh"
        try:
            listed = subprocess.run(
                [program, "run", "list", "--workflow", "mutation.yml", "--limit", "30",
                 "--json", "status", "--jq", '[.[] | select(.status != "completed")] | length'],
                cwd=cwd, capture_output=True, text=True, check=False,
            )
        except OSError:
            return None
        return int(listed.stdout) if listed.returncode == 0 and listed.stdout.strip().isdigit() else None

    def branch_of(path: str) -> str:
        found = subprocess.run(
            ["git", "-C", os.path.join(cwd, os.path.expanduser(path)), "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, check=False,
        ).stdout.strip()
        return found if found and found != "HEAD" else "main"  # unknown counts as main

    reason = check(command, branch, pr_base, lambda: pushed_secrets(cwd), branch_of, live_runs)
    if reason:
        print(f"Blocked by AgentOS guard: {reason}.", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()

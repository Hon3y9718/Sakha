"""Reads a shell command line and gives it a risk tier.

The reader is strict: anything it cannot read with certainty is UNCLEAR, which asks like
tier 1 but can never be trusted. It only chooses between asking and not asking; it is not
a security boundary (the sandbox is).
"""

from __future__ import annotations

import re
import shlex
import unicodedata
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from enum import IntEnum

MAX_LINE = 2000


class Tier(IntEnum):
    """Risk of a command line. Higher is riskier; `UNCLEAR` asks like PROJECT."""

    READ_ONLY = 0
    PROJECT = 1
    NETWORK = 2
    DESTRUCTIVE = 3
    FORBIDDEN = 4
    UNCLEAR = 5


@dataclass(frozen=True, slots=True)
class Risk:
    """The tier of a line, a short reason, and the simple commands it was read into."""

    tier: Tier
    reason: str
    commands: tuple[tuple[str, ...], ...]


@dataclass(frozen=True, slots=True)
class _Spec:
    """The options and operands that keep a tier 0 command read-only."""

    options: frozenset[str] | None  # None: every option is read-only
    clusters: bool = False  # short options may be joined, as in -la
    globs: bool = False  # an unquoted glob cannot turn into an option
    operands: int | None = None


_Word = tuple[str, bool]  # text, and whether it had an unquoted glob character
_Verdict = tuple[Tier, str]


def _o(options: str) -> frozenset[str]:
    return frozenset(options.split())


_ANY = _Spec(None, globs=True)
_READ: dict[str, _Spec] = {
    **dict.fromkeys(
        ("ls", "cat", "head", "tail", "wc", "grep", "diff", "stat", "echo", "pwd", "which"), _ANY
    ),
    "sort": _Spec(_o("-r -n -u -k -t -f -h -V -b -d -i -s -g -z --reverse --numeric-sort"), True),
    "uniq": _Spec(_o("-c -d -u -i -f -s -w -z"), True, operands=1),
    "file": _Spec(_o("-b -i -L -h -s -I --brief --mime --mime-type"), True),
    "tree": _Spec(
        _o("-a -d -L -f -i -p -s -h -u -g -D -F -q -N -n -C -t -r -I -P --noreport"), True
    ),
    "rg": _Spec(
        _o(
            "-i -n -l -c -w -v -F -S -s -t -T -g -A -B -C -e -m -o -H -N --hidden --glob --type"
            " --files --count --line-number --ignore-case --files-with-matches --word-regexp"
            " --invert-match --fixed-strings --smart-case --max-count --context --no-heading"
            " --heading --color --no-ignore --only-matching"
        ),
        True,
    ),
    "find": _Spec(
        _o(
            "-name -iname -type -maxdepth -mindepth -path -ipath -regex -size -mtime -mmin"
            " -newer -perm -user -group -empty -print -print0 -not -prune -o -a -L -H -P"
        )
    ),
    "git status": _Spec(
        _o("-s -b --short --branch --porcelain --ignored -uno -uall -unormal --no-color"), True
    ),
    "git diff": _Spec(
        _o(
            "--stat --name-only --name-status --cached --staged --no-color --color -w --shortstat"
            " --numstat -p --patch --no-ext-diff --summary --check --minimal --word-diff"
            " --diff-filter"
        ),
        True,
    ),
    "git log": _Spec(
        _o(
            "--oneline --graph --stat --name-only --name-status --decorate --all --no-color"
            " --color -p --patch -n --max-count --since --until --author --grep --pretty"
            " --format --abbrev-commit --no-merges --merges --reverse --first-parent --date"
            " --follow --skip --shortstat --numstat"
        ),
        True,
    ),
    "git show": _Spec(
        _o(
            "--stat --name-only --name-status --no-color --color -s --oneline --pretty --format"
            " --patch -p --no-patch --summary --abbrev-commit"
        ),
        True,
    ),
    "git branch": _Spec(
        _o("-a -r -v -vv -l --list --show-current --all --remotes --verbose --no-color --color"),
        True,
        operands=0,
    ),
    "git rev-parse": _Spec(
        _o(
            "--show-toplevel --abbrev-ref --short --git-dir --is-inside-work-tree --verify"
            " --show-prefix --git-common-dir --show-cdup --is-bare-repository -q --quiet"
            " --symbolic-full-name --absolute-git-dir"
        ),
        True,
    ),
    "git ls-files": _Spec(
        _o(
            "-c -o -m -d -s -z -i --cached --others --modified --deleted --exclude-standard"
            " --stage --full-name --error-unmatch --ignored"
        ),
        True,
    ),
}

_P, _N, _D, _F, _U = Tier.PROJECT, Tier.NETWORK, Tier.DESTRUCTIVE, Tier.FORBIDDEN, Tier.UNCLEAR

# Known commands by name, or "name subcommand". A command not here (or in _READ) is unknown.
_TIERS: dict[str, Tier] = {
    **dict.fromkeys(
        ("pytest", "python", "make", "node", "mkdir", "touch", "cp", "mv", "git add", "git commit"),
        _P,
    ),
    **dict.fromkeys(("git checkout", "git switch", "git restore", "git stash", "git merge"), _P),
    **dict.fromkeys(("git tag", "git reset", "uv run", "npm test", "npm run"), _P),
    **dict.fromkeys(("curl", "wget", "ssh", "scp", "rsync", "nc", "ncat", "telnet", "brew"), _N),
    **dict.fromkeys(("gh", "ftp", "sftp", "ping", "dig", "nslookup"), _N),
    **dict.fromkeys(("pip", "git fetch", "git pull", "git clone", "git ls-remote"), _N),
    **dict.fromkeys(("cargo install", "cargo add", "cargo publish", "cargo update"), _N),
    **dict.fromkeys(("go get", "go install"), _N),
    **dict.fromkeys(("rm", "rmdir", "chmod", "chown", "kill", "pkill", "killall", "sudo"), _D),
    **dict.fromkeys(("launchctl", "osascript", "shutdown", "reboot", "git push", "git clean"), _D),
    **dict.fromkeys(("unlink", "shred", "truncate", "chgrp", "chflags", "crontab", "defaults"), _D),
    **dict.fromkeys(("open", "su", "doas", "passwd", "mount", "umount", "networksetup"), _D),
    **dict.fromkeys(("systemsetup", "nvram", "csrutil", "tccutil", "pmset"), _D),
    **dict.fromkeys(("dd", "fdisk", "mkfs"), _F),
    **dict.fromkeys(("diskutil eraseDisk", "diskutil eraseVolume", "diskutil partitionDisk"), _F),
    **dict.fromkeys(("diskutil secureErase", "diskutil zeroDisk", "diskutil randomDisk"), _F),
    **dict.fromkeys(
        ("security dump-keychain", "security export", "security find-generic-password"), _F
    ),
    "security find-internet-password": _F,
}
# Tier of a subcommand that is not in _TIERS, for commands that have subcommands.
_DEFAULT_SUB: dict[str, Tier] = {
    "git": _U,
    "uv": _N,
    "npm": _N,
    "cargo": _P,
    "go": _P,
    "diskutil": _D,
    "security": _D,
}
# Options that make a known command riskier, by "name subcommand" and option.
_FLAGS: dict[tuple[str, str], Tier] = {
    **dict.fromkeys(
        (("find", "-exec"), ("find", "-execdir"), ("find", "-ok"), ("find", "-okdir")), _U
    ),
    ("find", "-delete"): _D,
    ("git reset", "--hard"): _D,
}
# Commands that run the rest of their words as a command: key and how many words to skip.
_WRAPPERS = {"uv run": 2, "sudo": 1, "doas": 1}
# Commands whose saved rule also names what they run: `uv run pytest`, not all of `uv run`.
_RUNNERS = frozenset(("uv run", "npm run"))
_RULE_WORD = r"[A-Za-z0-9._+][A-Za-z0-9._+-]*"
# A saved rule: one to three plain words, as in `pytest` or `git add`. The config uses it too.
RULE_PATTERN = rf"{_RULE_WORD}( {_RULE_WORD}){{0,2}}"
MAX_RULE_CHARS = 64
_UNCLEAR_COMMANDS = frozenset(
    (
        *("eval", "source", ".", "exec", "alias", "function", "command", "builtin"),
        *("env", "xargs", "nohup", "nice", "timeout", "watch", "setsid", "sed", "awk"),
        *("export", "unset", "set", "declare", "typeset", "local", "readonly", "trap", "shopt"),
        *("enable", "hash", "caffeinate", "arch", "script", "stdbuf", "chroot", "flock"),
        *("unbuffer", "xcrun", "ionice", "taskset", "chrt", "runuser", "setpriv", "firejail"),
        *("sandbox-exec", "systemd-run", "busybox", "strace", "ltrace", "fakeroot", "parallel"),
        *("screen", "tmux", "entr"),
    )
)
# Shell keywords: never a command name, so a part that starts with one is unclear.
_RESERVED = _o(
    "if then elif else fi for while until do done case esac select coproc function time ! [[ ]]"
)
# Words that never become a saved rule: they run or hide other commands.
_NO_RULE = _RESERVED | _UNCLEAR_COMMANDS | {w for w in _WRAPPERS if " " not in w}
# Interpreters run code given on the command line with one of these short options.
_INLINE = {
    "sh": "c",
    "bash": "c",
    "zsh": "c",
    "dash": "c",
    "python": "c",
    "node": "ep",
    "perl": "eE",
    "ruby": "e",
    **dict.fromkeys(("ksh", "fish", "csh", "tcsh"), "c"),
    "php": "r",
    "lua": "e",
}
_INTERPRETERS = frozenset((*_INLINE, "xargs"))

_REASON = {
    Tier.READ_ONLY: "read-only",
    Tier.PROJECT: "runs project code or changes files",
    Tier.NETWORK: "uses the network",
    Tier.DESTRUCTIVE: "deletes or changes the system",
    Tier.FORBIDDEN: "forbidden: can destroy disks or expose secrets",
    Tier.UNCLEAR: "unclear: runs other commands or changes the shell",
}
_UNKNOWN: _Verdict = (Tier.PROJECT, "runs a command AgentOS does not know")
_PIPE_NETWORK: _Verdict = (Tier.FORBIDDEN, "forbidden: network command piped into a shell")
_PIPE_SHELL: _Verdict = (Tier.DESTRUCTIVE, "pipes into a shell or interpreter")

_UNCLEAR_CHARS = {
    "$": "command substitution or variable",
    "`": "command substitution",
    "<": "redirect or here-document",
    ">": "redirect",
    "(": "subshell",
    ")": "subshell",
    "{": "braces",
    "}": "braces",
    "\\": "backslash",
    "#": "comment",
    "!": "history or negation",
    "&": "background job",
}
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
# Names the sandbox hides (.env*, .ssh, *.keychain*), found in a path, `rev:path` or `--opt=path`.
_PROTECTED = re.compile(r"\.env.*|\.ssh|.*\.keychain(-db)?", re.I)
_PATH_SEPARATORS = re.compile(r"[/:=]")
_PATHSPEC_PATTERN = re.compile(r"[*?\[]|:\(")  # git expands these itself, even when quoted


class _Unclear(Exception):
    """The line cannot be read with certainty."""


def _words(line: str) -> tuple[list[list[_Word]], list[str]]:
    """Split a line into simple commands and the joiners between them."""
    if len(line) > MAX_LINE:
        raise _Unclear("line is too long")
    if any(unicodedata.category(c).startswith("C") for c in line):
        raise _Unclear("control character")
    parts: list[list[_Word]] = [[]]
    joiners: list[str] = []
    word: list[str] | None = None
    glob = False
    i = 0

    def flush() -> None:
        nonlocal word, glob
        if word is not None:
            parts[-1].append(("".join(word), glob))
        word, glob = None, False

    while i < len(line):
        c = line[i]
        if c == " ":
            flush()
        elif c in "'\"":
            end = line.find(c, i + 1)
            if end < 0:
                raise _Unclear("unbalanced quote")
            text = line[i + 1 : end]
            if c == '"' and any(x in text for x in "$`\\!"):
                raise _Unclear("substitution inside double quotes")
            word = [*(word or []), text]
            i = end
        elif c in "|;" or line.startswith("&&", i):
            flush()
            op = line[i : i + 2] if line.startswith(("||", "&&"), i) else c
            if not parts[-1]:
                raise _Unclear("empty command")
            joiners.append(op)
            parts.append([])
            i += len(op) - 1
        elif c == "!" and word is None and not parts[-1] and line[i + 1 : i + 2] in ("", " "):
            word = ["!"]  # a lone `!` that starts a command negates it
        elif c in _UNCLEAR_CHARS:
            raise _Unclear(_UNCLEAR_CHARS[c])
        else:
            word = [*(word or []), c]
            glob = glob or c in "*?["
        i += 1
    flush()
    if not parts[-1]:
        raise _Unclear("empty command")
    return parts, joiners


def _name(command: str) -> str:
    name = command.rpartition("/")[2]
    if name.startswith(("python", "mkfs")):
        return name[:6] if name.startswith("python") else "mkfs"
    return name


def _safe(spec: _Spec, args: Sequence[_Word]) -> bool:
    """True when every option and operand of a tier 0 command is known to be read-only."""
    options, operands = True, 0
    for text, glob in args:
        if options and text == "--":
            options = False
        elif options and text.startswith("-") and text != "-":
            if spec.options is None or text.partition("=")[0] in spec.options:
                continue
            if not (spec.clusters and all(f"-{c}" in spec.options for c in text[1:])):
                return False
        else:
            operands += 1
            if glob and options and not spec.globs:
                return False
    return spec.operands is None or operands <= spec.operands


def _may_name_protected(word: str) -> bool:
    return bool(_PATHSPEC_PATTERN.search(word)) or any(
        _PROTECTED.fullmatch(name) for name in _PATH_SEPARATORS.split(word)
    )


def _inline_code(name: str, args: Sequence[str]) -> bool:
    shorts = _INLINE[name]
    return any(
        (a.startswith("-") and not a.startswith("--") and any(c in shorts for c in a[1:]))
        or a in ("--eval", "--print")
        for a in args
    )


def _riskiest(verdicts: Sequence[_Verdict]) -> _Verdict:
    # A forbidden part always wins, even over an unclear one.
    return max(verdicts, key=lambda v: (v[0] is Tier.FORBIDDEN, v[0]))


def _part(words: Sequence[_Word]) -> _Verdict:
    texts = [t for t, _ in words]
    command = texts[0]
    name = _name(command)
    unclear = (Tier.UNCLEAR, _REASON[Tier.UNCLEAR])
    if _ASSIGNMENT.match(command):
        return Tier.UNCLEAR, "unclear: variable assignment"
    if name in _RESERVED:  # the rest of the part is still read, so a forbidden command shows
        return _riskiest([unclear, _part(words[1:])]) if len(words) > 1 else unclear
    if name in _UNCLEAR_COMMANDS or (name in _INLINE and _inline_code(name, texts[1:])):
        return unclear
    key = name
    if name in _DEFAULT_SUB and len(texts) > 1:
        if texts[1].startswith("-"):
            return Tier.UNCLEAR, "unclear: option before the subcommand"
        key = f"{name} {texts[1]}"
    tier = _TIERS.get(key, _DEFAULT_SUB.get(name))
    if key in _READ and "/" not in command:
        tier = Tier.READ_ONLY if _safe(_READ[key], words[len(key.split()) :]) else Tier.PROJECT
    if key in _READ and key.startswith("git ") and any(_may_name_protected(t) for t in texts[1:]):
        return unclear  # git keeps copies of protected files that the sandbox cannot hide
    if tier is None:
        return _UNKNOWN
    verdicts = [(tier, _REASON[tier])]
    verdicts += [(f, _REASON[f]) for t in texts[1:] if (f := _FLAGS.get((key, t)))]
    if inner := _inner(words):
        verdicts.append(_part(inner))
    return _riskiest(verdicts)


def _inner(words: Sequence[_Word]) -> Sequence[_Word]:
    """The command a wrapper such as `sudo` runs, or nothing when there is none."""
    name = _name(words[0][0])
    sub = words[1][0] if len(words) > 1 else ""
    skip = _WRAPPERS.get(name) or _WRAPPERS.get(f"{name} {sub}", 0)
    return words[skip:] if skip else ()


def _runs(words: Sequence[_Word]) -> str:
    """Name of the command that finally runs, looking through wrappers."""
    inner = _inner(words)
    return _runs(inner) if inner else _name(words[0][0])


# Wiping the disk or the home folder, or shutting the machine down, is refused outright. This
# reads the raw line loosely (not through `_words`), so variables, wrappers and keywords that
# make a line unclear cannot hide it. Core cannot read the environment, so `$HOME` and `~` are
# matched by name and any `/Users/<name>` or `/home/<name>` counts as a home folder.
_SEGMENT_BREAKS = re.compile(r"[;&|\n()`]")
_WIPE_TARGET = re.compile(r"(/+|(~|\$HOME|\$\{HOME\}|/Users/[^/]+|/home/[^/]+)/*)\*?|/+\*")
_RECURSIVE = re.compile(r"-[A-Za-z]*[rR][A-Za-z]*")
_SHUTDOWN = frozenset(("shutdown", "reboot", "halt", "poweroff"))
# Words that can stand before the command they run; options and their arguments are skipped too.
_PREFIX_WORDS = frozenset(
    (*_WRAPPERS, *_UNCLEAR_COMMANDS, *_RESERVED, "uv", "run", "{", "}", "exec")
)
_DURATION = re.compile(r"\d+[smhd]?")
_WIPE: _Verdict = (Tier.FORBIDDEN, "forbidden: would wipe the disk or the home folder")
_STOP: _Verdict = (Tier.FORBIDDEN, "forbidden: shuts the machine down")


def _loose_words(segment: str) -> list[str]:
    try:
        return shlex.split(segment)
    except ValueError:
        return segment.replace('"', "").replace("'", "").split()


def _forbidden_segment(words: Sequence[str]) -> _Verdict | None:
    for word in words:
        if " " in word and (found := _forbidden(word)):
            return found  # a quoted command line, as in `sh -c "rm -rf /"`
    after_option = False
    for i, word in enumerate(words):
        name = _name(word)
        if name in _SHUTDOWN:
            return _STOP
        if name == "rm":
            args = words[i + 1 :]
            recursive = any(a == "--recursive" or _RECURSIVE.fullmatch(a) for a in args)
            if recursive and any(_WIPE_TARGET.fullmatch(a) for a in args):
                return _WIPE
        skippable = (
            word in _PREFIX_WORDS
            or _ASSIGNMENT.match(word)
            or _DURATION.fullmatch(word)
            or word.startswith("-")
            or after_option
        )
        if not skippable:
            return None
        after_option = word.startswith("-") and "=" not in word
    return None


def _forbidden(line: str) -> _Verdict | None:
    for segment in _SEGMENT_BREAKS.split(line):
        if found := _forbidden_segment(_loose_words(segment)):
            return found
    return None


def _analyse(line: str) -> tuple[Risk, list[_Verdict]]:
    risk, verdicts = _read(line)
    if forbidden := _forbidden(line):
        return Risk(forbidden[0], forbidden[1], risk.commands), verdicts
    return risk, verdicts


def _read(line: str) -> tuple[Risk, list[_Verdict]]:
    try:
        parts, joiners = _words(line)
    except _Unclear as e:
        return Risk(Tier.UNCLEAR, f"unclear: {e}", ()), []
    verdicts = [_part(p) for p in parts]
    commands = tuple(tuple(t for t, _ in p) for p in parts)
    piped_in = any(j == "|" and _runs(parts[i + 1]) in _INTERPRETERS for i, j in enumerate(joiners))
    if piped_in:
        network = any(t is Tier.NETWORK for t, _ in verdicts)
        extra = [_PIPE_NETWORK if network else _PIPE_SHELL]
    else:
        extra = []
    tier, reason = _riskiest(verdicts + extra)
    return Risk(tier, reason, commands), verdicts


def classify(line: str) -> Risk:
    """Read a command line and give it the tier of its riskiest part."""
    return _analyse(line)[0]


def _covered(command: tuple[str, ...], rules: Collection[tuple[str, ...]]) -> bool:
    return any(r and command[: len(r)] == r for r in rules)


def is_trusted(line: str, rules: Collection[tuple[str, ...]]) -> bool:
    """True when the line is tier 1 and every part starts with the words of some rule."""
    risk, verdicts = _analyse(line)
    return risk.tier is Tier.PROJECT and all(
        tier is Tier.PROJECT and _covered(cmd, rules)
        for cmd, (tier, _) in zip(risk.commands, verdicts, strict=True)
    )


def rule_for(words: Sequence[str]) -> tuple[str, ...] | None:
    """The rule to save for a command: its name, plus its subcommand, plus what `uv run` runs.

    None when that is not a valid rule (a command given with a path, an option where the
    subcommand should be, odd characters), so nothing is offered then.
    """
    if words[0] in _NO_RULE:
        return None
    size = 2 if words[0] in _DEFAULT_SUB else 1
    if " ".join(words[:2]) in _RUNNERS:
        size = 3
    rule = tuple(words[:size])
    if len(rule) < size or any(" " in w for w in rule) or not words[0][:1].isalpha():
        return None  # a name that starts with a digit is more likely an address than a command
    text = " ".join(rule)
    return rule if len(text) <= MAX_RULE_CHARS and re.fullmatch(RULE_PATTERN, text) else None


def rules_to_offer(line: str, trusted: Collection[tuple[str, ...]]) -> tuple[tuple[str, ...], ...]:
    """Rules to offer after the user approved a tier 1 line: one for each tier 1 part not covered.

    A line of any other tier gets none, and neither does a read-only part.
    """
    risk, verdicts = _analyse(line)
    if risk.tier is not Tier.PROJECT:
        return ()
    offers = (
        rule_for(cmd)
        for cmd, (tier, _) in zip(risk.commands, verdicts, strict=True)
        if tier is Tier.PROJECT and not _covered(cmd, trusted)
    )
    return tuple(dict.fromkeys(rule for rule in offers if rule))

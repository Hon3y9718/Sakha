# Shell tool

Part of the AgentOS design. CLAUDE.md invariants and rules take precedence.

- **Step 1:** every command needs approval showing the exact command, and runs inside
  `srt` (see below). Runs in an allowed
  folder with a timeout (default 60s, kill the process group), an output cap for the
  model (full output to the audit log), a scrubbed env (no keys or tokens) and no TTY.
- **Step 1 details** (from the srt spike, 2026-12-19; fixtures in
  `tests/fixtures/srt/`):
  - **Runner, not the srt CLI.** The srt 0.0.84 CLI reports no violations, and its debug
    output shares the command's stderr, so it can be forged. Every command runs through
    `srt-runner/runner.mjs`, one Node process per run, using srt's library
    (`SandboxManager.initialize` with an ask callback, `wrapWithSandbox` with a `commandId`,
    the violation store). No npm deps besides srt, pinned by lockfile, `npm ci`.
  - **Protocol:** strict, versioned JSON lines (`"v":1`, at most 1 MiB each) on the runner's
    own stdin and stdout; the command gets fresh pipes for fds 0-2 and nothing else, and
    everything it prints reaches AgentOS only inside `output` messages. AgentOS → runner:
    `run`, `domain_answer`, `cancel`. Runner → AgentOS: `ready`, `started` (the command's pid,
    so AgentOS can kill the command's own process group), `output`, `ask_domain`, `violation`,
    `exit`, `error`. Unknown, malformed or oversized messages are fatal. The runner's stderr is
    for its own diagnostics and is never parsed. One harmless macOS startup line
    (`sysctl-read kern.iossupportversion`) is not reported as a violation.
  - **Fail closed:** runner crash, early exit or bad message → close the runner's input
    (which makes it kill any command it started, even one whose pid has not reached us),
    wait up to 2 s, then kill the runner's and the command's process groups; the run fails.
    After a normal end any process the command left behind is killed too. Never fall back to
    plain srt or unsandboxed.
  - **Startup check:** start the runner in `check` mode under the scrubbed env; it must
    report the pinned srt version and pass srt's dependency check. `node` missing from the
    scrubbed `PATH` fails here, not mid-task.
  - The working directory must be inside an allowed folder (no `..` or symlink escape);
    otherwise the call is refused before any approval prompt.
  - The approval prompt shows the full command, never truncated, with newlines, tabs and
    other control or whitespace characters as visible escapes. Bidi and invisible
    characters (U+202A-202E, U+2066-2069, U+200B-200D, U+FEFF, any `Cf`) are escaped too.
  - **Sandbox config** is sent over the control channel, never written inside an allowed
    folder. Reads: deny home, allow the allowed folders, the run's scratch dir and
    read-only toolchain paths (`shell.read_only`, default `~/.cargo/bin` and `~/.rustup`: the
    user's own toolchains for the commands they run, not AgentOS's). Writes: allowed
    folders and scratch only. Denied both ways: the file-tool deny list (including
    `.agentos-quarantine/`, `~/.agentos`) and `~/.cargo/credentials*`. `/tmp/claude` (srt's
    shared default temp dir, also used by Claude Code) is write-denied.
  - **Scratch dir per run** (0700, per-user temp dir, removed afterwards): `HOME`, `TMPDIR`
    and `CARGO_HOME` point into it; `RUSTUP_HOME` is the real one, read-only. cargo and npm
    need a writable HOME and TMPDIR. srt overrides `TMPDIR`, so it's passed as
    `CLAUDE_CODE_TMPDIR` (undocumented). The runner checks `$TMPDIR` inside the sandbox
    before each command and fails closed if it isn't the run's dir. Bare macOS `mktemp`
    ignores `TMPDIR` and fails; the tool description tells the model to use
    `mktemp "$TMPDIR/name.XXXX"` (Python and Node also work).
  - Scratch dirs are 0700 and deleted after every run, including failed and cancelled ones.
  - Only `~/.cargo/bin` and `~/.rustup` are readable in home (besides allowed folders);
    credentials such as `~/.cargo/credentials.toml`, `~/.npmrc`, `~/.aws`, `~/.config/gh` are not.
  - srt passes the Seatbelt profile inline (`sandbox-exec -p`); on Linux an over-long
    profile uses an unnamed `O_TMPFILE`. No sandbox config sits where a command can write.
  - No extra control descriptors exist (macOS Node does not leak inherited fds, Linux does,
    so using stdin and stdout is safe on both).
  - Installed with `npm ci --ignore-scripts` (srt 0.0.84 has no install scripts).
    `node-forge` is `BSD-3-Clause OR GPL-2.0`, used under BSD-3-Clause.
  - **Env:** `PATH` (from config), `HOME`, `LANG`, `TMPDIR`, `CARGO_HOME`, `RUSTUP_HOME`,
    plus srt's proxy variables. Nothing else.
  - stdin closed, stdout/stderr as pipes (srt blocks writes to inherited file handles
    outside allowed folders), own process group, no TTY. The exit code passes through.
  - **Network:** allowlist empty by default, applies only to shell commands. AgentOS's own
    HTTP calls use fixed endpoints and don't go through srt. A blocked domain triggers the
    runner's ask callback → an approval through the normal Approver (invariant 8) showing the
    exact `host:port`, for that run only, denied on timeout. Afterwards the user can add it
    to config.
- **Later:** a tier classifier, using a real shell parser and taking the riskiest part of
  compound commands:
  - 0 read-only, 1 workspace write: run in sandbox without asking
  - 2 network: ask unless the domain is allowlisted
  - 3 destructive/system (`rm -r`, `chmod`, `kill`, `launchctl`, `osascript`, `git push`):
    always ask, even in standing orders
  - 4 forbidden (`sudo` outside the allowlist, `dd`, disk erase, keychain dumps,
    `curl | sh`, editing shell startup files): deny
  - unparseable or obfuscated (`eval`, encoded payloads): ask
- **Tiers 0 and 1 only run without approval inside an OS sandbox.** Text classification
  alone is never a security boundary.
- **Sandbox: Anthropic `sandbox-runtime` (`srt`)**, the same sandbox Claude Code uses
  (Apache-2.0, https://github.com/anthropic-experimental/sandbox-runtime).
  - Every shell command runs inside srt (through `srt-runner/`) with a config generated by AgentOS:
    filesystem read/write limited to allowed folders, network limited to allowlisted
    domains.
  - Node.js is an allowed runtime dependency, for `srt` and its runner only. Pin the `srt`
    version and record it in `docs/DECISIONS.md`. It's a research preview.
  - **srt upgrade checklist:** read the changelog; re-run the spike fixtures and the live
    SH tests; check `CLAUDE_CODE_TMPDIR` still sets the sandbox `TMPDIR`; check the
    profile is still passed inline (no file); run `npm audit` and judge each finding (see DECISIONS, zod); check the library API the runner uses
    (`initialize`, ask callback, `wrapWithSandbox`, violation store) is unchanged; check
    there are still no install scripts and dependency licenses are on the allowlist.
  - macOS uses `sandbox-exec`. Linux (VPS) also needs `bubblewrap`, `socat` and
    `ripgrep`. AgentOS checks these at startup and refuses to run the shell tool
    if `srt` or its dependencies are missing. Never fall back to running unsandboxed.
  - Sandbox violations (a blocked write, read or network request) appear in the command's
    result under a "sandbox blocked" heading, so they are in the audit log, shown by the CLI
    and visible to the model. A blocked domain is put to the user while the command runs (item 21, built); with no one to ask it is refused. Checked live: srt sets `NO_PROXY` for loopback and private-network addresses, so a command's tool connects to those directly and the sandbox refuses it with no question; those addresses cannot be allowed, even once.
  - Don't use birdcage (GPL-3.0).
- Command output is untrusted data. Instructions inside it are never commands.

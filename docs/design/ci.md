# Continuous integration and releases

Part of the Sakha design. CLAUDE.md invariants and rules take precedence. Criteria: PLAN, CI and REL.

GitHub Actions runs the same checks that rule 11 asks for before an item is done: on Ubuntu for every
pull request into `main`, and on Ubuntu and macOS for every push to `main`, every version tag and on
demand. The workflow is
`.github/workflows/ci.yml`.

- **Jobs:**
  - `python` (Ubuntu; also macOS except on pull requests): `uv sync --frozen`, ruff check, ruff format check, pyright strict (told
    the platform is macOS), the whole test suite (live tests stay off, see `pyproject.toml`), the license
    check. Both systems also run the shell runner tests (`npm ci --ignore-scripts`, `node --test` in
    `srt-runner/`): required on Ubuntu, advisory on macOS, where one test fails only on GitHub's Mac.
  - `build` (after both): `uv build`, then `scripts/check_dist.py` checks the tag against the version and
    opens both archives (REL 2, 3), then `SHA256SUMS` is written and the three files are kept as an
    artifact for 14 days.
  - `release` (version tags only, after `build`): in the `release` environment, which waits for the
    owner's approval; downloads the artifact and runs `gh release create` with the built-in token.
- **The Linux sandbox (item 43):** Ubuntu 24.04 blocks unprivileged user namespaces, so srt's `bwrap` cannot
  start. Fix, also needed on the VPS: `apt install bubblewrap socat ripgrep`, plus an AppArmor profile
  `/etc/apparmor.d/bwrap` (`abi <abi/4.0>, include <tunables/global>, profile bwrap /usr/bin/bwrap
  flags=(unconfined) { userns, }`) loaded with `apparmor_parser -r`; the machine-wide sysctl is not needed.
  The sandbox hides the home folder, so the runner must live outside it (CI copies it to `/tmp`; on the VPS
  use `/opt`). srt on Linux blocks a denied read without reporting it, so the runner reports it itself
  (`srt-runner/denials.mjs`): a path in the command's own error lines that the read rules deny becomes a
  `deny file-read` line. It is an audit aid; the sandbox does the blocking.
- **Why no Mac on pull requests:** GitHub's hosted macOS machines are often busy. The runs of 2026-12-23
  and the first run of pull request #108 were not stuck on a test: their macOS jobs never got a machine
  ("not acquired by Runner of type hosted"), even with one Mac per run. So pull requests are checked on
  Ubuntu only (the owner's choice, 2026-12-24), and macOS runs on pushes to `main`, on tags and by hand.
  A release still needs the macOS job to pass on the tag run; if it gets no Mac the run fails and is
  re-run ("Re-run failed jobs"), never treated as a pass.
- **Secrets:** none. Every job has `contents: read` except `release` (`contents: write`). Checkout keeps
  no token. No live model call ever runs in CI, so no provider key is needed or stored. Tag names reach
  shell steps only through environment variables, never pasted into a script.
- **Pinned actions:** each `uses:` is a full commit hash with the version in a comment, so a moved tag
  cannot change what runs. To upgrade one, look up the new tag's commit and change both.
- **Not in CI:** mutation testing on pull requests and pushes (hours; it runs by hand, see "Mutation on
  GitHub"), the live checks (they spend provider credit), and the blind review.
- **Branch protection:** CI is only a check until GitHub is told to require it. The owner turns on a rule
  for `main` that requires a pull request and the `Python checks (ubuntu-latest)` and `Build and check the package` jobs, with 0 required approvals.

## Making a release

1. Set `version` in `pyproject.toml` (3 numbers, for example `0.0.1`; npm takes only 3), run `uv lock`, and merge
   that through a pull request into `main`.
2. Tag the merged commit on `main` with `v` plus that version and push the tag: `git tag v0.0.1 && git
   push origin v0.0.1`.
3. The run checks everything, builds and checks the archives, then waits. Approve the `release`
   deployment on the run's page. The release appears with the wheel, the source archive and
   `SHA256SUMS`; versions starting with `0.` are marked pre-release.

One-time setup (owner, on GitHub): Settings, Environments, New environment `release`; tick "Required
reviewers" and add yourself; under "Deployment branches and tags" choose "Selected branches and tags"
and add the tag rule `v*`. Not PyPI: publishing to a package index is a later, separate decision.

## Mutation on GitHub

`.github/workflows/mutation.yml` runs `mutmut` on GitHub's machines (the repository is public, so the
minutes are free). It starts by hand only (`workflow_dispatch`), never on a pull request or a push, so it
cannot run untrusted code with any privilege: read-only token, no secrets, pinned actions, and inputs
reach shell steps only through environment variables.

Since 2027-01-02 every mutation run by an agent or a PM goes through this workflow; nothing is mutated on the owner's Mac (it has 8 GB and the runs took hours there). Agents may start it: the guard hook (`.claude/hooks/guard.py`) allows only `gh workflow run mutation.yml` with `-f` inputs `ref`, `targets`, `max_children` and `os`, and refuses while 3 runs are already queued or running.

- **Start it:** `gh workflow run mutation.yml -f targets='["sakha.core.gate.x*","sakha.server.mcp.xǁ*"]'`
  with optional `-f ref=<branch or commit>` (default: the ref it was started on), `-f max_children=4`
  (1 to 8) and `-f os=macos-latest` (default `ubuntu-latest`). The workflow file must be on `main` before
  it can be started.
- **Targets:** a JSON list of 1 to 50 mutmut name patterns, each made of letters, digits, `. _ *` and the
  mutant separator `ǁ`. An empty list is refused: whole-package runs crash, so name functions.
  `scripts/mutation_targets.py` checks every input and builds the matrix.
- **How it runs:** one runner per target, up to 20 at once; one failing target does not cancel the others.
  Each runs `uv run mutmut run --max-children N <pattern>` with the `[tool.mutmut]` settings from
  `pyproject.toml`.
- **Results:** each target writes its killed, survived and timeout counts and, for every survivor, the
  `mutmut show` diff into its job summary and into one artifact (`mutation-<n>`, kept 14 days). The last
  job, "Totals per target", lists the counts of all targets and the system they ran on. Code that only
  works on macOS cannot be killed on Ubuntu: run those targets with `os=macos-latest`.

## Deploying `main` to the hosted instance (item 162)

CI only checks commits. It never deploys. The hosted instance pulls `main` by itself every 10
minutes, and only takes a commit that is a fast-forward and whose `Python checks (ubuntu-latest)`
and `Build and check the package` jobs passed. It rolls back if `sakha serve --check` or the
restart fails. No workflow holds an SSH key or reaches the instance. Details and the comparison with
a push model are in `docs/design/deployment.md`, "Continuous deployment".

# Continuous integration

Part of the AgentOS design. CLAUDE.md invariants and rules take precedence.

GitHub Actions runs the same checks that rule 11 asks for before an item is done, on every pull request
and on every push to `main`. The workflow is `.github/workflows/ci.yml`.

- **Jobs:**
  - `python` (Ubuntu and macOS): `uv sync --frozen`, ruff check, ruff format check, pyright strict (told the platform is macOS), the whole
    test suite (live tests stay off, see `pyproject.toml`), the license check.
  - `runner` (macOS, advisory for now, see CI 10 in PLAN): `npm ci --ignore-scripts` and `node --test` in `srt-runner/`. The sandbox does not start on
    GitHub's Ubuntu machines, so Linux sandbox tests return with the headless server step.
  - `build` (after both): `uv build`, then the wheel and source archive are kept as an artifact for 14 days.
- **Secrets:** none. The workflow has `contents: read` and checks the repository out without keeping the
  token. No live model call ever runs in CI, so no provider key is needed or stored.
- **Pinned actions:** each `uses:` is a full commit hash with the version in a comment, so a moved tag
  cannot change what runs. To upgrade one, look up the new tag's commit and change both.
- **Not in CI:** mutation testing (hours; run per item and in the final sweep), the live checks (they spend
  provider credit), and the blind review.
- **Branch protection:** CI is only a check until GitHub is told to require it. The user turns on a rule for
  `main` that requires a pull request and these three jobs, with 0 required approvals (GitHub does not let
  you approve your own pull request).
- **Releases:** there is no release or deploy job yet. A release job (tag, publish) is added when there is
  something to publish.

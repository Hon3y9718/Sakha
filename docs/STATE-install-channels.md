# State: install-channels

All items built and merged into the step branch (220-224: PRs 234, 237, 238, 236, 232). 225 is `docs/install.md` plus the owner's fresh-machine check below. Nothing was published or run; all publish steps are written only.

## Blocker to settle first
The package is still called `agentos` (pyproject, wheel file name, `install.sh`, formula, launcher, README), but the PyPI name reserved is `sakha`. A tag now would publish under the wrong name (or fail). Finish the rename (PLAN 28) first, or rename just the distribution and update those places, then tag.

## First release, in order (owner)
1. Merge the pull request from `install-channels` into `main`.
2. GitHub, Settings, Environments: make sure `release` exists with you as required reviewer, and restrict its deployment branches and tags to `v*`.
2b. GitHub, Settings, Rules, Rulesets: add a tag protection rule for `v*` so only you can create these tags.
3. PyPI, project `sakha`, Publishing: add a trusted publisher: GitHub, owner `Sakha-AI`, repository `Sakha`, workflow `ci.yml`, environment `release`.
4. npm, package `@sakha-ai/sakha`, Settings, Trusted publisher: GitHub Actions, organization `Sakha-AI`, repository `Sakha`, workflow `ci.yml`, environment `release`.
5. In your own checkout of `main`: `git tag v0.0.1` then `git push origin v0.0.1` (versions in `pyproject.toml`, `npm/package.json` and `install.sh` must all say 0.0.1; the run fails otherwise).
6. In GitHub Actions open the run for the tag and approve the `release` environment for each of its three jobs (GitHub Release, PyPI, npm).
7. Homebrew: download the wheel from the release, run `uv run python scripts/make_formula.py <wheel>`, save the output as `Formula/<name>.rb` in the `Sakha-AI/homebrew-sakha` repository and push it.
8. Fresh-machine check on a Mac and one Linux machine: run each install line in `docs/install.md`, then `agentos --version` and `agentos doctor`.
9. Later, when you have a domain: the short install link (decision I-8), checked with `scripts/check_install_link.py`.

## Mutation
Scripts need none. `src/agentos/cli/uninstall.py` changed (item 223) and `src/agentos/tools/shell.py` (item 220, one constant): the owner starts the GitHub mutation run for those two if wanted.

## Known risk (not fixed)
On Linux the shell sandbox hides the home folder, and an installed copy keeps the runner under `~/.local/share/uv/tools/...`, so the shell tool may fail there (docs/design/ci.md says the runner must live outside the home folder). The reviewer worked this out from the code; no Linux run was done. Check it in the fresh-machine test on Linux (step 8); if it fails, the fix is a separate item (let the sandbox read the runner folder, or install it outside home).
## Homebrew
The formula's copy of the wheel under its real name was not run against real Homebrew; check it on the first `brew install`.

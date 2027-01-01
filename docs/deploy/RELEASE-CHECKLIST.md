# Release checklist for v0.0.1 (owner steps)

Nothing here is done by an agent. Do the steps in order. Before step 1, settle the name: the package is still `agentos` but the reserved PyPI name is `sakha` (see `docs/STATE-install-channels.md`).

## One-time setup
1. **GitHub `release` environment.** Repository, Settings, Environments, `release`: add yourself under Required reviewers; under Deployment branches and tags allow only the tag pattern `v*`.
2. **Tag protection.** Settings, Rules, Rulesets, New tag ruleset: target pattern `v*`, restrict creation, updates and deletion to you (bypass list: only you).
3. **PyPI trusted publisher.** pypi.org, your project `sakha`, Manage, Publishing, Add a GitHub publisher: Owner `Sakha-AI`, Repository `Sakha`, Workflow name `ci.yml`, Environment name `release`.
4. **npm trusted publisher.** npmjs.com, package `@sakha-ai/sakha`, Settings, Trusted Publisher, GitHub Actions: Organization `Sakha-AI`, Repository `Sakha`, Workflow filename `ci.yml`, Environment `release`.
5. **Homebrew tap.** The repository `Sakha-AI/homebrew-sakha` already exists (LICENSE and README). After the release you add one file (step 9).
6. **Docs site (Pages).** Settings, Pages: choose the source you want for the docs. The release workflow (`ci.yml`) publishes only on `v*` tags and never on pushes to `main`, so a docs-only push cannot publish a package.

## Before the tag
7. Merge the install pull request into `main`. In your own checkout: `git checkout main`, `git pull --ff-only origin main`, `uv sync`.
8. Dry run, nothing is published: `uv run python scripts/release_dry_run.py`. It checks that all versions agree, builds the wheel and source archive, checks them, prints the Homebrew formula and packs the npm launcher without uploading.

## Tag and publish
9. Tag only from `main`, at the commit you just tested: `git tag v0.0.1` then `git push origin v0.0.1`. The run refuses a tag that is not on `main` or whose version differs from the files.
10. GitHub, Actions, open the run for the tag and approve the `release` environment for each job: GitHub Release, PyPI, npm.
11. **Homebrew.** Download the wheel from the release, run `uv run python scripts/make_formula.py <wheel>`, save the output as `Formula/<name>.rb` in the tap repository, commit and push.

## Check
12. On a Mac and a Linux machine: run each install line in `docs/install.md`, then `agentos --version` and `agentos doctor`. Verify a download with `gh attestation verify <file> --repo Sakha-AI/Sakha`.

---
title: "Release"
description: "How a version tag becomes a GitHub Release, a PyPI package and an npm launcher, and who must approve each step."
---

A release is a version tag on `main`. Pushing the tag starts a GitHub Actions run that builds the package, checks it, and then waits. Nothing is published until the owner approves, on GitHub, each publishing job. No agent can give that approval. The first release, `v0.0.1`, has not been tagged yet. This page explains the rules and the steps, so the owner can make it with confidence.

## Where the releases go

| Channel | What is published | Job in `.github/workflows/ci.yml` |
|---|---|---|
| GitHub Release | The wheel, the source archive, `install.sh` and `SHA256SUMS`, each with a build attestation | `release` |
| PyPI | The same wheel and archive, by trusted publishing | `pypi` |
| npm | A small launcher, `@sakha-ai/sakha`, that installs the checked release with `uv` | `npm` |
| Homebrew | A formula built from the release wheel by `scripts/make_formula.py`, pushed by hand to a tap repository | not automatic |

How users install from these is in [Install on a Mac](/get-started/install-mac/) and `docs/install.md`.

## The rules

- **One version everywhere.** `pyproject.toml`, `npm/package.json` and the default version in `install.sh` must all agree, and with the tag. Versions have three numbers (npm takes only three). The first version is `0.0.1` and the tag is `v0.0.1`. `scripts/check_versions.py` and `scripts/check_dist.py` fail the run if they differ.
- **Only commits on `main`.** `scripts/check_tag_on_main.sh` stops each publishing job unless the tagged commit is already on `main`.
- **Approval from the owner.** The `release`, `pypi` and `npm` jobs all run in a GitHub environment named `release`. The environment has the owner as a required reviewer, and is limited to the tag rule `v*`. GitHub waits for the owner's click on each one.
- **No stored tokens.** PyPI and npm use trusted publishing: they trust this workflow and this environment directly, so no password or token exists to leak. The GitHub Release uses the run's built-in token.
- **Pinned actions.** Each action is pinned to a full commit hash, so a moved tag cannot change what runs.
- **Pre-release.** Versions that start with `0.` are marked pre-release on GitHub.
- **Tag protection.** A GitHub rule should let only the owner create `v*` tags.

## The flow

1. `python` job: ruff, format check, pyright in strict mode, the whole test suite, the license check and the shell runner tests, on Ubuntu and macOS.
2. `build` job: stage the shell runner into the package, `uv build`, check the archives and the tag, write `SHA256SUMS`, keep the files 14 days.
3. `release` job (tags only): attest the files, create the GitHub Release. Waits for the owner.
4. `pypi` and `npm` jobs (after `release`): each waits for the owner, then publishes.

If the macOS job gets no machine (GitHub's Macs are often busy), re-run the failed jobs. Never treat a missing run as a pass.

## Making the first release

This is the owner's list, from `docs/STATE-install-channels.md`:

1. Merge the install-channels work into `main`, and finish the rename to `sakha`. Right now the package is still named `agentos` in `pyproject.toml`, the wheel, `install.sh`, the formula and the launcher, but the name reserved on PyPI is `sakha`. A tag before the rename would publish under the wrong name.
2. On GitHub, create the `release` environment with yourself as reviewer and the tag rule `v*`. Add a tag protection rule for `v*`.
3. On PyPI, for the project `sakha`, add a trusted publisher: this repository, the workflow `ci.yml`, the environment `release`.
4. On npm, for `@sakha-ai/sakha`, add a trusted publisher the same way.
5. In your own checkout of `main`, tag the commit with the version and push the tag. Then open the run and approve each of the three jobs.
6. Build the Homebrew formula from the release wheel and push it to the tap.
7. Check on a fresh Mac and a Linux machine: run each install line, then the version command and `agentos doctor`.

## Verifying a download

Every release file has a build attestation. `gh attestation verify FILE --repo Sakha-AI/Sakha` checks it. The checksums protect against a damaged download, not against a compromised release, because they come from the same place as the files. See `docs/install.md` for exactly what is and is not proved.

## Known risk

On Linux the shell sandbox hides the home folder, and an installed copy keeps the runner under the uv tools folder in the home folder, so the shell tool may fail there. Nobody has run it on Linux yet. Check it in the fresh-machine test; the fix would be a separate item. See [Known issues](/maintainers/known-issues/).

## Next

Continue with [Design docs](/maintainers/design-docs/).

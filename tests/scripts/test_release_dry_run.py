"""Light test for the release dry run: it lists checks and never a publish command."""

from pathlib import Path

from scripts.release_dry_run import steps


def test_release_dry_run_checks_everything_and_publishes_nothing(tmp_path: Path) -> None:
    text = " ".join(" ".join(command) for command in steps(tmp_path))
    for wanted in (
        "check_versions",
        "uv build",
        "check_dist",
        "make_formula",
        "npm pack --dry-run",
    ):
        assert wanted in text
    for forbidden in ("publish", "gh release", "git push", "twine"):
        assert forbidden not in text

"""The `sakha` command."""


def main() -> int:
    """Entry point for the `sakha` command."""
    from sakha.cli.commands import main as run

    return run()

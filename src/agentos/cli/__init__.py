"""The `agentos` command."""


def main() -> int:
    """Entry point for the `agentos` command."""
    from agentos.cli.commands import main as run

    return run()

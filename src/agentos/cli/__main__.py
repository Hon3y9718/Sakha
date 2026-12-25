"""`python -m agentos.cli` runs the `agentos` command, so the server can start itself."""

from agentos.cli.commands import main

raise SystemExit(main())

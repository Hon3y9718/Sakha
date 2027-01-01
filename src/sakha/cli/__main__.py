"""`python -m sakha.cli` runs the `sakha` command, so the server can start itself."""

from sakha.cli.commands import main

raise SystemExit(main())

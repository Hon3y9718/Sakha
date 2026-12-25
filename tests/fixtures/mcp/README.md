# MCP message fixtures

One JSON-RPC 2.0 message per file, written by hand from the examples in the Model Context
Protocol specification. AgentOS asks for protocol revision `2025-11-25` and accepts a server
that answers `2025-11-25` or `2025-06-18`. `elicitation_url_request.json` is the URL mode
that only `2025-11-25` has; the other files are valid in both revisions.
Each file is a single line, as a stdio server would send it.

# OS control (hands)

Part of the AgentOS design. CLAUDE.md invariants and rules take precedence.

- **Driver:** cua-driver (MIT, Rust, https://github.com/trycua/cua, `libs/cua-driver`).
  It only provides the hands. AgentOS does all planning, voice and approvals.
- **Contract:** a small `Hands` protocol in `agentos.core.hands`: `list_apps`,
  `get_window_state` (the UI tree), `click(element)`, `type_text`, `press_key`, `scroll`,
  `launch_app`. Agents only see this protocol, as seven tools (PLAN, HANDS).
- **Text only to the brain (invariant 6):** the model gets a text outline of the UI tree,
  capped, escaped, redacted and marked untrusted. No screenshot is requested, stored or
  sent in v1, and there is no OCR (proposed 2026-12-23, waiting for the user).
- **Apps:** only apps the user lists in `[hands] allowed_apps`; terminals and script
  runners, password managers, Keychain Access and System Settings are never allowed,
  because typing into a terminal would run commands outside the shell sandbox.
- **Adapter:** one adapter maps the contract to cua-driver over MCP stdio
  (`cua-driver mcp`), through a small MCP stdio client of our own in `agentos.tools.mcpclient`
  (no new package; the connectors plan shares this client with outside MCP servers). Other drivers (Freefall, open-computer-use) can be added as
  adapters later without touching agent code.
- **Mode:** run cua-driver in `bounded` mode with a manifest that lists only the
  contract's tools. Never use `unrestricted` or `--dangerously-bypass-approvals`.
- **Approvals:** cua-driver has no prompt of its own. Every risky hands action goes
  through the AgentOS permission gate first.
- **Prefer element references** from the UI tree over pixel coordinates.
- **Don't install `cua-perception`.** It includes AGPL-3.0 code.
- Pin the cua-driver version and record it in `docs/DECISIONS.md`. Tests use recorded
  driver responses, never a live desktop.
- **Platforms:** macOS is primary and the only v1 target. Windows and Linux desktop come
  in v2. Keep platform-specific code behind the adapter so v2 adds no agent changes.
- **Validation at build step 8:** run the same 10 tasks on macOS and record success rate,
  speed and permission setup in `docs/DECISIONS.md`. Repeat on Windows and Linux
  (X11 and Wayland) in v2.

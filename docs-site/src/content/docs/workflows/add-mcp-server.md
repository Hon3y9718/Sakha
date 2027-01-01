---
title: "Add an MCP server"
description: "Add any outside MCP server as a connector, review what it will do, and turn it on."
---

An MCP server is a program or web service that offers tools to an agent. Sakha can run one for you as a connector. It starts off, runs inside the sandbox, and its tools are checked and gated like any others. You add it with one command that shows in plain words what it will run and asks first.

## The steps

<svg role="img" viewBox="0 0 420 218" width="100%" style="max-width:420px" xmlns="http://www.w3.org/2000/svg">
<title>Adding an MCP server</title>
<defs><marker id="am" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
<rect x="4" y="4" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="26.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">agentos connectors add NAME ...</text>
<line x1="210.0" y1="40" x2="210.0" y2="60" stroke="currentColor" stroke-width="1.5" marker-end="url(#am)"/>
<rect x="4" y="62" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="84.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Read the summary, answer yes</text>
<line x1="210.0" y1="98" x2="210.0" y2="118" stroke="currentColor" stroke-width="1.5" marker-end="url(#am)"/>
<rect x="4" y="120" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="142.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">agentos connectors enable NAME</text>
<line x1="210.0" y1="156" x2="210.0" y2="176" stroke="currentColor" stroke-width="1.5" marker-end="url(#am)"/>
<rect x="4" y="178" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="200.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Confirm its tools in the chat with /connectors</text>
</svg>

1. **Pick the server** and decide what it needs: a web address (`https` only) or a program to run, the hosts it may reach, any folders it may read or write, and any secrets.
2. **Add it.** For a remote server:

   ```
   agentos connectors add notes --host example.com --url https://example.com/mcp
   ```

   For a program, everything after `--` is the command. A package launcher must name an exact version: for Python launchers write it with `==`, and for npm launchers put it after an at sign:

   ```
   agentos connectors add notes --host example.com -- uvx some-server==1.2.3
   ```

   Other options are `--read DIR`, `--write DIR`, `--timeout SECS` and `--secret NAME=VARIABLE`. The name must be lowercase letters, digits and dashes, up to 32 characters, and `google` is taken.
3. **Read what it says.** It shows what will run, what it can read and write, the hosts it may reach, the secret names it will receive, and that results go to your model provider. For a launcher it says the package will be fetched once. You answer yes or no.
4. **Set a secret**, if the server needs one:

   ```
   agentos connectors secret notes
   ```

   What you type is hidden and goes to the keychain, not to the config.
5. **Turn it on.** A new connector is off.

   ```
   agentos connectors enable notes
   ```

6. **Review its tools.** Open the chat with `agentos`. Each tool the server offers is fingerprinted, and a new or changed tool stays off until you confirm it with `/connectors`.
7. **Use it.** Ask for something the tool does. The gate asks about risky calls, and an untrusted server asks on every call.

## Manage it

```
agentos connectors list
agentos connectors disable notes
agentos connectors remove notes
agentos connectors off --all
```

`off --all` turns every connector off at once. Each change is audited.

## Good to know

- Tools whose names read as delete are never registered, whatever the server claims.
- A server's results are untrusted text. They are capped, escaped and wrapped so they cannot pose as your instructions.
- Connectors start with the terminal chat, not with the headless server.
- To let a server run some tools without asking, list the server in `policy.trusted_external`. Only do this for a server you trust.

Background: [Connectors and MCP](/architecture/connectors-and-mcp/).

## Next

Continue with [Uninstall](/workflows/uninstall/).

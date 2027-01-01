---
title: "Connect Claude Code"
description: "Give Claude Code a client token so it can start tasks in Sakha, which you approve yourself."
---

This recipe lets Claude Code (or any program that speaks MCP over a command) send tasks to your Sakha. Claude Code becomes a client. It can start tasks and read their results, but it can never approve anything: every task waits for your yes, and you give it on your own device. Read [The MCP server](/usage/mcp-server/) first if you want the background.

```text
Claude Code --agentos mcp--> Sakha server --asks you--> you approve or refuse
```

## 1. Start the server

```
agentos serve
```

It listens on `127.0.0.1`, port 8765, unless you changed `server.port`. Check with `agentos status`.

## 2. Make a client token

```
agentos devices add claude-code --kind client
```

This prints a one-time pairing code for the name `claude-code`. The code works once and expires after a few minutes. It is a client code (`--kind client`), not a device code: a client token is refused by the web page and can never answer an approval.

## 3. Redeem the code

The program that wants the token sends the code to the server's `/pair` address. From a terminal on the same machine:

```text
curl -s -X POST http://127.0.0.1:8765/pair -d '{"code":"THE-CODE"}'
```

The answer holds the token. Treat it like a password: keep it in the shell or in Claude Code's own settings, never in a file you share, a chat or a repository. Sakha itself keeps only a hash of it.

## 4. Tell Claude Code how to start Sakha

Claude Code runs `agentos mcp` as a child program, with the token in the environment variable `AGENTOS_CALLER_TOKEN`:

```text
claude mcp add agentos --env AGENTOS_CALLER_TOKEN=YOUR-TOKEN -- agentos mcp
```

`agentos mcp` looks up the server's address in the `mcp.server` setting, checks the token is a client token, and passes each message on. If the token is a device token it refuses and tells you to make a client token instead.

## 5. Use it

In Claude Code, ask for something that uses Sakha's tools, for example: "use agentos run_task to list the files in my notes folder".

1. Claude Code gets a task id back at once and the note that the task is waiting for your yes.
2. You see the request in the place you approve: the chat, the web page, or in a terminal:

```
agentos remote approvals
```

3. Approve it. The task runs, and Claude Code reads the result with `task_status`.
4. Anything risky inside the task asks you again. If you refuse, `task_status` reports the task as failed or denied.

## 6. Check and clean up

```
agentos tasks
agentos audit TASK_ID
```

The audit shows Claude Code as the actor, the question that started the task and your answers. To remove access:

```
agentos devices revoke claude-code
```

Remove it from Claude Code too (`claude mcp remove agentos`). Revoking stops the token on its next request.

## If it does not work

| You see | Try |
|---|---|
| "could not reach the server" | Run `agentos status`; start the server with `agentos serve` |
| "the server did not accept the token" | The code may have expired or been used; make a new one |
| "that is a device token" | Make the token with `--kind client` |
| `AGENTOS_CALLER_TOKEN is not set` | Pass the token in the `--env` part of the command |

## Next

Continue with [Add Google connectors](/recipes/add-google-connectors/).

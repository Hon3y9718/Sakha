---
title: "Logs and the audit log"
description: "Where Sakha records what happened, and the commands that read it."
---

Sakha keeps two records. The audit log says who did what, when and with what result, for every agent action. The log says what happened inside Sakha: steps and timings. Both live in one database file in your data folder, readable only by you. Neither holds keys, and the log holds no task or model text.

## The two records

| | Audit log | Log |
|---|---|---|
| Answers | Who did what, when, with what result | What the program did and how long it took |
| Kept | Always | 30 days, or the newest 200,000 rows |
| Read with | `sakha tasks`, `sakha audit` | `sakha logs` |

Older log rows are deleted when Sakha starts. The audit log is never trimmed. Both are in `sakha.db` in the data folder (`~/.sakha/` by default, or the folder in `SAKHA_HOME`). Keys are removed before anything is written.

## Read the audit log

List recent tasks, then look at one:

```
sakha tasks --limit 5
sakha audit TASK_ID
```

Use a real id from `sakha tasks`. The audit for a task shows each tool call, each approval question and who answered, and the result. Approvals from other programs show the client as the actor. Inside the chat, `/tasks` and `/audit` do the same; `/audit` with no id shows the last task.

Changes you make are audited too: adding a connector, creating an order, changing a setting, revoking a device.

## Read the log

```
sakha logs
sakha logs --level error --limit 20
sakha logs --task TASK_ID
```

`sakha logs` prints the newest 50 rows by default, oldest first. `--level` filters by level, `--limit` changes how many, and `--task` shows one task. In the chat, `/logs` shows what the last task logged.

To keep more or less detail, set the `SAKHA_LOG` environment variable before starting to one of `debug`, `info`, `warning`, `error` or `critical`. The default is `info`.

```text
SAKHA_LOG=debug sakha
```

## The server's own log

When the server runs in the background, its output goes to a file called "server.log" in the data folder. Read it with:

```
sakha serve --logs
```

On a server run as a system service, the service manager also holds the program's output. The deployment notes use:

```text
journalctl -u sakha -n 100 --no-pager
```

## Keep a copy or pass it on

- To keep the audit log when removing Sakha, use `sakha uninstall --keep-audit PATH`. See [Uninstall](/usage/uninstall/).
- To share what happened in some tasks, make a debug file instead of sending the database. See [Debug and doctor](/usage/debug-and-doctor/). It hides text unless you ask for `--full`.

Read more about the design in [The audit log](/architecture/audit-log/) and [Data and storage](/architecture/data-and-storage/).

## Next

Continue with [Health and doctor](/operations/health-and-doctor/).

---
title: "Debug and doctor"
description: "Find out why something does not work: run the doctor, read the log, and make a debug file."
---

When Sakha does not work, start with the doctor. It checks your setup and says which command fixes each problem. If that does not explain it, read the log or make a debug file, which records how and why each step of a task happened. Nothing here changes your data, and nothing is uploaded.

## Run the doctor

```
agentos doctor
```

It prints either `no problems found` or a list like this, one problem at a time, each with a fix:

```text
problem: <what is wrong>
  fix: <what to do>
  or run: <a command that does it>
```

The exit code is 1 when it finds something and 0 when it finds nothing, so scripts can use it. It looks at the model and key, the shell sandbox and the other setup steps, and at whether the model prices in your config are complete when you set a dollar limit. Inside the chat, a missing sandbox is reported on start. `agentos setup --check` does a similar look at the first-run steps.

If the config file itself is broken, use:

```
agentos config validate
```

It checks the file line by line.

## Read the log

```
agentos logs --level error --limit 20
agentos logs --task TASK_ID
```

The log records steps and timings, never the text of your tasks or the model's replies. To see more detail, start with the `AGENTOS_LOG` variable set to `debug`. See [Logs and the audit log](/operations/logs-and-audit-log/).

If you run the server in the background, its own log is:

```
agentos serve --logs
```

## Make a debug file

A debug file is one zip that says how and why each step happened. Make one, then look at it or give it to the person helping you. It is written on your machine and never uploaded.

```
agentos debug export --last 5 --out debug.zip
```

Choose which tasks go in with one of these (the default is the last task):

| Option | Picks |
|---|---|
| `--task ID` | One task |
| `--last N` | The newest N tasks |
| `--device NAME` | Tasks that device started |
| `--since TIME` | Tasks since a time such as `30m`, `2h`, `7d` or `2026-01-31` |

By default the file holds the shape of each step: which tools ran, what was asked, how long it took, with your text replaced by its size and a hash. Keys are removed in every case.

:::caution
`--full` adds the text of your requests, tool output and replies. It can contain private content such as emails and files. Only share a full file with someone you trust.
:::

The web page has a button for the same file; see [The web page](/usage/web-page/).

## Still stuck

See [Troubleshooting](/reference/troubleshooting/) and the [FAQ](/reference/faq/).

## Next

Continue with [Uninstall](/usage/uninstall/).

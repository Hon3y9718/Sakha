---
title: "Health and doctor"
description: "Check that Sakha and its server are working, and what each check means."
---

There are three quick checks. `agentos doctor` checks your setup. `agentos status` says whether the server is running. The server's `/health` address says whether it is ready for tasks. Use them in that order when something seems wrong. Nothing here changes anything.

## Is the setup right?

```
agentos doctor
```

It prints `no problems found` and exits 0, or lists each problem with the fix and a command to run, and exits 1. It looks at the model and key, the shell sandbox and the other first-run steps. The same look is in the chat when it starts, for the sandbox. Details are in [Debug and doctor](/usage/debug-and-doctor/).

On Linux the shell sandbox needs `bubblewrap`, `socat` and `ripgrep`. `agentos doctor` tells you what is missing.

## Is the server running?

```
agentos status
```

It says `not running`, or `running at ADDRESS (process N)` followed by how long it has been up and its version. Start it with `agentos serve` and stop it with `agentos stop`. If it will not start, `agentos serve --logs` shows its log.

## Is it ready for tasks?

The server has a `/health` address that any paired token can read. It answers with three facts:

| Field | Meaning |
|---|---|
| `ready` | True only when the database takes writes and the shell sandbox works |
| `database` | `ok` or `failed` |
| `sandbox` | `ok` or `unavailable` |

The health answer holds no task text and no secrets. It is meant for a quick check by a device or a script that holds a token. The web page's status screen shows the same facts.

## When a check fails

| Sign | What to do |
|---|---|
| `sandbox` is `unavailable` | Run `agentos doctor` and install what it names. The shell tool is never run without its sandbox, so shell tasks fail until it works |
| `database` is `failed` | The data folder may be full or not writable. Check disk space and the folder's owner |
| `agentos status` says `not running` | Run `agentos serve`, then `agentos serve --logs` if it stops again |
| The server will not run as root | Start it as an ordinary user |
| The config file has an error | Run `agentos config validate` |

On a server run as a service, the service manager's view is `sudo systemctl --no-pager status agentos`, and its recent output is `journalctl -u agentos -n 100 --no-pager`. Restart with `sudo systemctl restart agentos`.

For figures over time, see [Monitoring](/operations/monitoring/).

## Next

Continue with [Monitoring](/operations/monitoring/).

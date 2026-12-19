# srt 0.0.84 recorded outputs (macOS, 2026-12-19)

Recorded with `srt --settings settings.json -c "<command>"` and stdout/stderr as pipes.
Paths are normalized: home is `/Users/test`, the spike folder `/Users/test/agentos-spike`.

Settings used (normalized):
- `denyRead`: home, `allowed/.env`
- `allowRead`: `allowed/`
- `allowWrite`: `allowed/`
- `denyWrite`: `allowed/.env`
- `allowedDomains`: none

| File | Command | Exit |
|---|---|---|
| `version.stdout` | `srt --version` | 0 |
| `blocked_write_outside.stderr` | `echo hi > outside/y.txt` | 1 |
| `blocked_read_home.stderr` | `cat outside/secret.txt` | 1 |
| `blocked_read_deny_inside_allow.stderr` | `cat allowed/.env` | 1 |
| `blocked_network.stderr` | `curl -sS -m 10 https://example.com -o /dev/null` | 56 |
| `missing_settings.stderr` | `srt --settings <missing> -c "echo hi"` | 1 |
| `no_node_on_path.stderr` | `env -i PATH=/usr/bin:/bin /opt/homebrew/bin/srt --version` | 127 |

The srt CLI prints no violation report of its own: these are the sandboxed command's
own errors. The command's exit code passes through srt unchanged.

# Hosted AgentOS: day-to-day

Log in over Tailscale as `agentos-ops`, or as `ubuntu` for anything that needs more:
`ssh agentos-ops@100.x.y.z`. Set-up steps are in [QUICKSTART.md](QUICKSTART.md).

| To | Run |
|---|---|
| See if it runs | `sudo systemctl --no-pager status agentos` |
| Read the last log lines | `journalctl -u agentos -n 100 --no-pager` |
| Follow the log live | `journalctl -u agentos -f` |
| See the figures (tasks, spend, errors) | as `ubuntu`: `sudo -u agentos -H /opt/agentos/.venv/bin/agentos monitor` |
| Restart | `sudo systemctl restart agentos` (running tasks stop and are logged as "server stopping") |
| Pair a device | as `ubuntu`: `sudo -u agentos -H /opt/agentos/.venv/bin/agentos devices add NAME --kind device` |
| Unpair a device | as `ubuntu`: `sudo -u agentos -H /opt/agentos/.venv/bin/agentos devices revoke NAME` |
| See the updater's history | `journalctl -u agentos-update -n 50 --no-pager` *(after 162)* |

**Update keys** (as `ubuntu`, on the box only): `sudo nano /etc/agentos/keys.env`, then
`sudo systemctl restart agentos`. If a key leaked, first revoke it at the provider, then put the new one in.

**Roll back by hand** (as `ubuntu`). The updater keeps the last good commit in
`/var/lib/agentos/deploy/previous`:
```
cd /opt/agentos
sudo -u agentos git checkout --detach "$(cat /var/lib/agentos/deploy/previous)"
sudo -u agentos -H sh -c '~/.local/bin/uv sync --frozen'
sudo systemctl restart agentos
```
Before the updater exists, use `git log --oneline -5` and check out the commit you want.
If the box itself is broken, restore last night's EBS snapshot in the EC2 console.

**Stop everything at once:** `sudo systemctl stop agentos agentos-update.timer`.

## When something fails, paste back

1. The command you ran and its exit code (`echo $?`).
2. `journalctl -u agentos -n 50 --no-pager` (and `-u agentos-update` for an update problem).
3. `cd /opt/agentos && git log -1 --oneline`.

Before pasting, remove anything that looks like a key (`sk-`, `AIza`, `gsk_`, long random strings)
and any personal text. AgentOS never logs keys, but a command you typed might show one. Never paste
`/etc/agentos/keys.env` or a pairing code.

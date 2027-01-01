# Hosted Sakha: day-to-day

Log in over Tailscale as `sakha-ops`, or as `ubuntu` for anything that needs more:
`ssh sakha-ops@100.x.y.z`. Set-up steps are in [QUICKSTART.md](QUICKSTART.md).

| To | Run |
|---|---|
| See if it runs | `sudo systemctl --no-pager status sakha` |
| Read the last log lines | `journalctl -u sakha -n 100 --no-pager` |
| Follow the log live | `journalctl -u sakha -f` |
| See the figures (tasks, spend, errors) | as `ubuntu`: `sudo -u sakha -H /opt/sakha/.venv/bin/sakha monitor` |
| Restart | `sudo systemctl restart sakha` (running tasks stop and are logged as "server stopping") |
| Pair a device | as `ubuntu`: `sudo -u sakha -H /opt/sakha/.venv/bin/sakha devices add NAME --kind device` |
| Unpair a device | as `ubuntu`: `sudo -u sakha -H /opt/sakha/.venv/bin/sakha devices revoke NAME` |
| See the updater's history | `journalctl -u sakha-update -n 50 --no-pager` *(after 162)* |

**Update keys** (as `ubuntu`, on the box only): `sudo nano /etc/sakha/keys.env`, then
`sudo systemctl restart sakha`. If a key leaked, first revoke it at the provider, then put the new one in.

**Roll back by hand** (as `ubuntu`). The updater keeps the last good commit in
`/var/lib/sakha/deploy/previous`:
```
cd /opt/sakha
sudo -u sakha git checkout --detach "$(cat /var/lib/sakha/deploy/previous)"
sudo -u sakha -H sh -c '~/.local/bin/uv sync --frozen'
sudo systemctl restart sakha
```
Before the updater exists, use `git log --oneline -5` and check out the commit you want.
If the box itself is broken, restore last night's EBS snapshot in the EC2 console.

**Stop everything at once:** `sudo systemctl stop sakha sakha-update.timer`.

## When something fails, paste back

1. The command you ran and its exit code (`echo $?`).
2. `journalctl -u sakha -n 50 --no-pager` (and `-u sakha-update` for an update problem).
3. `cd /opt/sakha && git log -1 --oneline`.

Before pasting, remove anything that looks like a key (`sk-`, `AIza`, `gsk_`, long random strings)
and any personal text. Sakha never logs keys, but a command you typed might show one. Never paste
`/etc/sakha/keys.env` or a pairing code.

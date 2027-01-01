# Upgrading from the old name

Sakha was called AgentOS before. This page names the old things on purpose, so it is the one place (with the migration code) where the old name stays.

## On your computer
On the first start, Sakha offers to move the old folder `~/.agentos` to `~/.sakha` and to copy your saved keys to the new keychain name. Nothing moves without your yes, and old keys are deleted only after a second yes. If the old background server is still running, stop it first with `agentos stop` (the old command). Variables named `AGENTOS_*` are no longer read: rename them to `SAKHA_*`.

## On a server in Docker
The data volume was called `agentos-data` and is now `sakha-data`, and the home inside it moved from `/data/.agentos` to `/data/.sakha`. Stop the old container with the old compose file first (`docker compose down`, without `-v`), then either:

1. Copy the old volume into the new one and rename the folder inside it:
   ```
   docker volume create sakha-data
   docker run --rm -v agentos-data:/from -v sakha-data:/to alpine sh -c 'cp -a /from/. /to/ && mv /to/.agentos /to/.sakha'
   ```
   Check that the new server starts and shows your data, then remove the old volume with `docker volume rm agentos-data`.
2. Or keep the old volume: in `docker-compose.yml` declare `sakha-data` as external with `name: agentos-data`, and rename the folder inside it once with the command above (`mv /to/.agentos /to/.sakha`, run on that volume).

The container user is the same (uid 10001), so file ownership is kept by `cp -a`.

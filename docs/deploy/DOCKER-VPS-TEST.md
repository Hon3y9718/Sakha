# Testing the Docker install on the VPS (owner steps)

Ports 80 and 443 and the other project's containers, networks and volumes are not touched: everything here is named `agentos-` and publishes only `127.0.0.1:8765`.

1. `docker ps` and `docker network ls`, `docker volume ls`: note them (for the "nothing else changed" check at the end).
2. `git clone <repo> agentos && cd agentos && git checkout docker-install` (or the step's pull request branch).
3. `docker compose up -d --build`, then `docker compose ps` (state running).
4. `docker exec agentos-server agentos --version` and `docker exec agentos-server id -u` (10001).
5. Sandbox: `docker exec agentos-server agentos doctor`. If the shell sandbox fails with a user-namespace or permission error, add `- apparmor=unconfined` under `security_opt` in `compose.yaml`, `docker compose up -d`, and try again; report which it was. Also run a real sandboxed shell command; if it fails on mounting /proc, try `systempaths=unconfined` in `security_opt` and report that.
6. First start: `docker exec agentos-server ls -A /data` shows `.agentos` and `AgentOS` (the workspace); `docker exec agentos-server agentos folders` lists `/data/AgentOS` (and `/data`), never a host folder. Data: `docker exec agentos-server ls -A /data /data/.agentos`; `docker compose down`, `docker compose up -d`, and the same files are still there. Nothing is written elsewhere: `docker diff agentos-server` lists only /data-free paths (empty or /tmp).
7. Pair: `docker exec -it agentos-server agentos devices add test` prints a code. From the VPS, `curl -s http://127.0.0.1:8765/` answers; from outside the VPS the port is closed (`ss -ltn | grep 8765` shows 127.0.0.1 only).
8. Other project: `docker ps`, `docker network ls`, `docker volume ls` again: only the `agentos-` entries are new; the music player still answers on its address.
9. Clean up: `docker compose down -v` (this removes the `agentos-data` volume and everything in it) and `docker rmi agentos-local`.

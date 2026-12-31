# Hosted AgentOS on one EC2 instance: quick start

You (the owner) can do every step alone. If you let the coordinator help, it uses only the
`setup-admin` user from step 3. It never gets your AWS keys or console, and never sees a model key or
the Google secret. Every command it runs goes into [OPS-LOG.md](OPS-LOG.md).
Design and reasons: `docs/design/deployment.md`. Daily use: [OPS.md](OPS.md).

Steps marked *(after 76)* or *(after 162)* need code that is not built yet. Until then, use the
stand-in shown in that step.

1. **Create the instance.** In the EC2 console: Ubuntu Server 24.04 LTS, x86_64, `t3.medium`
   (2 vCPU, 4 GB), 30 GB gp3 disk, your own key pair. Security group: **no inbound rules**, except
   SSH (22) from your own IP until step 4 is done. Turn on daily EBS snapshots (Data Lifecycle Manager).

2. **Log in and update** as `ubuntu` with your key:
   `sudo apt update && sudo apt -y full-upgrade && sudo reboot`

3. **(Only if the coordinator helps) Add a temporary admin.** Make a key pair just for this. Do not
   reuse your own key. Then:
   ```
   sudo adduser --disabled-password --gecos "" setup-admin
   echo 'setup-admin ALL=(ALL) NOPASSWD:ALL' | sudo tee /etc/sudoers.d/setup-admin
   sudo chmod 440 /etc/sudoers.d/setup-admin
   sudo install -d -m 700 -o setup-admin -g setup-admin /home/setup-admin/.ssh
   echo 'PASTE THE PUBLIC KEY HERE' | sudo tee /home/setup-admin/.ssh/authorized_keys
   sudo chown setup-admin: /home/setup-admin/.ssh/authorized_keys
   ```
   Delete this user at step 12.

4. **Private network (Tailscale).**
   `curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up --ssh`
   Open the login link it prints. Install Tailscale on your Mac (and phone) with the same account.
   Then **delete the SSH rule from the security group**: from now on you reach the box only through
   Tailscale. Find its address with `tailscale ip -4` (it starts with `100.`).

5. **Packages for the shell sandbox:** `sudo apt -y install git bubblewrap socat ripgrep`
   Node 22 is not in Ubuntu's own packages, so install it from nodejs.org:
   ```
   V=v22.12.0; cd /tmp
   curl -fsSLO https://nodejs.org/dist/$V/node-$V-linux-x64.tar.xz
   curl -fsSL https://nodejs.org/dist/$V/SHASUMS256.txt | grep "node-$V-linux-x64.tar.xz" | sha256sum -c
   sudo tar -C /usr/local --strip-components=1 -xJf node-$V-linux-x64.tar.xz && node --version
   ```

6. **Let only bubblewrap use user namespaces.** Ubuntu 24.04 blocks this by default. This rule
   unblocks bubblewrap alone, not the whole machine:
   ```
   sudo tee /etc/apparmor.d/bwrap <<'EOF'
   abi <abi/4.0>,
   include <tunables/global>
   profile bwrap /usr/bin/bwrap flags=(unconfined) {
     userns,
   }
   EOF
   sudo apparmor_parser -r /etc/apparmor.d/bwrap
   ```
   Check it: `bwrap --unshare-user --ro-bind / / true && echo ok` prints `ok`.

7. **Users.** `agentos` runs the server and cannot log in. `agentos-ops` is for checking and
   restarting the service; it cannot read AgentOS's files or keys.
   ```
   sudo adduser --system --group --home /var/lib/agentos --shell /usr/sbin/nologin agentos
   sudo chmod 700 /var/lib/agentos
   sudo adduser --disabled-password --gecos "" agentos-ops
   sudo usermod -aG systemd-journal agentos-ops
   sudo tee /etc/sudoers.d/agentos-ops <<'EOF'
   agentos-ops ALL=(root) NOPASSWD: /usr/bin/systemctl restart agentos, /usr/bin/systemctl --no-pager status agentos
   EOF
   sudo chmod 440 /etc/sudoers.d/agentos-ops && sudo visudo -c
   ```
   `agentos-ops` reads logs through the journal group, so it needs no sudo for that. Every sudo
   command has a fixed form with no pager, because a pager running as root can start a shell.

8. **Get the code from `main`.**
   ```
   sudo install -d -o agentos -g agentos /opt/agentos
   sudo -u agentos git clone https://github.com/Hon3y9718/Sakha.git /opt/agentos
   sudo -u agentos sh -c 'curl -LsSf https://astral.sh/uv/install.sh | sh'
   cd /opt/agentos && sudo -u agentos -H sh -c '~/.local/bin/uv sync --frozen && cd srt-runner && npm ci --ignore-scripts'
   ```

9. **Settings and keys. Type these on the box yourself, never in a chat.**
   `sudo -u agentos -H /opt/agentos/.venv/bin/agentos setup` writes the settings to
   `/var/lib/agentos/.agentos/config.toml`. If it asks for a key, skip that step: keys go in the file below. Then set this in its `[server]` section:
   `listen = "100.x.y.z"`, which is your `tailscale ip -4`.
   Keys: `sudo install -d -m 700 /etc/agentos && sudo nano /etc/agentos/keys.env`. Put one line per
   key, for example `OPENAI_API_KEY=...`. Then run `sudo chmod 600 /etc/agentos/keys.env`.
   Give the box its own key with a low spending limit at the provider.
   *(After 76, keys move to the systemd credentials folder. The file stays root-only.)*

10. **Run it as a service.**
    ```
    sudo tee /etc/systemd/system/agentos.service <<'EOF'
    [Unit]
    Description=AgentOS headless server
    After=network-online.target tailscaled.service
    Wants=network-online.target
    [Service]
    User=agentos
    Group=agentos
    EnvironmentFile=/etc/agentos/keys.env
    ExecStart=/opt/agentos/.venv/bin/agentos serve --foreground
    Restart=on-failure
    NoNewPrivileges=yes
    ProtectSystem=strict
    ReadWritePaths=/var/lib/agentos
    PrivateTmp=yes
    ProtectKernelModules=yes
    ProtectControlGroups=yes
    [Install]
    WantedBy=multi-user.target
    EOF
    sudo systemctl daemon-reload && sudo systemctl enable --now agentos
    ```
    Check it: `sudo journalctl -u agentos -n 5` shows one start line with the address and the
    sandbox state. *(After 76: `agentos serve --check` must pass first. This unit becomes
    `deploy/agentos.service`.)* Do not add `RestrictNamespaces=`, because the sandbox needs namespaces.

11. **Pair your Mac.** On the box:
    `sudo -u agentos -H /opt/agentos/.venv/bin/agentos devices add mac --kind device`
    prints a one-time code. On the Mac: `agentos remote add http://100.x.y.z:8765`, then type the
    code. Test it: `agentos remote run "say hello"`. The phone pairs the same way once its app
    exists (step 10 of the build order).

12. **Finish.** Delete the temporary admin, as `ubuntu` in your own session:
    ```
    sudo pkill -u setup-admin; sudo deluser --remove-home setup-admin
    sudo rm /etc/sudoers.d/setup-admin && sudo visudo -c
    ```
    If you want the coordinator to keep restarting and reading logs, put its public key in
    `/home/agentos-ops/.ssh/authorized_keys`, and nothing more. Automatic updates from `main`:
    see "Continuous deployment" in `docs/design/deployment.md` *(after 162)*.

**Google (Gmail, Drive, Calendar), later.** Google's sign-in sends your browser back to a
`127.0.0.1` address on the box. Do not open a port for it. Forward it over Tailscale SSH from the Mac:
`ssh -L PORT:127.0.0.1:PORT agentos-ops@100.x.y.z`, then open the sign-in link on the Mac.
This is better than a Tailscale HTTPS name because nothing new is published and the Google client
stays a loopback one. You type the Google OAuth secret on the box yourself.

**Outbound hosts (the full list the owner approved on 2026-12-25; any other host needs the owner first):**
- Ubuntu's package mirrors (the EC2 regional mirror and `security.ubuntu.com`): system packages.
- Tailscale's control and download hosts (`*.tailscale.com`, `pkgs.tailscale.com`, `login.tailscale.com`): the private network.
- `nodejs.org`: Node 22 for the shell sandbox's runner.
- `astral.sh`: the uv installer.
- `github.com`: the AgentOS code, and the Python builds that uv downloads.
- `registry.npmjs.org`: the runner's one npm package (srt).
- `api.github.com`: whether CI passed on a commit, for the updater (item 162).
- The model providers you configured, for example `api.openai.com` or `generativelanguage.googleapis.com`.

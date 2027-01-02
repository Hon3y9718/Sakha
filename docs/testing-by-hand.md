# Testing Sakha by hand

How to wipe Sakha, put it back, and try each part yourself. Each part says what to do and what you should see; if you see something else, that is a bug worth writing down.

## The loop

1. **Wipe.** `sakha uninstall --complete-removal` lists everything it would remove (your Sakha folder, connector state, the `~/Sakha` workspace, the folders and keychain names from before the rename, a running server, every installed copy) and deletes nothing until you type `uninstall`. It ends with `clean: nothing of Sakha is left`, or names what is left. Add `--keep-audit FILE` to keep a copy of the audit log first. **It also deletes your keys from the keychain: you type them again.**
2. **Reinstall.** `uv run python scripts/reset_sakha.py --install CHANNEL` does both steps in one go (add `--yes` to skip the typed word, `--version X` to pick a release). Channels: `pypi`, `npm`, `brew`, `script` (the release's `install.sh`, needs `--version`), and `checkout` (this repository, for testing your latest code).
3. **Check.** `sakha --version`, then `sakha doctor`. On a fresh install it says there is no model and no key yet: that is right.

To test against a release, use `--install pypi --version 0.0.1` (or `npm`, `brew`). `checkout` tests the code in this folder, which may be ahead of any release.

## A clean Linux machine (the container)

`scripts/container_test.sh up --version 0.0.1` makes one container named `sakha-test` (Debian, Node 22, the shell sandbox tools) and installs that release in it as an ordinary user. It needs Docker running (on this Mac: `colima start`). It mounts none of your folders and publishes the web port on `127.0.0.1:18765` only.

- Open a shell: `docker exec -it -u node sakha-test bash`, then `export PATH=$HOME/.local/bin:$PATH`.
- Remove it: `scripts/container_test.sh down`. It touches no other container.
- `--dry-run` prints the `docker` commands without running them.

The container cannot test: the macOS keychain (it has none, so keys come from environment variables), a browser sign-in (Google), Homebrew, and the macOS shell sandbox. Use your Mac for those. It is the right place to test a first install, the Linux sandbox and the server.

## The parts

### First run
- Do: after a wipe, type `sakha`.
- See: two questions only, the provider (Enter picks OpenAI), then your key typed hidden. No question about folders. Then the chat opens.
- Also try: `sakha setup --check`, and a wrong key (the error should name the fix, never print the key).

### Chat and tools
- Do: ask it to list the files in `~/Sakha`, to create a file there, then to overwrite or delete that file.
- See: listing and creating happen without a question; overwrite, edit and delete stop and show you the change first. `/audit` shows each step.
- Also try: `/help`, `/model`, `/tasks`, Esc to stop a running task.

### Folder access
- Do: `sakha folders list`, then ask it to read a file in a folder that is not listed, then `sakha folders add PATH --read`.
- See: default read folders (Desktop, Documents, Downloads...) and `~/Sakha` with where each came from; a folder that is not listed raises a confirm dialog with the full path; `sakha folders reset` offers the defaults again.

### Server, web and pairing
- Do: `sakha serve`, `sakha status`, open `http://127.0.0.1:8765` in a browser, then `sakha devices add mybrowser --kind device` and type the code on the pairing page.
- See: the server says where it listens; the page asks for the one-time code; after pairing you can chat in the browser, and a risky step shows an approval page that only a paired device can answer. `sakha devices list` shows the device, `sakha devices revoke mybrowser` ends its session. `sakha stop` stops the server.
- Also try: a client code in the browser (`--kind client`) must be refused.

### MCP (another agent uses Sakha)
- Do: `sakha devices add myagent --kind client`, then start `sakha mcp` with the token in `SAKHA_CALLER_TOKEN` from the agent's own settings.
- See: the other agent can send Sakha a task; a risky step waits for your yes on your own device. The agent cannot approve its own request, and its token cannot answer approvals.

### Google
- Do: follow `docs/setup/google-oauth.md` once to make the OAuth client, then `sakha connect google --client-file PATH`. A spare Google account is safer for the first try. `sakha disconnect google` undoes it.
- See: a browser sign-in on your Mac; the client secret and token go to the keychain and are never printed. Ask the chat about your calendar or mail. It drafts, it never sends without your yes.
- Needs: your Mac, not the container.

### Standing orders
- Do: `sakha orders add morning "every weekday at 08:30" "say good morning"`, then `sakha orders list`.
- See: it asks before adding; `pause`, `resume` and `delete` change its state; with the server running, an order that is due starts a task in the audit log, and a risky step in it waits for your approval like any other.

### The wipe itself
- Do: after setting up a few of the parts above, run the wipe.
- See: the list includes your folders, keychain names (names only, never values), the server and the copies it found. After your typed word, the final line is `clean: nothing of Sakha is left`. Anything else should name what is left and exit with 1.
- Also try: a symlink named `~/Sakha` (it must be refused, not followed), and a `.env` file inside `~/Sakha` (it is left in place).

## Things to know

- A wipe deletes real data: `~/Sakha` is treated as yours and is removed. Copy out anything you want to keep first.
- The keychain cannot be listed, so the wipe deletes the entries Sakha can name (its provider keys, remote key, and connector secrets from your config). A name you chose yourself outside the config is not found.
- Live model calls cost money. Keep tests on the cheap model you set (`openai:gpt-4.1-mini`).

# Setup: steps outside AgentOS

Everything the owner has to do **outside** the AgentOS code lives here: websites, consoles and
accounts that AgentOS needs but cannot create for you. One page per task, plain steps, in order.

Rules for these pages:
- Never put a key, secret, token, password, client secret, account id or personal address in them.
  Say where the value goes (the hidden prompt, the keychain), not what it is.
- Each page says when it was last checked and what to do if a label on the website has changed.
- When a step changes on the website, fix the page and say so in the commit.
- Agents never do these steps for you. They need your own sign-in.

| Page | What it sets up | Needed for |
|---|---|---|
| `google-oauth.md` | Google Cloud project, consent screen and an OAuth client | Gmail, Drive and Calendar through Google's MCP servers (`agentos connect google`) |

Setup steps that already exist elsewhere:
- Hosting the server on a VPS: `docs/deploy/QUICKSTART.md` and `docs/deploy/OPS.md`.
- GitHub release environment and branch protection: `docs/design/ci.md`.

To be written here when we get to them: model provider keys per provider, the GitHub `release`
environment, a microphone and speech engine check for voice, installing the pinned OS-control
driver, and a Flutter and phone setup for the mobile app.

# Google: create an OAuth client for AgentOS

**Needed for:** Gmail, Drive and Calendar through Google's own MCP servers (`agentos connect
google`). Design: `docs/design/mcp.md`, section "Google Workspace: only through Google's MCP
servers".
**You do this yourself**, signed in to your own Google account. AgentOS never creates the project
for you and never sees your password.
**Last written:** 2026-12-25, from the design page and Google's setup guide
(`developers.google.com/workspace/guides/configure-mcp-servers`). The menu names below are from
memory of Google Cloud Console; Google renames them from time to time. If a label differs, follow
the nearest one and update this page afterwards.
**Time:** about 15 minutes. **Cost:** nothing.

## Before you start

- Use a Google account you are happy to test with. A spare account is safer for the first run: an
  agent will read mail and calendar, and later may draft messages. Start read-only.
- Use a browser where you are signed in as that account.
- AgentOS uses Google's **MCP servers only**. It never calls the Gmail, Drive or Calendar REST
  APIs, so the REST toggles alone are not enough.

## 1. Project and services

1. Open Google Cloud Console and select or create a project (for example `agentos-personal`).
2. Enable the APIs for Gmail, Drive and Calendar.
3. Enable the three **MCP services** in the same project: Gmail, Drive and Calendar. They have their
   own toggles. Google's setup guide lists them. The servers are at `gmailmcp.googleapis.com`,
   `drivemcp.googleapis.com` and `calendarmcp.googleapis.com`.

## 2. The consent screen (the app's identity)

1. Open **Google Auth Platform** (older name: APIs & Services, then OAuth consent screen). Press
   **Get started** if asked.
2. App name: `AgentOS personal`. Support email: your own address.
3. Audience: **External**. (Internal exists only for a Google Workspace organisation.)
4. Contact email: your address. Accept the policy and press **Create**.

## 3. Add yourself, then publish

1. Open **Audience**.
2. Under **Test users**, add your own address (and the spare test account, if you use one).
3. Press **Publish app** and confirm, so the status reads **In production**. In Testing mode,
   Google expires refresh tokens after 7 days, so AgentOS would stop working every week. (This is
   general Google OAuth behaviour. Google's MCP pages do not state it.)
4. An "app not verified" warning will appear when you sign in. It is expected for a personal app.
   You are the only user. Review the access it lists, then continue.

## 4. Scopes (what the app may ask for)

1. Open **Data Access** and press **Add or remove scopes**.
2. Add only these to start:
   - Gmail: `gmail.readonly` and `gmail.compose`
   - Drive: `drive.readonly` and `drive.file`
   - Calendar: `calendar.events`
3. Save. Google marks some as sensitive or restricted. That is normal.

Do not add `gmail.modify`, full Drive access or anything else unless the design page says so.
AgentOS registers no delete tools, and writes (drafts, events) always ask you first.

## 5. Create the OAuth client

1. Open **Clients** and press **Create client**.
2. Application type: **Desktop app**. Name: `agentos-desktop`.
3. If you see the box **"Use this client for an AI-powered agent"**, tick it. This is Google's
   wording.
4. Press **Create**. You get a **Client ID** and a **Client secret**.

## 6. Keep the secret safe

- Do **not** paste the client ID or secret into chat, a file, an email, a ticket or a note.
- If Google offers **Download JSON**, you do not need it. If you download it anyway, keep it in a
  private folder and delete it once AgentOS has stored the values.
- You can reopen **Clients** later to see the client ID. If you lose the secret, create a new one
  there and delete the old one.

## 7. Connect AgentOS (after the connect command is released)

1. Run `agentos connect google`.
2. It explains what it needs and asks for the client ID and the secret in a **hidden prompt**. They
   go straight into your keychain, never into a file.
3. Your browser opens. Choose the account, read what is requested, and approve.
4. AgentOS prints exactly which scopes Google granted. If a scope is missing, go back to step 4,
   add it, and run the connect command again.
5. Everything starts **off**. Turn on only the services you want.

On a headless server there is no browser. Sign in on another machine and move the token as the
design page describes.

## 8. Check it worked

- `agentos connectors list` shows the three Google connectors and whether each is on.
- Ask for something read-only, such as "what is on my calendar tomorrow".
- Anything that writes (a draft, an event) stops and asks you first. If a write goes through without
  asking, stop and report it.

## Disconnect or start over

- `agentos disconnect google` deletes the tokens locally and revokes them at Google.
- To remove the app's access yourself: Google Account, Security, "Third-party access", select
  AgentOS, **Remove access**.
- To delete everything: in Cloud Console, **Clients**, delete `agentos-desktop`, or delete the whole
  project.

## If something fails

| Symptom | Likely cause | Fix |
|---|---|---|
| Sign-in page says access blocked or app not verified, with no option to continue | Your address is not a test user, or the app type is wrong | Step 3: add yourself; confirm **External** |
| Works for a week, then stops | App is still in **Testing** | Step 3: publish to **In production**, then connect again |
| "Access denied" on a tool | Scope missing, or the MCP service is not enabled | Steps 1 and 4 |
| `redirect_uri_mismatch` | Client type is not **Desktop app** | Step 5: create a Desktop client |
| Quota or rate-limit message | Google's per-minute limits | Wait; AgentOS backs off and says so |

## What AgentOS will and will not do with it

- Talks only to `accounts.google.com`, `oauth2.googleapis.com` and the three MCP hosts above.
- Keeps the client secret and refresh token only in the keychain. They never appear in config,
  logs, the audit log, prompts or test files.
- Registers no delete tools. Sending and other writes ask you each time, on your own device.
- Deletes anything it stored that came from Google data after 30 days.

## Giving AgentOS the client

Download the client JSON from the console and keep it outside any repository. Then run `agentos connect google --client-file PATH` (it reads the `installed` or `web` keys and keeps them only in the secret store), or run `agentos connect google` and type the client ID and secret into the hidden prompts.

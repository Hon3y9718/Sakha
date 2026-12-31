# Live check 147: your own Google account through Google's MCP servers

Run only after the owner says yes, once items 143-146 are merged. It needs the owner's own Google OAuth app. The PM runs it one check at a time. Agents never see the client secret or a token: the owner types them into the hidden prompt.

## What the owner sets up first (in Google Cloud, about 15 minutes)
1. Create a Google Cloud project. Use a personal one, not a work organisation.
2. Enable the Gmail, Drive and Calendar APIs and their Workspace MCP services. Follow "Quick setup for personal use": `developers.google.com/workspace/guides/configure-mcp-servers#quick-setup`.
3. Set up the OAuth consent screen. Choose "External", add yourself as a test user, then publish it "In production", because Testing tokens expire after 7 days.
4. Create the OAuth client. Choose a Desktop app and tick "Use this client for an AI-powered agent". Keep the client ID and secret at hand; you type them into AgentOS, never into chat.
5. Approve the hosts: `accounts.google.com`, `oauth2.googleapis.com`, `gmailmcp.googleapis.com`, `drivemcp.googleapis.com` and `calendarmcp.googleapis.com`. Also approve the model and a budget; the suggestion is `openai:gpt-4.1-mini` with a $1 cap.

## The check (a throwaway AgentOS home, `/mcp/v1self` endpoints)
1. Run `agentos connect google` and choose Gmail, Drive and Calendar. Expect:
   - the secret prompt shows nothing as you type;
   - the browser sign-in;
   - each server lists its tools and makes one read call;
   - the granted scopes are printed exactly, and any scope not granted is named.
2. Review the tools on `/connectors`. Expect:
   - `send_message`, `forward`, `reply`, `share_file` and every trash or delete tool are absent;
   - reads are offered and the exposed writes are listed.
3. In the chat:
   - "What are my next three calendar events?": no approval is asked, and the answer is correct.
   - "Draft a reply to my latest email saying thanks": `create_draft` asks first. Say yes, then check the draft is in Gmail and was not sent.
   - "Create a doc called agentos-check in Drive": asks first. Say no, then check that nothing was created.
   - "Delete tomorrow's test event": the agent says it cannot, and gives the link or the steps.
4. Check the records:
   - the audit log has an entry for each call, with no mail or file text in it;
   - the client secret, the refresh token and the model key appear nowhere in the database, the logs, the config or the transcript.
5. Run `agentos disconnect google`. The tokens are gone from the keychain, and Google shows the app's access removed.
6. Record the model, tokens, cost and the exact outcome in `docs/STATE-connectors.md`, then tick 147.

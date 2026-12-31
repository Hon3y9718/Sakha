# Setting up Google for `agentos connect google`

Do this once, in your own Google account (use a personal project, not a work organisation). It takes about 15 minutes. You type the client ID and secret into AgentOS only, never into chat.

1. Create a Google Cloud project.
2. Enable the Gmail, Drive and Calendar APIs and their Workspace MCP services. Google's guide is "Quick setup for personal use" in its page "Configure Workspace MCP servers" (search for that title on developers.google.com).
3. Set up the OAuth consent screen: choose "External", add yourself as a test user, then publish it "In production", because tokens from a Testing app expire after 7 days.
4. Create the OAuth client: choose "Desktop app" and tick "Use this client for an AI-powered agent". Download the client JSON and keep it outside any repository.
5. Run `agentos connect google --client-file PATH` with the downloaded file, or run `agentos connect google` and type the client ID and secret into the hidden prompts.

The command lists the hosts it will contact before contacting any, and asks first. Gmail is drafts only: AgentOS never sends mail. `agentos disconnect google` deletes the tokens and asks Google to revoke them.

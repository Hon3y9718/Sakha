---
title: "Add a Google account"
description: "Connect Gmail, Drive and Calendar through Google's own MCP servers with your own Google sign-in client."
---

Sakha reaches Gmail, Drive and Calendar only through Google's own MCP servers, with a sign-in you create under your own Google account. It never sees your Google password and never calls Google's older REST APIs. Setup has two halves: create a small OAuth client in Google's console, then run one command here. The first half takes about 15 minutes.

## The flow

<svg role="img" viewBox="0 0 420 218" width="100%" style="max-width:420px" xmlns="http://www.w3.org/2000/svg">
<title>Google connection</title>
<defs><marker id="ag" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
<rect x="4" y="4" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="26.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Create an OAuth client in Google Cloud Console</text>
<line x1="210.0" y1="40" x2="210.0" y2="60" stroke="currentColor" stroke-width="1.5" marker-end="url(#ag)"/>
<rect x="4" y="62" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="84.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">agentos connect google</text>
<line x1="210.0" y1="98" x2="210.0" y2="118" stroke="currentColor" stroke-width="1.5" marker-end="url(#ag)"/>
<rect x="4" y="120" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="142.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Browser sign-in, scopes printed</text>
<line x1="210.0" y1="156" x2="210.0" y2="176" stroke="currentColor" stroke-width="1.5" marker-end="url(#ag)"/>
<rect x="4" y="178" width="412" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="210.0" y="200.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Reads run, writes always ask</text>
</svg>

## Part 1: create the OAuth client

Follow `docs/setup/google-oauth.md` in the repository. In short:

1. In Google Cloud Console, create or choose a project. Enable the Gmail, Drive and Calendar APIs, and the three MCP services in the same project.
2. Set up the consent screen with audience External, add your own address as a test user, then publish the app so refresh tokens do not expire after seven days. An "app not verified" warning is normal for a personal app.
3. Add only the scopes you need to start: `gmail.readonly` and `gmail.compose` for Gmail, `drive.readonly` and `drive.file` for Drive, and `calendar.events` for Calendar.
4. Create an OAuth client of type Desktop app. Keep the client ID and secret private: never paste them into a chat, file or ticket.

A spare Google account is a good first test, because an agent will read mail and calendar.

## Part 2: connect Sakha

1. Run the wizard:

   ```
   agentos connect google --client-file PATH-TO-CLIENT-JSON
   ```

   Without `--client-file` it asks for the client ID and secret in hidden prompts. They go straight to the keychain, never to a file.
2. It asks which services to connect (Gmail, Drive, Calendar; Enter for all) and whether to also allow drafts, new files and events. The default is read-only.
3. Your browser opens. Choose the account, read what is requested and approve. The wizard then checks each service and prints which scopes Google granted.
4. Confirm with `agentos connectors list`, which shows the three Google connectors and whether each is on.
5. Open the chat with `agentos` and ask for something read-only, such as "what is on my calendar tomorrow".

Anything that writes, such as a draft or an event, stops and asks you first. If a write ever goes through without asking, stop and report it. Like other connectors, they run inside the terminal chat. See [Connectors and MCP](/architecture/connectors-and-mcp/).

## On a server with no browser

Sign-in needs a browser. On a headless server, sign in through a port forward from a machine that has one, as the design notes describe, or connect on your own computer. Read `docs/setup/google-oauth.md` and `docs/design/deployment.md` for the current steps before you try it.

## Without a Google sign-in

Two simpler routes need no OAuth and never touch Google's APIs: `agentos connect drive-folder [PATH]` for a folder synced to your machine, and `agentos connect calendar-ical` for a calendar address.

## Disconnect

```
agentos disconnect google
```

This ends the sign-in at Google and deletes its secrets here. You can also remove access in your Google Account under third-party access.

## Next

Continue with [Add an MCP server](/workflows/add-mcp-server/).

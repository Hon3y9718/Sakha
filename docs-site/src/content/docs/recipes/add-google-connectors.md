---
title: "Add Google connectors"
description: "Create your own Google client, sign in once, and let Sakha read Gmail, Drive and Calendar."
---

This recipe connects Gmail, Drive and Calendar. It takes about 15 minutes and costs nothing. You create your own Google sign-in client, because Sakha does not ship one and never sees your Google password. Sakha reaches Google only through Google's own MCP servers, never through the ordinary Google web APIs.

Use a Google account you are happy to test with. A spare account is safer the first time. Start read-only.

## 1. Set up the client in Google Cloud

You do this yourself, signed in to the account. Google renames menu items now and then, so follow the nearest label if one differs.

1. In Google Cloud Console, select or create a project.
2. Enable the Gmail, Drive and Calendar APIs, and then the three MCP services for them in the same project.
3. Open Google Auth Platform and set up the consent screen. Choose the audience External. Give it an app name and your own email as the contact.
4. Add your own address as a test user, then press Publish app so the status is In production. In testing mode Google expires refresh tokens after 7 days, and Sakha would stop working every week.
5. Under Data Access add only these scopes to start: `gmail.readonly` and `gmail.compose` for Gmail, `drive.readonly` and `drive.file` for Drive, `calendar.events` for Calendar. Sakha registers no delete tools.
6. Under Clients, create a client of type Desktop app.

When you sign in, Google shows an "app not verified" warning. That is expected for a personal app with you as the only user. Read the access it lists, then continue.

Do not paste the client ID or secret into a chat, file, email or note.

## 2. Connect Sakha

If you downloaded the client as a JSON file, keep it outside any repository and give its path:

```
agentos connect google --client-file ~/Downloads/client.json
```

Or run `agentos connect google` and type the client ID and secret into the hidden prompts. They go straight into your keychain, never into a file.

The command then:

1. Lists the hosts it will contact and asks.
2. Asks which services you want (Enter for all) and whether to also allow drafts, new files and events. The default is read-only.
3. Opens your browser so you can pick the account and approve.
4. Prints which scopes Google actually granted, and which were not.

If a scope is missing, add it in Google Console (Data Access) and run the command again.

## 3. Check it

```
agentos connectors list
```

You should see the three Google connectors. Then ask something read-only, such as "what is on my calendar tomorrow".

Anything that writes (a draft or an event) stops and asks you first. If a write ever goes through without asking, stop and report it.

## Without a Google sign-in

Two lighter options need no client:

```
agentos connect drive-folder
agentos connect calendar-ical
```

The first reads a Drive folder that is already synced to your disk. The second reads a calendar from its iCal address, which it asks you for.

## On a server with no screen

Google sends your browser back to a `127.0.0.1` address, and a headless server has no browser. Forward that port over an SSH tunnel from your own computer and open the sign-in link there. See [Install on a VPS](/get-started/install-vps/) and [SSH tunnel](/networking/ssh-tunnel/).

## Disconnect or start over

```
agentos disconnect google
```

This ends the sign-in at Google and deletes its secrets here. To remove access from Google's side too, open your Google Account, Security, Third-party access, and remove the app. Data that came from Google is kept for 30 days and then deleted.

If it fails, the usual causes are: your address is not a test user, the client type is not Desktop app, or the app is still in testing mode and the token expired.

## Next

Continue with [Add any MCP server](/recipes/add-any-mcp-server/).

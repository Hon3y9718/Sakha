---
title: "Uninstall"
description: "What `agentos uninstall` lists, asks and removes, and what it deliberately leaves alone."
---

`agentos uninstall` removes Sakha's data and, when it can tell how it was installed, the program itself. It first lists everything it will delete, then asks you to type a word. It never deletes your code checkout, and it never deletes a `.env` file. This page walks through it and covers what to do yourself.

## The flow

<svg role="img" viewBox="0 0 440 218" width="100%" style="max-width:440px" xmlns="http://www.w3.org/2000/svg">
<title>Uninstall</title>
<defs><marker id="un" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs>
<rect x="4" y="4" width="432" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="220.0" y="26.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">agentos uninstall (optional --keep-audit)</text>
<line x1="220.0" y1="40" x2="220.0" y2="60" stroke="currentColor" stroke-width="1.5" marker-end="url(#un)"/>
<rect x="4" y="62" width="432" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="220.0" y="84.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">It lists what it will delete</text>
<line x1="220.0" y1="98" x2="220.0" y2="118" stroke="currentColor" stroke-width="1.5" marker-end="url(#un)"/>
<rect x="4" y="120" width="432" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="220.0" y="142.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">You type the word uninstall</text>
<line x1="220.0" y1="156" x2="220.0" y2="176" stroke="currentColor" stroke-width="1.5" marker-end="url(#un)"/>
<rect x="4" y="178" width="432" height="36" rx="6" fill="none" stroke="currentColor" stroke-width="1.5"/>
<text x="220.0" y="200.5" text-anchor="middle" font-family="sans-serif" font-size="13" fill="currentColor">Server stopped, folders and keychain entries deleted</text>
</svg>

## Steps

1. **Optionally keep the audit log.** Copy the history out first if you want a record of what agents did:

   ```
   agentos uninstall --keep-audit audit-copy.db
   ```

   The copy goes to a new private file. Sakha refuses to overwrite a file, to follow a link, or to write inside the folders it is about to delete.
2. **Run it.**

   ```
   agentos uninstall
   ```

3. **Read the list.** It prints:
   - the data folder with its size and file count (`~/.agentos` or `AGENTOS_HOME`);
   - the connector state folder, `.agentos-connectors`, next to it;
   - the keychain entries it can name: model key names, secrets named in your config, the connector secrets, and the paired-server token (names only);
   - the running server, if there is one;
   - how the program is removed.
4. **Answer the questions.** If there is an audit log and you did not pass `--keep-audit`, it offers to keep a copy first. Then it asks you to type the word `uninstall`. Anything else deletes nothing.
5. **It acts in order.** It stops the server, copies the audit log if asked, deletes the folders, deletes the keychain entries, and runs `uv tool uninstall agentos` if Sakha was installed as a uv tool.

With no terminal to ask in, it deletes nothing unless you pass `--yes`.

## What it refuses or leaves

- It refuses a data folder that is a link, is not a folder, is your own home folder or holds it, or does not look like a Sakha folder.
- The git clone of the code and its `.venv` are yours and stay. So does any `.env` file, even inside the data folder, and that folder stays too.
- It cannot list every keychain entry, because keychains cannot be listed. It removes the names it can work out.

## If you installed another way

If it is not a uv tool, it leaves the program where it is and tells you the command: `pipx uninstall agentos` for pipx, `brew uninstall agentos` for Homebrew. If you used the npm launcher, also run `npm uninstall -g @sakha-ai/sakha`. Then remove any service you created yourself, for example the systemd unit on a VPS, and Google access in your Google Account if you connected it. `agentos disconnect google` does the Google part first.

## Next

Continue with [The data folder](/files/data-folder/).

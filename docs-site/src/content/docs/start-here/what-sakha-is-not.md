---
title: "What Sakha is not"
description: "Honest limits of Sakha today, so you can decide if it fits before you invest time."
---

Sakha is early software. This page lists what it does not do, so nothing surprises you. Several items are planned; the roadmap page says which.

## It is not finished

The tracker lists what is on the main branch today: the core, the terminal chat, the file and shell tools, the permission gate, the audit log, evals with recorded replies, the web page, standing orders, remote use of a server, and an MCP client. Voice, the mobile app and OS control are not built. The project calls itself early development.

## It does not act on its own

- Agents act only when you give a command or when you created a standing order.
- It does not approve its own risky actions. Sending, deleting, paying, handling credentials and anything public always need your yes, from a paired device or the terminal.
- A program that calls Sakha (such as an MCP client) cannot approve either.

## It is not a hosted service

You run it yourself and bring your own model keys. There are no accounts and no Sakha-run cloud. Single user only; multi-user is a later version.

## It is not an operating system

It is a runtime on top of an existing OS. It is not a kernel or bootloader.

## Limits you will notice

| Area | Limit |
|---|---|
| Platforms | macOS and Linux only for the install channels. Windows is not supported. |
| OS control | Controlling your Mac's apps is planned. A headless server has no screen access. |
| Voice | Push-to-talk and wake word are planned, not built. |
| Phone | The Flutter app does not exist yet. See [Phone](/devices/phone/). |
| Google | Gmail drafts only: Sakha does not send, reply or forward. Google is reached only through Google's own MCP servers. |
| Shell | Commands run inside a sandbox, never outside it. The sandbox has limits; see [Sandbox limits](/safety/sandbox-limits/). |
| Models | It calls a model provider over the network, so it needs your key and costs what the provider charges. |
| Install | Package channels are written but v0.0.1 is not published yet. See [Install on a Mac](/get-started/install-mac/). |

## What it is for

A runtime where agents use tools for you under a permission gate, with a full audit log. If you need an unattended robot that sends email or pays bills with no questions, that is the opposite of this design.

## Next

Continue with [Concepts](/start-here/concepts/).

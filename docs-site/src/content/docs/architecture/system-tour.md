---
title: "System tour"
description: "A picture-first walk through the pieces of Sakha and the path one request takes through them."
---

This page is a guided picture of the whole system. Read the diagrams in order. Each one zooms in a little. The later pages in this section explain each piece in detail.

## 1. The big picture

You reach one server through a client. The server runs the agent, asks a model for text, checks every tool call against a permission gate, and writes everything to an audit log.

<svg viewBox="0 0 720 280" role="img" aria-labelledby="s1" xmlns="http://www.w3.org/2000/svg">
<title id="s1">Clients connect to the server, which holds the agent loop, gate, tools, audit log and talks to a model provider</title>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="10" y="30" width="150" height="40" rx="8"/><rect x="10" y="85" width="150" height="40" rx="8"/><rect x="10" y="140" width="150" height="40" rx="8"/><rect x="10" y="195" width="150" height="40" rx="8" stroke-dasharray="5 4"/>
<rect x="210" y="20" width="300" height="240" rx="12"/>
<rect x="230" y="50" width="120" height="40" rx="8"/><rect x="370" y="50" width="120" height="40" rx="8"/>
<rect x="230" y="110" width="120" height="40" rx="8"/><rect x="370" y="110" width="120" height="40" rx="8"/>
<rect x="230" y="170" width="120" height="40" rx="8"/><rect x="370" y="170" width="120" height="40" rx="8"/>
<rect x="560" y="50" width="150" height="50" rx="8"/><rect x="560" y="140" width="150" height="50" rx="8"/>
<path d="M160 50H208"/><path d="M160 105H208"/><path d="M160 160H208"/>
<path d="M490 75H558"/><path d="M552 70l6 5-6 5"/>
<path d="M490 130L558 160"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="85" y="55">Terminal</text><text x="85" y="110">Browser</text><text x="85" y="165">Other agents</text><text x="85" y="220">Phone (planned)</text>
<text x="360" y="40" font-weight="bold">Sakha server</text>
<text x="290" y="75">Sign-in</text><text x="430" y="75">Agent loop</text>
<text x="290" y="135">Permission gate</text><text x="430" y="135">Tools</text>
<text x="290" y="195">Audit log</text><text x="430" y="195">Standing orders</text>
<text x="635" y="72">Model provider</text><text x="635" y="88" font-size="12">receives text only</text>
<text x="635" y="162">Shell sandbox</text><text x="635" y="178" font-size="12">no network</text>
</g>
</svg>

## 2. Who may connect

A request meets three checks before it reaches the agent.

<svg viewBox="0 0 720 110" role="img" aria-labelledby="s2" xmlns="http://www.w3.org/2000/svg">
<title id="s2">A request passes the host check, the token check, and the kind check</title>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="10" y="30" width="130" height="50" rx="8"/><rect x="190" y="30" width="150" height="50" rx="8"/><rect x="390" y="30" width="150" height="50" rx="8"/><rect x="590" y="30" width="120" height="50" rx="8"/>
<path d="M140 55H188"/><path d="M340 55H388"/><path d="M540 55H588"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="75" y="60">Request</text><text x="265" y="50">1. Host check</text><text x="265" y="68" font-size="12">421 if wrong</text>
<text x="465" y="50">2. Token check</text><text x="465" y="68" font-size="12">401 if unknown</text><text x="650" y="50">3. Kind</text><text x="650" y="68" font-size="12">device or client</text>
</g>
</svg>

See [Host and origin checks](/networking/host-and-origin-checks/) and [Pairing and tokens](/networking/pairing-and-tokens/).

## 3. One task, step by step

<svg viewBox="0 0 740 150" role="img" aria-labelledby="s3" xmlns="http://www.w3.org/2000/svg">
<title id="s3">You ask, the model plans in text, the gate checks, you approve if needed, the tool runs, the audit log records</title>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="10" y="40" width="100" height="50" rx="8"/><rect x="135" y="40" width="110" height="50" rx="8"/><rect x="270" y="40" width="100" height="50" rx="8"/><rect x="395" y="40" width="100" height="50" rx="8"/><rect x="520" y="40" width="100" height="50" rx="8"/><rect x="645" y="40" width="85" height="50" rx="8"/>
<path d="M110 65H133"/><path d="M245 65H268"/><path d="M370 65H393"/><path d="M495 65H518"/><path d="M620 65H643"/>
<path d="M320 90V125H190V92" stroke-dasharray="5 4"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="60" y="68">You ask</text><text x="190" y="62">Model</text><text x="190" y="78" font-size="12">text only</text>
<text x="320" y="62">Gate</text><text x="320" y="78" font-size="12">risk check</text><text x="445" y="62">You approve</text><text x="445" y="78" font-size="12">if risky</text>
<text x="570" y="62">Tool runs</text><text x="570" y="78" font-size="12">sandbox</text><text x="688" y="68">Audit</text>
<text x="255" y="141" font-size="12">refused: the model is told why</text>
</g>
</svg>

The model never touches your machine. It only suggests text. The gate decides, and every outcome is written to the audit log. See [One task](/architecture/one-task/) and [Permission gate](/architecture/permission-gate/).

## 4. How an approval travels

<svg viewBox="0 0 740 130" role="img" aria-labelledby="s4" xmlns="http://www.w3.org/2000/svg">
<title id="s4">A risky call waits on the server's pending list until a paired device answers</title>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="10" y="40" width="120" height="50" rx="8"/><rect x="180" y="40" width="140" height="50" rx="8"/><rect x="370" y="40" width="140" height="50" rx="8"/><rect x="560" y="15" width="170" height="40" rx="8"/><rect x="560" y="75" width="170" height="40" rx="8" stroke-dasharray="5 4"/>
<path d="M130 65H178"/><path d="M320 65H368"/><path d="M510 55L558 38"/><path d="M510 75L558 95"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="70" y="62">Agent loop</text><text x="70" y="78" font-size="12">risky call</text><text x="250" y="62">Gate</text><text x="250" y="78" font-size="12">needs approval</text>
<text x="440" y="62">Pending list</text><text x="440" y="78" font-size="12">first answer wins</text>
<text x="645" y="40">Terminal or browser</text><text x="645" y="100" font-size="12">Phone (planned)</text>
</g>
</svg>

A program connected as a `client` has no route to this list. Only your paired devices answer. See [Sessions and approvals](/networking/sessions-and-approvals/).

## 5. Where things live

<svg viewBox="0 0 700 160" role="img" aria-labelledby="s5" xmlns="http://www.w3.org/2000/svg">
<title id="s5">The server keeps its data in SQLite databases and a config file in one data folder</title>
<g fill="none" stroke="currentColor" stroke-width="1.5">
<rect x="10" y="30" width="180" height="90" rx="10"/><rect x="260" y="30" width="430" height="90" rx="10"/>
<path d="M190 75H258"/><path d="M252 70l6 5-6 5"/>
</g>
<g fill="currentColor" font-family="sans-serif" font-size="13" text-anchor="middle">
<text x="100" y="70">Server process</text><text x="100" y="90" font-size="12">no secrets in logs</text>
<text x="475" y="62" font-weight="bold">Data folder</text><text x="475" y="82">audit log, tasks, devices, logs (SQLite)</text><text x="475" y="102">config file</text>
</g>
</svg>

Secrets never appear in logs, docs or prompts sent to a model. See [Data and storage](/architecture/data-and-storage/).

## Next

Continue with [What listens where](/networking/what-listens-where/).

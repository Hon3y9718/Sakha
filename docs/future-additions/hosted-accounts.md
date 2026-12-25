# Hosted AgentOS with accounts

**Status:** idea, not approved, not in the build order. Written 2026-12-25 from a conversation with
the owner. Nothing here is built. v1 stays single-user (`CLAUDE.md`: "Single-user in v1"; "v2: ...
multi-user"). This document is the plan to keep for when the hosted version is started.

## 1. What it is, in plain words

A version of AgentOS that the owner runs on their own servers, for other people:

1. A person signs up (with Google, or with email) and gets an **account**.
2. The account owns its **devices** (browser, phone app, terminals), its **connectors** (Gmail,
   Drive, Calendar and more), its **standing orders**, its **settings** and its **audit log**.
3. The agent runs on **our server**, so connectors and scheduled tasks keep working when the
   person's own computer is off.
4. A person can also run `agentos` in their **own terminal** while the server is ours. That
   terminal links to their account and can offer that machine's own files, shell and (on a Mac)
   OS control to the account's agent. Every risky action is still approved by the person on one of
   their own devices.

The open-source AgentOS stays complete and free to self-host. The hosted service is a separate
layer around it.

## 2. Goals and non-goals

Goals
- People can sign up, sign in, sign out and link or unlink devices without our help.
- One account, many devices, one shared view of tasks, approvals and settings.
- A person's data and secrets are separated from everyone else's, strongly enough that a bug in
  one account's agent cannot read another's.
- The hard invariants in `CLAUDE.md` hold exactly as they do today.
- The open-source core is not weakened or made dependent on the hosted layer.

Non-goals (for the first hosted version)
- Teams, shared workspaces, roles and permissions between people (v2 multi-user).
- Selling model usage at scale, invoices and tax (later phase).
- Windows and Linux desktop control (v2, as in `CLAUDE.md`).
- Letting the public connect Gmail or Drive on day one (see section 9, Google review).

## 3. How it fits the hard invariants

| # | Invariant | What it means for the hosted version |
|---|---|---|
| 1 | Agents act only on a user command or standing order | Accounts do not change this. Standing orders belong to one account and run only for it. |
| 2 | Risky actions always need approval | Unchanged. The hosted layer cannot turn approvals off, for anyone, including us. |
| 3 | Every action is audited | One audit log per account, readable by that account, never mixed. Our staff access is itself audited. |
| 4 | Secrets never in code, logs, docs or prompts | Model keys, Google tokens and passwords-if-any are stored encrypted per account and never sent to a model. |
| 5 | OS control only through the hands contract | A linked local terminal offers its tools through the hands contract. The server never reaches into a machine on its own. |
| 6 | The brain only receives text | Speech-to-text stays on the user's device. |
| 7 | Wake word on device | Unchanged. |
| 8 | Approvals come only from the user | Approvals come only from the account owner's own signed-in devices. Not from an API or MCP client, a sub-agent, our gateway or our staff. |

Rule to keep: **the hosted layer may identify a person, but it may never approve for them.**

## 4. The pieces

```
  browser / phone / terminal  ──(sign in, device link)──►  GATEWAY (private)
                                                              │ accounts, billing, routing
                                                              ▼
                                                     AgentOS instance for the account
                                                     (open source core, one per account at first)
                                                              │
                                  model providers, connectors (Gmail, Drive, Calendar, MCP servers)

  local terminal "agentos" ──(linked device)──► the same instance, offers local tools
                                               (files, sandboxed shell, hands) when the user approves
```

- **Gateway (private repo):** sign-up and sign-in, sessions, billing, instance start/stop/routing,
  admin tools, abuse limits.
- **AgentOS instance (open core):** exactly what runs today, plus the small hooks in section 7.
- **Linked local terminal:** the existing `agentos` CLI, connected to the account's instance.

## 5. Accounts and sign-in

First hosted version:
- **Sign in with Google** (OpenID Connect). No password is stored by us.
- **Email sign-in link** (passwordless). No password is stored by us.
- Both give the same account if the email is the same and verified.

Later, only if wanted:
- Passwords. Do not write our own password system. Use a ready identity service or a self-hosted
  one (candidates to evaluate: Keycloak, Authentik, Zitadel, or a hosted service such as Auth0,
  Clerk, Cognito or WorkOS). A new package or host needs the owner's approval (`CLAUDE.md` rule 8
  and 10).
- If passwords are ever added: slow hashing (argon2id), breach-list check, rate limits, email
  verification, reset by emailed link, optional second factor.

Sessions:
- Cookie session for browsers with the same protections as `docs/design/web.md` (strict cookie,
  same-origin and form-token checks, CSP). Idle timeout and absolute lifetime.
- **Sign out**, **sign out everywhere**, and a device list with last-seen time and "remove".
- Optional second factor (authenticator app or passkey) for accounts that want it. Passkeys are the
  preferred direction.

## 6. Devices linked to an account

Today a device pairs with a one-time code printed on the server's console (`agentos devices add`).
In the hosted version the same idea becomes a **device login flow**, like the one used by common
command-line tools:

1. In a terminal: `agentos login`. It prints a short code and a web address.
2. The person opens the address in a browser where they are already signed in, checks that the code
   matches and the device name, and approves.
3. The terminal receives a device credential. It is stored in the machine's keychain (macOS) or a
   `0600` file, never printed, never sent to a model.
4. `agentos logout` removes it locally and tells the server to revoke it.
5. The account page lists every device and can revoke any of them.

Phones and browsers link the same way (scan or type a code from an already-linked device, or sign
in directly in the browser). Kinds stay as today: `device` (a person's own device, may approve) and
`client` (a program such as an MCP or API client, never approves).

## 7. What changes in the open-source core

Kept minimal, all off by default, so self-hosters see no difference.

1. **Identity is not hard-coded.** `CLAUDE.md` already says not to hard-code the user. Every record
   (tasks, audit, devices, connectors, orders, settings) is keyed by an account id. Today that id is
   `UserId.local()`.
2. **Pluggable sign-in.** A small interface the server calls to turn a request into an account id
   and a device kind. The built-in provider is today's pairing. A hosted provider is supplied by the
   private layer.
3. **Trusted proxy mode (optional, off by default).** If the gateway sits in front, AgentOS may
   accept an identity from it. This must be strict or it becomes a hole:
   - only from a configured local socket or one configured address;
   - the identity is signed, short-lived and bound to the request, never a bare header;
   - it can say who the caller is, never that an approval was granted;
   - approvals still need the device's own second step.
4. **Per-account storage.** One database per account at first (simplest isolation). A shared
   database with account-scoped rows is a later decision.
5. **Device credentials for terminals** (section 6), with revoke.
6. **Limits per account:** a token budget, task concurrency and storage cap. These already exist as
   settings; the hosted layer sets them per account.

## 8. Isolation: many strangers on one machine

This is the largest risk. Agents run shell commands and talk to outside tool servers, for people
we do not know.

Phase 1 (first hosted version): **one isolated instance per account.**
- Each account runs in its own container (or microVM) with its own unix user, its own data
  folder, CPU, memory, disk and process limits, and no route to other accounts' instances.
- Nothing is shared except the read-only AgentOS program. The sandbox for shell commands stays as
  designed (`docs/design/shell.md`), running inside the account's container.
- Outbound network is limited to an allowlist per account (model providers, connectors, approved
  hosts), as AgentOS already treats new hosts as approvals.
- Idle instances stop and start on the next request, to keep cost down.

Phase 2: shared multi-tenant core (rows scoped by account) if the cost of one instance per
account is too high. Only after Phase 1 shows real usage.

Always:
- No account can see another's process list, files, logs or network.
- Our own staff access is break-glass only, logged, and visible to the account owner.
- Abuse controls: rate limits, a token budget, a cap on concurrent tasks, detection of mining and
  scanning, and the ability to suspend an account fast.

## 9. Keys, tokens and data we would hold

Holding other people's secrets is a duty, not a feature. Decide this early.

Model keys:
- **Option A, bring your own key.** The person pastes a provider key. It is stored encrypted at rest
  with a per-account key, write-only (never shown back, never logged, never in a prompt). Fits the
  project's "BYO keys" rule. We carry the custody risk.
- **Option B, we pay and bill.** We hold one set of provider keys and meter each account's tokens.
  Needs billing, limits, and fraud control. Costs us money up front.
- Possible mix: A for power users, B as the easy default later.

Google tokens (Gmail, Drive, Calendar):
- Stored encrypted per account, scoped to the least access that works.
- **Google review:** Gmail and Drive scopes are "restricted". For a public app Google requires an
  app verification and, for restricted scopes, an independent security assessment, which takes
  weeks and costs money. Until it is done the app stays in "testing" mode with a small list of named
  test users. Plan the start date around this, or launch hosted without Gmail and Drive first
  (Calendar scopes are lighter). Re-check Google's current rules before committing a date.

Data we hold: task history, audit log, chat history, connector tokens, settings. Needs: encryption
at rest and in transit, per-account keys, backups with the same protection, deletion on request
(account delete removes everything, including backups on a schedule), export on request, a breach
response plan, and a privacy policy and terms before any public sign-up. Check the privacy rules
that apply to the people we serve (for example India's DPDP Act and the EU GDPR) with a
professional before launch.

## 10. The linked local terminal

A person runs `agentos` on their own machine, logged in to their account.
- The conversation and the brain are on our server. The terminal is a client.
- The terminal can offer **local tools** to the account's agent: read and write files in folders the
  person allowed, run commands in the local sandbox, and on macOS use the hands layer. Each risky
  call is shown to the person and approved on one of their own devices. The server cannot call a
  local tool the person has not offered, and cannot widen the allowed folders itself (a widening is a
  request the person approves, as in `docs/design/os-control.md`).
- Local results come back as text. The brain only receives text (invariant 6).
- If the terminal goes offline, the server-side work (connectors, orders) continues; tasks that need
  the local tool wait or fail clearly.

## 11. Billing and plans (later phase)

Out of the first version. Decide later: free tier with a small token budget, paid tiers by usage and
instance size, who pays for model usage (section 9). Needs a payment provider (a new host and
package, owner approval), invoices, tax handling and a refund policy. Never store card numbers
ourselves.

## 12. Open source and closed layer

Stays open (Apache-2.0): the agent loop, permission gate, audit log, tools, connectors, the
hands contract, the device protocol, the pluggable sign-in interface and the trusted-proxy mode.

Private: the gateway, accounts and billing, tenant provisioning, admin tools, abuse systems and
hosting configuration.

Why this works: the licence allows a closed service built around an open core. Self-hosters get the
full agent. The hosted service sells convenience, operations and support.

To decide before launch: the product name and trademark (the open code's licence does not grant the
name), what contributors are told about the private layer, and a clear statement in the README of
what is open and what is hosted.

## 13. Phases

Phase 0, now: finish the single-user product. No hosted work.

Phase 1, first hosted version (small, invite-only, 10 to 50 people):
- Sign in with Google and email link.
- `agentos login` and `agentos logout`, device list and revoke.
- One isolated instance per account, BYO model keys, a token budget per account.
- No Gmail or Drive until the Google review is done; Calendar and generic MCP connectors allowed.
- Audit log per account. Account delete and data export.
- Exit when: 20 or more real users for a month, no cross-account incident, costs per account known.

Phase 2, open sign-up:
- Google review done, Gmail and Drive on.
- Billing, plans, usage dashboards, abuse tooling.
- Evaluate shared multi-tenant to lower cost per account.

Phase 3: teams and shared workspaces (the v2 multi-user work in `CLAUDE.md`).

## 14. Acceptance criteria sketches (to be turned into PLAN criteria later)

- A new person can sign up with Google, link a terminal with `agentos login`, run a task, and sign
  out, with no help from us.
- Revoking a device stops its next request, even mid-session.
- Account A can never read, list or cause effects in account B's data, instances or logs (tested
  with two accounts and hostile input).
- No API or MCP client, no sub-agent and no gateway code can approve a risky action (property test
  over every approval path).
- A secret (model key, Google token, device credential) never appears in a response, log, audit
  entry or model prompt (property test, as in the config plan).
- Account delete removes all of its data; export returns it.
- With the pluggable sign-in unset, the open-source server behaves exactly as today.
- An isolated instance cannot read the host, other instances, or reach an unlisted host.

## 15. Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| Cross-account leak | Worst possible failure for a hosted agent | Instance per account, tests with two accounts, external review before open sign-up |
| Holding keys and tokens | A breach harms many people | Encryption, least scope, short retention, breach plan |
| Abuse (mining, scanning, spam) | Cost and reputation | Quotas, egress allowlist, fast suspend |
| Google review delay | Blocks Gmail and Drive for the public | Start without them, apply early |
| Cost per account | Idle instances cost money | Stop idle instances, small defaults, per-account budget |
| Prompt injection through a connector | A web page or email could try to steer the agent | Existing gate, approvals and "text is data" rules; unchanged and tested |
| Trusted proxy mistake | Could let a caller impersonate a user | Strict signed identity, off by default, tests |
| Scope creep into teams | Delays everything | Keep teams in Phase 3 |

## 16. Open decisions for the owner

1. Model keys: bring your own, or we pay and bill (section 9).
2. First audience: invite-only group, or open sign-up (section 13).
3. Gmail and Drive in the first hosted version, given the Google review.
4. Passwords at all, or only Google plus emailed link (section 5).
5. Where it is hosted, and the monthly budget for instances.
6. Name, trademark and what is stated as open versus hosted (section 12).
7. Who is on call for incidents, and the privacy policy and terms owner.

## 17. Suggested first steps when approved

1. Owner answers section 16.
2. A PM writes the criteria into `docs/PLAN.md` and a design page under `docs/design/` (`hosted.md`).
3. Spike (no real users): two accounts on one machine, instance per account in containers, the
   `agentos login` device flow, and the cross-account tests in section 14.
4. Decide the identity service and the host list (owner approval for each new host and package).
5. Build Phase 1.

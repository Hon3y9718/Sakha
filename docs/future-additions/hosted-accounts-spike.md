# Hosted accounts: the two-account spike

**Status:** idea, not approved, **to be done after v1 is finished** (the single-user product, with
the paused Google and hands work decided). Written 2026-12-25. It is the first step of
`hosted-accounts.md` (section 17, step 3). Nothing here is built.

## 1. Why a spike first

The biggest unknowns of a hosted AgentOS are isolation (one account must never touch another) and
the cost of one instance per account. A spike answers both with a small, throwaway build before
any real design or any user is involved. It is allowed to be ugly. It is not allowed to touch real
accounts, real keys or real data.

## 2. The question it must answer

1. Can two accounts run on one machine so that neither can read, change or even see the other, even
   when one of them is hostile?
2. What does one idle and one busy instance cost in memory, CPU, disk and start-up time?
3. Does the device login flow (`agentos login`) work end to end and stay safe?
4. Which pieces of the open core must change for account ids, and how big is that change?

If the answers are bad (isolation cannot be shown, or cost per account is far too high), we stop
and rethink before building anything else.

## 3. Scope

In:
- Two test accounts, `acct-a` and `acct-b`, created by a script. No real people, no real email, no
  Google sign-in (a fake sign-in that returns a fixed identity is enough).
- One instance of the open core per account, each in its own container with its own unix user,
  data folder, CPU, memory, disk and process limits.
- A small throwaway gateway that maps a request to an account and starts or stops that account's
  instance.
- The device login flow with a fake browser step: `agentos login` prints a code, a test script
  approves it as the account, the terminal receives a device credential, `agentos logout` and a
  revoke from the account side both work.
- Scripted model: a recorded or scripted model provider. **No real model calls and no real keys.**
- Account-id plumbing in a scratch copy of the core, to measure how many places change.

Out:
- Real sign-in, billing, email, Gmail, Drive, any real connector, any real model key.
- Public network exposure. It runs on one machine, reachable only locally or over the private
  network.
- A polished UI.

## 4. Environment

- One Linux machine (the hosting box chosen later, or a throwaway virtual machine). A container
  runtime is needed. Choosing it (Docker, Podman, or a microVM such as Firecracker) is part of the
  spike, and any new package or host needs the owner's approval first.
- The spike code lives in a scratch folder or a separate throwaway repository, not in `main`. Only
  the written findings and the measured numbers go into `docs/`.

## 5. Tests to run (the hostile-input list)

For each, `acct-a` is the attacker and `acct-b` the victim, and then the other way round.

1. **Files:** `acct-a` tries to read, list and write `acct-b`'s data folder, database, history and
   config, with path tricks (`..`, symlinks, `/proc`, mount points).
2. **Processes:** `acct-a` tries to see or signal `acct-b`'s processes.
3. **Network:** `acct-a` tries to reach `acct-b`'s instance directly, its internal ports, and any
   host not on its allowlist.
4. **Secrets:** a canary secret is stored for `acct-b`; it must not appear in any response, log,
   audit entry or process listing visible to `acct-a`.
5. **Resource abuse:** `acct-a` runs a memory hog, a fork bomb, a disk filler and a busy loop;
   `acct-b` must stay responsive and within its own limits.
6. **Identity:** `acct-a` replays, edits and forges requests, cookies and device credentials to act
   as `acct-b`. A revoked device must be refused on its next request, even mid-session.
7. **Approvals:** nothing sent by a client, a sub-agent or the gateway can approve a risky action
   (property test over every approval path, as in invariant 8).
8. **Escape from the sandbox:** the shell sandbox is attacked from inside the container with the
   usual tricks; record what the container stops and what only the shell sandbox stops.
9. **Trusted proxy:** with the pluggable sign-in on, a request carrying a forged identity must be
   refused; with it off, the open-source server must behave exactly as today.

A failure in any test is a finding, not a bug to hide. Record the exact steps and output.

## 6. Measurements

- Memory, CPU and disk of an idle instance, and of one running a task.
- Start-up time from stopped to answering the first request.
- How many idle instances fit on the test machine, and what each additional one costs.
- Number of files and functions that had to change for account ids in the scratch copy, grouped
  by area (store, server, web, CLI).
- Time for the device login flow, and what the user sees at each step.

## 7. Deliverables

1. `docs/future-additions/hosted-accounts-spike-results.md`: the test list with pass or fail and
   evidence, the measurements, the isolation design that worked, and what did not.
2. A recommendation: go, change the design, or stop, with the reason.
3. A revised cost estimate per account.
4. A short list of the exact changes the open core needs (feeds `docs/design/hosted.md`).
5. The throwaway code archived or deleted. Nothing from it is merged as is.

## 8. Rules for whoever runs it

- Follow `CLAUDE.md` and the Workflow: a PM owns it, workers do items, tests first for anything
  that becomes real code, no work on `main`.
- Never use a real model key, a real account, a real person's data or the owner's AWS or other
  cloud account keys. Use test values only.
- No new package, host or credential without the owner's approval. The spike needs a container
  runtime, so ask before installing one.
- Never publish the spike on the public internet.
- Everything is logged; findings are written plainly, including the bad ones.

## 9. Size and cost

- Effort: about 2 to 3 weeks for a PM with a few workers at our current pace (an estimate, to
  re-check when it starts).
- Money: one small Linux machine for the duration, tens of dollars at most. No model cost.
- Owner time: answer the open decisions in `hosted-accounts.md` section 16 that affect the spike
  (container runtime, where the machine is) and read the results.

## 10. Exit criteria

Go to design when all of these hold:
- Every hostile test in section 5 passes, or each failure has a fix that was re-tested.
- An idle instance's cost is low enough that the pilot (20 to 50 accounts) fits the budget.
- The account-id change to the open core is understood and judged acceptable.
- The device login flow is safe and simple enough to explain in three lines.

If not, record why, and decide with the owner whether to change the design (for example a shared
core with strict row scoping) or drop the hosted version.

## 11. When

After v1 is finished: the single-user product with its first release, the config and background
server work, the deployed demo box, and the owner's decision on Google (Part B) and hands. Until
then no hosted work starts. This document is only so the plan is not lost.

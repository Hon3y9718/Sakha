# Mobile app

Part of the AgentOS design. CLAUDE.md invariants and rules take precedence.

**Status: proposal, 2026-12-23. Nothing here is built or approved.** The criteria are MOB 1-16 in
docs/PLAN.md; the open decisions D1-D7 are listed there.

## What it is
A Flutter app (iOS and Android, one Dart code base, CLAUDE.md rule 9) in `mobile/`. It is a thin
client of the user's own AgentOS server (headless mode, step 4): it starts tasks, follows them,
cancels them and answers approvals. All intelligence, tools, keys and the audit log stay on the
server. The phone is one more user channel next to the terminal.

## Invariants as they apply here
- **1:** the app starts a task only when the user sends one. Nothing on the phone schedules work.
- **2, 8:** approvals reach the phone as requests; only the user's deliberate answer on a paired
  phone (or the terminal) counts. API and MCP clients and sub-agents have no route to the answer
  endpoint. The first answer from any channel wins; later ones are refused and say why.
- **3:** the server audits pairing, revoking, every task started, cancelled or answered from the
  phone, with the device named. The phone keeps no audit log of its own.
- **4:** the phone never holds a provider key or any server secret except its own device token,
  kept in the Keychain or Keystore and stored on the server only as a hash.
- **6:** push-to-talk uses the phone's on-device recognizer only. Only text leaves the phone. No
  cloud fallback.
- **7:** there is no wake word on the phone in this step. The microphone is on only while the
  talk button is held.

## Shape of the app
```
mobile/
  pubspec.yaml          license: Apache-2.0; packages per decision D6
  .fvmrc                pinned Flutter version
  analysis_options.yaml strict casts, inference, raw types
  lib/
    main.dart
    connection/         pairing, token store, API client, message types, escape
    tasks/              send, list, follow, cancel
    approvals/          pending list, detail, answer, unlock
    talk/               push-to-talk
    platform/           small interfaces over secure storage, speech, unlock, notifications, clock
  test/                 mirrors lib/, fixtures/ holds recorded server messages
```
Each wave-3 item owns one folder under `lib/` and its mirror under `test/`.

## What the app needs from the server API (for step 4 to adopt)
All requests carry the device token; all text fields are UTF-8 and may contain anything, so the
app escapes them before display (MOB 13).
- Pair: exchange a one-time code for a device token and the server's identity (D1).
- Start a task from text; list tasks with state; follow one task's events live (WebSocket or
  server-sent events); cancel a task.
- List pending approvals; fetch one (agent, tool, summary, reason, created, expires); answer one
  (approve, or deny with an optional comment). The answer reply says accepted, already answered
  (with the channel) or expired.
- Pending approvals live on the server with a timeout and can be answered from more than one
  channel. Step 1 left this out (PLAN section 11), so step 4 or item 45 adds it.
- Register a push handle for the device (only if D2 says yes).
- Errors are short codes, never server-side text that might carry a path or a key.

## Testing
- `flutter test`; a fake server inside the test process (`dart:io` `HttpServer`) replays recorded
  messages from `mobile/test/fixtures/`. Written from the list above first, re-recorded from the
  real server after step 4, and a Python test checks the same files against the real API.
- Platform pieces are faked behind the interfaces in `lib/platform/`; nothing else is mocked.
- No mutation tool for Dart yet; the blind test review covers the app.
- Done means `flutter test`, `flutter analyze`, `dart format --set-exit-if-changed`, the Python
  checks and the license check all pass.

## Licenses
Dart packages, including transitive ones, follow the same allowlist (CLAUDE.md rule 13). The
license check reads `mobile/pubspec.lock` and the license files in the local package cache, with
no network call. `pubspec.yaml` carries `license: Apache-2.0` (rule 12).

## Tooling
Flutter 3.47.9 and Dart 3.13.7 are installed through fvm. A phone build also needs the Android
SDK with `adb` and JDK 17, or the full Xcode app and an Apple ID.

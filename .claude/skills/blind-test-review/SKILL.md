---
name: blind-test-review
description: Use after a feature's tests pass in Sakha. An independent blind-tester subagent writes adversarial tests from the spec without seeing the implementation, then mutation testing checks the suite catches bugs.
---

# Blind test review

Goal: code is never graded only by tests written by whoever wrote the code.

## Step 1: Prepare the brief

Write `target/blind/<feature>.md` containing ONLY:
- the acceptance criteria from `docs/PLAN.md`
- the public API: typed signatures and docstrings, no function bodies
- the hard invariants from `CLAUDE.md`

Don't include implementation details, existing tests, or your own reasoning.

## Step 2: Blind adversarial tests

Run the `blind-tester` subagent with the brief path and the module name. It writes
`tests/blind/test_<feature>.py`.

## Step 3: Run them

- If a blind test fails, do NOT change the test or the brief. Report to the user: the
  test, the criterion it relies on, and whether you think the code or the spec is wrong.
  Wait for their decision.
- If the spec was ambiguous, the user updates `docs/PLAN.md` first.

## Step 4: Review existing tests

Run `blind-tester` again in review mode on the existing test files. It flags tests that:
- assert a value not derivable from the spec
- mock the unit under test
- have no failure-case assertion
- would pass if the function returned a default value

## Step 5: Mutation testing

Run mutation on GitHub, never on this Mac: push the branch, then `gh workflow run mutation.yml -f ref=<branch> -f targets='["sakha.x.x__name*"]'` for the changed functions (see `docs/design/ci.md`), and read the survivors from `gh run view <id>`. For each surviving mutant:
- explain which behavior is untested
- propose a new test tied to an acceptance criterion
- add it only after the user approves

Target: no surviving mutants in the permission gate, audit log, scheduler, or connector
auth code.

## Report

A short table: blind tests added, blind tests failing, weak tests flagged, mutants caught
vs survived.

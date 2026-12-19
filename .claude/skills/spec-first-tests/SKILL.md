---
name: spec-first-tests
description: Use before implementing any AgentOS feature or bug fix. Write tests from the spec's acceptance criteria first, confirm they fail, then implement without touching them.
---

# Spec-first tests

Goal: tests describe what the user needs, not what the code happens to do.

## Steps

1. **Write acceptance criteria.** In `docs/PLAN.md`, list 3 to 10 numbered criteria for
   the feature as observable behavior ("Given X, when Y, then Z"). Include at least one
   failure case and one edge case. Get the user's approval before writing tests.
2. **Write the public API stub only.** Classes and typed signatures, bodies `raise NotImplementedError`.
3. **Write tests from the criteria.** One or more tests per criterion, named after it
   (`test_gate_3_assess_error_needs_approval`). Don't plan the implementation while doing this.
   - Tests go in `tests/`, mirroring `src/agentos/` (`tests/core/test_gate.py`).
   - Test behavior, not constants or wiring: a test must exercise the code path the
     criterion describes.
4. **Run them and confirm they fail** for the right reason (`NotImplementedError` or a
   wrong value, not an import or syntax error). Paste the failing summary in chat.
   Any test that passes against the stub is not a valid test: fix it before going on.
5. **Tests are now fixed.** The guard hook makes the user approve any change to an
   existing test file. Don't try to work around it (no renaming, no moving assertions
   into src, no new test file that replaces an old one).
6. **Implement** until the tests pass.
7. **If a test seems wrong**, stop. Explain in chat which criterion it checks and why the
   test, not the code, is wrong. Only then make the edit, and the user approves or
   rejects it. Never loosen an assertion, widen a tolerance, or special-case the code to
   satisfy a test.

## Bug fixes

1. Write a new test that reproduces the bug and fails.
2. Show the failure.
3. Fix the code. The test stays as written.

## Good assertions

- Assert exact expected values from the spec, not values copied from a run of the code.
- Snapshot tests only for large structured output; the user reviews new snapshots.
- Mock only external boundaries: HTTP, model providers, the driver, the clock. Use recorded fixtures.
- Never mock the unit under test or the permission gate.
- Add `hypothesis` property tests for parsers, the permission gate and the scheduler.

## Done means

- Every criterion has a test, all tests pass.
- `uv run ruff check`, `uv run ruff format --check` and `uv run pyright` (strict) pass.
- Report which test covers which criterion.

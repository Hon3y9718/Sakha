---
title: "Testing"
description: "The testing rules in plain words: tests come from the plan, never bend to fit the code, and must be able to fail."
---

Sakha acts for you, so its safety rules have to hold every time. The testing rules exist to make sure the tests prove that, instead of proving whatever the code happens to do. The rules are in CLAUDE.md; this page explains them and the reasons. The short version: write down what the user needs, write tests from that, see them fail, then write the code.

## The rules, in plain words

1. **Spec first.** Write acceptance criteria in `docs/PLAN.md` before any code. Write tests from the criteria and confirm they fail. A test that passes before the feature exists proves nothing, so it is not valid.
2. **Never bend a test to make code pass.** You may not change, delete, skip, mark as expected-to-fail or loosen an existing test. If a test looks wrong, stop and say which criterion it checks and why the test, not the code, is wrong. Only the owner (or the PM for an exact-list update a criterion requires) can approve the change. This is the most important rule: a test is a promise, and editing it when it is inconvenient breaks the promise.
3. **Test what a user cares about.** Not constants, not wiring, not whatever the code returns now.
4. **Mock only the outside.** HTTP, model providers, the OS driver, the sandbox runner and the clock may be faked, using recorded data. Never fake the thing you are testing.
5. **Every bug fix starts with a failing test** that reproduces the bug.
6. **Property tests** (with `hypothesis`) for parsers, the permission gate and the scheduler: they try thousands of inputs you would not think of.
7. **Mutation testing** on security-critical code. See [Mutation testing](/maintainers/mutation-testing/).
8. **Tests mirror the source.** `src/agentos/core/gate.py` is tested in `tests/core/test_gate.py`. Fixtures go in `tests/fixtures/`.
9. **Test Sakha, not Python.** Do not test the standard library, private names, or things pyright and ruff already check. Do not monkeypatch the module under test.
10. **One test per behaviour.** Prefer one property test over a long list of examples. Keep an example only if it covers a distinct boundary.
11. **Criteria name only what matters to a user or an invariant.** No criteria that force tests of language behaviour or speculative features.
12. **Mutation survivors** get a test in the existing test file, never a file called `*_more.py`. Skip survivors that are equivalent, cosmetic (message wording) or caught by pyright.
13. **Scripts get light tests**: the main path, secret safety, exit codes. `scripts/check_licenses.py` is the exception because it guards the license rule.
14. **Review your own diff** for dead code, duplicated logic and tests that cannot fail, before calling an item done.

## How criteria and test names connect

A criterion has an id, such as `GATE 3`, and a sentence in `docs/PLAN.md`. The test name starts with it, for example `test_acc_12_the_tool_is_always_safe_and_returns_what_the_catalogue_says` in `tests/tools/test_about.py`. That way you can search for a criterion and find its test, and a test whose criterion was removed is easy to spot. Commit messages do not carry these ids; they say in plain English what changed.

## What a good test looks like

Good: "A call outside every allowed folder is refused, and the refusal names the folder." It states a behaviour a user or an invariant needs, and it fails if the behaviour breaks.

Weak: "The function returns `'folder'`." It only repeats the code, and it keeps passing while the behaviour is wrong.

Ask of each test: if I broke the feature, would this fail? If not, delete it or fix it.

## Running tests

| Goal | Command |
|---|---|
| Your item's tests | `uv run pytest tests/core/test_gate.py -q` |
| Lint and format | `uv run ruff check` and `uv run ruff format` |
| Types (strict) | `uv run pyright` |
| Licenses | `uv run python scripts/check_licenses.py` |
| Shell runner | `cd srt-runner && node --test` |

`uv run pytest` runs everything except the live tests, which call real providers or the real sandbox and only run with `-m live` and the owner's yes. A worker runs its own item's tests plus ruff and pyright. The PM runs the whole suite once per step branch, and a final pass runs everything once at the end. A task is not done until tests, ruff, pyright and the license check pass.

## Where things live

- `tests/support/` holds shared fakes: a scripted model, a scripted user, a fake sandbox runner, a fake clock.
- `tests/fixtures/` holds recorded provider replies, sandbox protocol lines, and MCP messages.
- `tests/core/test_architecture.py` enforces that `core` does no input or output.
- `tests/docs_site/` checks this site: links, summaries, and that every command and setting named on a page exists.
- `tests/scripts/test_guard.py` tests the hook that keeps agents off `main`.

## Next

Continue with [Mutation testing](/maintainers/mutation-testing/).

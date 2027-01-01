---
title: "Add a tool"
description: "Step by step: write a built-in tool, judge its risk, register it, list it in the catalogue and test it, using the glob tool as the model."
---

A tool is one thing the agent can ask Sakha to do, such as reading a file or running a command. Every tool goes through the permission gate, so adding one means answering a single question well: how risky is each call? This page walks through adding a built-in tool, using `GlobTool` in `src/agentos/tools/search.py` as the pattern to copy. For tools from outside servers, read [Add a connector](/maintainers/add-a-connector/).

## Before you write code

1. Write the criteria first, in `docs/PLAN.md`, in plain words a user cares about ("a call outside the allowed folders is refused"). The PM approves the plan.
2. Write tests from those criteria and watch them fail. See [Testing](/maintainers/testing/).
3. Decide the risk in words: does it only read inside allowed folders (safe), change something (ask first), or must it never run (refuse)? Anything that sends, deletes, pays, touches credentials or goes public always asks.

## What a tool must have

The shape is the `Tool` protocol in `src/agentos/core/tools.py`. The existing tools are plain classes with these parts:

| Part | What it is |
|---|---|
| `name` | The unique name the model uses. Letters, digits, `_` and `-`, at most 64 characters. |
| `description` | What it does, written for the model. |
| `input_schema` | JSON Schema of the arguments. |
| `source` | `BuiltIn()` for your own tools. |
| `assess(args)` | Returns `Safe()`, `Risky(reason)` or `Refused(reason)` from the actual arguments. |
| `describe(args)` | The exact action in words. This is what the user reads when asked to approve. |
| `run(args)` | Does the work and returns a `ToolOutput`. Raises `ToolError` with a message safe for the model. |

`AboutTool` in `src/agentos/tools/about.py` is the smallest example. `GlobTool` shows a tool that takes a path.

## Steps

1. **Create the class** in the file that fits (`tools/files.py`, `tools/writes.py`, `tools/search.py`) or a new file in `src/agentos/tools/`. Keep the code small and typed; pyright runs in strict mode.
2. **Never turn a path into a file yourself.** Use `AllowedFolders.resolve` from `tools/folders.py`. It refuses `..`, links out of the folder and protected names. `GlobTool.run` does exactly this.
3. **If the tool takes a path, add it to the path table** `_PATH_ARGS` in `tools/folders.py` (tool name, the argument that holds the path, and whether it writes). That is how the gate learns a call is outside every grant and asks to grant it.
4. **Judge the risk in `assess`.** Look at the real arguments, not only the name. If you cannot tell, return `Risky`. A failure to assess means the gate asks (it never means "run").
5. **Cap and escape output.** Tool output reaches the model wrapped as untrusted text; keep it small, and put the full version in `for_audit`.
6. **Register it** in `src/agentos/cli/runtime.py`, in the tuple of file tools (or with `registry.register(...)` for others). Pass it only the folders and limits it needs.
7. **List it in the catalogue**: add the class to `BUILT_IN_TOOLS` in `src/agentos/cli/catalogue.py`. A test checks that list against what the runtime registers, so forgetting this fails the suite. This is also how the agent can explain the tool to the user.
8. **Tell the evals about it** if cases may use it: add its name to `KNOWN_TOOLS` in `src/agentos/evals/cases.py` (built from the tool classes listed there).
9. **Update docs**: the feature page in `docs/features/` and, if the design changed, the right file in `docs/design/`.

## Tests to write

Put them in `tests/tools/`, named for the criterion. Look at `tests/tools/test_search.py` for the style. Cover:

- a normal call returns the right output;
- a path outside the allowed folders, a `..` path and a link out are refused;
- `assess` returns the tier you claimed, for the boundary cases;
- bad arguments raise `ToolError` and never crash;
- the audit text does not hold a secret.

If the tool can change files, run commands or reach the network, it is security-critical, so finish with a mutation run on the functions you wrote. See [Mutation testing](/maintainers/mutation-testing/).

## Traps

- Do not call a driver or the network directly from a tool that is not meant to; hands code goes only through the hands contract.
- Do not add a branch that cannot be reached. The rules forbid dead code.
- A tool never approves anything. Only the user can, from their own device.

## Next

Continue with [Add a connector](/maintainers/add-a-connector/).

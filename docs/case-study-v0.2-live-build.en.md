# Building AI Code Factory with AI Code Factory

This is a real dogfooding report. We used the v0.1 task protocol and Git
worktree workflow to build v0.2 with four Codex CLI workers in parallel.

## Goal

Turn the original Codex Skill prototype into a standalone, observable tool
with:

- an installable `aicf` CLI;
- Codex, Claude Code, and generic runtime adapters;
- local and SSH execution;
- durable process supervision and logs;
- terminal and read-only Web dashboards.

The planning commit was `9d340a7`; all workers started from `3d596db`.

## Parallel task split

| Worker | Code boundary |
|---|---|
| CLI/Core | configuration, doctor, and compatible task commands |
| Runtime | Codex, Claude Code, generic command, local, and SSH adapters |
| Supervisor | concurrency, PID, logs, stop, timeout, and recovery |
| Visibility | terminal watch and read-only Web Dashboard |

Each worker received one absolute `TASK.md` path and wrote only to its own
worktree.

## What dogfooding found

The first real run exposed three v0.1 weaknesses:

1. A relative reference path inside `TASK.md` did not resolve from worker
   worktrees.
2. Worker sandboxes could write code but could not write the shared
   `.git/worktrees/*` metadata, so they could not create candidate commits.
3. The new repository did not declare its pytest development dependency.

We fixed the task template, added a development dependency, and let the master
re-run tests and create commits on the already-isolated worker branches.

## Worker results

| Task | Candidate | Tests |
|---|---|---|
| CLI/Core | `679e9a7` | 11 passed |
| Runtime/Executor | `f3a0ae0` | 12 passed |
| Supervisor | `85e7a1e` | 4 passed |
| Visibility | `3541277` | 7 passed |

The v0.1 `status` and `collect` commands successfully consumed all four
`RESULT.json` files. The master cherry-picked all candidates without a code
conflict.

After connecting the components and adding integration tests:

```text
38 passed
```

## Observable demo

Two fake workers were launched inside one persistent process. The terminal
dashboard showed both processes live:

```text
WORKER       STATUS   TASK  RUNTIME  PID     ELAPSED
employee-01  running  demo  generic  656739  0:00:00
employee-02  running  demo  generic  656740  0:00:00
```

The Web Dashboard and JSON API reported both workers as `running`. Tests also
verified HTML escaping and rejected log paths outside the configured log root.

## Takeaway

v0.1 was already useful for task splitting, isolated parallel work, and compact
result collection. Dogfooding showed exactly what needed automation next.

v0.2 turns those findings into working features: a standalone CLI, runtime
adapters, durable supervision, logs, recovery, terminal visibility, and a Web
Dashboard. Four AI workers produced independent code; one master owned shared
interfaces, testing, and integration.

[Read the Chinese case study](case-study-v0.2-live-build.md).

# AI Code Factory

> Turn one coding plan into parallel AI work — without building an agent platform first.

[中文](README.zh-CN.md) · English

AI Code Factory is a lightweight Codex Skill for coordinating multiple coding agents. It splits an agreed implementation plan into independent code tasks, gives every worker an isolated Git worktree, and collects their commits through a small file-based protocol.

Use Codex CLI, Claude Code, DeepSeek-powered tools, or any future CLI agent. The model is replaceable; the workflow stays the same.

## Why AI Code Factory?

Running five agents in one directory creates conflicts. Assigning four agents to review one developer creates meetings, not throughput.

AI Code Factory takes a more practical approach:

- Split work by code boundary, not by ceremonial roles.
- Give each worker its own branch and Git worktree.
- Send focused instructions through `TASK.md`.
- Receive compact results through `RESULT.json` and Git commits.
- Let one master integrate, run the project, and ship.

No orchestration server or database. Just Python 3, Git, the AI CLIs you
already use, and an optional read-only dashboard.

## Who is it for?

- Developers who want several coding agents working at the same time.
- A Windows/macOS master coordinating an always-on Linux worker over SSH.
- Teams mixing Codex CLI, Claude Code, API-backed agents, or local models.
- Builders who value runnable software and iteration speed over process theater.

## Workflow

```text
Discuss and confirm the plan
            ↓
Split it into independent code tasks
            ↓
Confirm worker count and models
            ↓
Create worktrees + TASK.md files
            ↓
Run CLI agents in parallel
            ↓
Collect RESULT.json + Git commits
            ↓
Cherry-pick and resolve integration issues
            ↓
Build / smoke test / commit / ship
```

## Install

```bash
git clone https://github.com/yelinwang668-debug/ai-code-factory.git
cd ai-code-factory
python3 -m pip install .
mkdir -p ~/.codex/skills
ln -s "$(pwd)/skill/ai-code-factory" \
  ~/.codex/skills/ai-code-factory
```

Restart Codex, then try:

```text
Use $ai-code-factory to read this implementation plan, propose a parallel
task split, wait for my worker-count confirmation, and then start coding.
```

## What it includes

- A Codex Skill defining the master/worker workflow.
- Automatic Git worktree and branch preparation.
- Stable `TASK.md` and `RESULT.json` contracts.
- Runtime guidance for Codex CLI, Claude Code, API models, and SSH workers.
- A standard-library-only `aicf` CLI with task preparation, process
  supervision, logs, recovery, integration, and verification.
- A terminal `watch` view, native desktop monitor, and read-only Web Dashboard.

## v0.4.1 quick start

```bash
# Small task: create a one-worker plan
aicf plan --fast --request "Fix the login button color"

# Parallel work: validate Task v2, save the plan, and start workers
aicf plan --parallel --request "Implement user login" \
  --tasks tasks.json --output user-login.plan.json
aicf run user-login.plan.json --config factory.yaml

# Advance dependencies, apply bounded retries, and wait for completion
aicf wait --run-dir .ai-code-factory/runs/user-login \
  --config factory.yaml

# Integrate and run project.verify in an isolated delivery worktree
aicf deliver --run-dir .ai-code-factory/runs/user-login \
  --config factory.yaml

# After confirmation, fast-forward the clean project from the verified delivery
aicf deliver --run-dir .ai-code-factory/runs/user-login \
  --config factory.yaml --apply

# Open a visible terminal progress window (no browser)
aicf monitor --run-dir .ai-code-factory/runs/user-login --terminal
# Optional native Tk window
aicf monitor --run-dir .ai-code-factory/runs/user-login
aicf monitor --run-dir .ai-code-factory/runs/user-login --detach
```

## Windows master → Linux factory

Keep the repository, plan, `factory.yaml`, agent logins, and environment
variables on the always-on Linux worker. Configure a normal OpenSSH host alias
on Windows, then run the complete doctor → run → wait → deliver loop:

```powershell
aicf remote ubuntu-worker --repo /srv/projects/my-app flow `
  --plan plans/release.plan.json
```

The plan path already exists on Linux. Use `--aicf
/absolute/path/to/aicf` if non-interactive SSH does not inherit the expected
`PATH`. Individual operations are available without handwritten SSH strings:

```powershell
aicf remote ubuntu-worker --repo /srv/projects/my-app doctor
aicf remote ubuntu-worker --repo /srv/projects/my-app status --run-dir /srv/projects/my-app/.ai-code-factory/runs/release
aicf remote ubuntu-worker --repo /srv/projects/my-app logs --run-dir /srv/projects/my-app/.ai-code-factory/runs/release --worker codex-local
aicf remote ubuntu-worker --repo /srv/projects/my-app wait --run-dir /srv/projects/my-app/.ai-code-factory/runs/release
aicf remote ubuntu-worker --repo /srv/projects/my-app deliver --run-dir /srv/projects/my-app/.ai-code-factory/runs/release
```

See [`examples/windows-remote.ps1`](examples/windows-remote.ps1). SSH disconnects
do not stop workers because Linux launches them in user systemd transient
units. After an Ubuntu reboot, reconnect and run `remote resume`, then `wait`
and `deliver`; run state, worktrees, logs, and commits remain on disk. The
workflow uses the configured SSH alias/key and never stores passwords or
private keys.

## v0.2-compatible commands

Create `tasks.json`:

```json
[
  {
    "id": "backend",
    "title": "Implement the backend API",
    "instructions": "Implement the confirmed API using the existing service layer.",
    "write_paths": ["src/api/", "tests/api/"],
    "verify": ["pytest -q tests/api"]
  }
]
```

Prepare isolated workers:

```bash
python3 skill/ai-code-factory/scripts/factory.py prepare \
  --repo /path/to/project \
  --tasks /path/to/tasks.json
```

Check and collect results:

```bash
python3 skill/ai-code-factory/scripts/factory.py status --run-dir <run-dir>
python3 skill/ai-code-factory/scripts/factory.py collect --run-dir <run-dir>
```

See [SKILL.md](skill/ai-code-factory/SKILL.md) for the complete workflow.

## Supervise and watch workers

```bash
aicf doctor --config factory.yaml
aicf start --run-dir <run-dir> --task backend \
  --worker codex-local --config factory.yaml
aicf workers --run-dir <run-dir>
aicf watch --run-dir <run-dir>
aicf logs --run-dir <run-dir> --worker codex-local
aicf dashboard --run-dir <run-dir>
```

Prefer the visible terminal monitor on the worker:

```bash
aicf monitor --run-dir <run-dir> --terminal
```

Use the native Tk window when desired:

```bash
aicf monitor --run-dir <run-dir>
aicf monitor --repo /path/to/project
# Read-only by default; opt into worker controls explicitly.
aicf monitor --run-dir <run-dir> --control
```

Local CLI workers use systemd transient units by default, so they survive the
master command. Result v2 is validated strictly by status/collect/integrate,
and runtime state is hidden through the repository-local Git exclude. Install
`python3-tk` if Tkinter is missing on Ubuntu. The browser dashboard
remains available for remote viewing over SSH port forwarding.

The dashboard binds to `127.0.0.1:8787` by default. Use SSH port forwarding
when viewing a remote worker:

```bash
ssh -L 8787:127.0.0.1:8787 ubuntu-worker
```

## Security

AI Code Factory never requires credentials in task files or repositories.
Use existing CLI logins, environment variables, and SSH keys. See
[SECURITY.md](SECURITY.md).

## v0.4 safe delivery loop

- Queue tasks when there are fewer workers than ready tasks.
- Merge completed dependency code before a downstream worker starts.
- Bound interrupted-worker recovery with `execution.max_attempts`.
- Use `aicf wait` to advance the dependency graph to a terminal state.
- Validate candidate ancestry and actual write sets before integration.
- Integrate and verify in an isolated delivery worktree.
- Leave the main project untouched on conflicts or failed verification.
- Persist the final commit and verification evidence in `DELIVERY.json`.

## Scope

Version 0.4.1 adds the short Windows-to-Linux SSH control path while preserving
the practical path from parallel execution to bounded
recovery, dependency-aware scheduling, isolated integration, project
verification, and a durable delivery record. It stays lightweight and does
not include quota scheduling, semantic conflict resolution, or secret
custody.

See the real dogfooding report:
[Building AI Code Factory with AI Code Factory](docs/case-study-v0.2-live-build.en.md).

[Building v0.3 with v0.2](docs/case-study-v0.3-dogfooding.md).

[Hardening v0.3.2 through a real M1–M3 audit](docs/case-study-v0.3.2-audit-hardening.md).

[Windows-to-Linux lessons from three real projects](docs/case-study-v0.4.1-windows-linux-remote.md).

## Contributing

Issues, ideas, runtime adapters, and focused pull requests are welcome. If this
workflow helps you ship faster, consider giving the repository a ⭐ — it helps
more developers find the project.

## License

[Apache License 2.0](LICENSE)

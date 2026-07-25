"""Standalone command-line interface for AI Code Factory."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
import tempfile
import time
from queue import SimpleQueue
from collections import deque
from pathlib import Path

from .config import init_config, load_config
from .contracts import TaskSpec, WorkerSpec
from .coordinator import collect, get_status, prepare, read_manifest
from .doctor import run_doctor
from .integration import integrate, verify
from .runtimes import adapter_for
from .executors import SSHExecutor
from .supervisor import Supervisor
from .ui.terminal import load_worker_records, render_table, watch
from .web.dashboard import serve


def _assignments(values: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for value in values:
        task_id, separator, worker = value.partition("=")
        if not separator or not task_id or not worker:
            raise ValueError(f"invalid assignment (expected task=worker): {value}")
        if task_id in result:
            raise ValueError(f"duplicate assignment for task: {task_id}")
        result[task_id] = worker
    return result


def _git_head(repo: Path) -> str:
    from .coordinator import run_git

    return run_git(repo, "rev-parse", "HEAD")


def _plan_id(request: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", request.lower())
    return "-".join(words[:8]) or "fast-plan"


def _plan(args: argparse.Namespace) -> int:
    from .planning import Plan, read_tasks, save_plan, scaffold_fast_plan, validate_plan

    repo = Path.cwd().resolve()
    base_commit = _git_head(repo)
    if args.tasks is None:
        if args.parallel:
            raise ValueError("--parallel requires --tasks")
        plan = scaffold_fast_plan(args.request, base_commit)
    else:
        tasks = read_tasks(args.tasks)
        mode = "fast" if args.fast else "parallel" if args.parallel else (
            "fast" if len(tasks) == 1 else "parallel"
        )
        plan = Plan(
            plan_id=_plan_id(args.request),
            request=args.request,
            mode=mode,
            base_commit=base_commit,
            tasks=tasks,
            created_at=dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        )
        validate_plan(plan)
    output = Path(args.output or f"{plan.plan_id}.plan.json")
    save_plan(plan, output)
    print(output.resolve())
    return 0


def _init(args: argparse.Namespace) -> int:
    print(init_config(args.config))
    return 0


def _doctor(args: argparse.Namespace) -> int:
    checks, _ = run_doctor(args.config)
    for check in checks:
        print(f"{'OK' if check.ok else 'FAIL'}  {check.name}: {check.message}")
    return 0 if all(check.ok for check in checks) else 1


def _prepare(args: argparse.Namespace) -> int:
    repo, tasks = args.repo, args.tasks
    if not repo or not tasks:
        config = load_config(args.config)
        repo = repo or config.project.repo
        tasks = tasks or "tasks.json"
    run_dir = prepare(repo, tasks, run_id=args.run_id, base=args.base)
    manifest = read_manifest(run_dir)
    print(run_dir)
    for task in manifest["tasks"]:
        print(f"{task['id']}: {task['worktree']} -> {task['task_file']}")
    return 0


def _status(args: argparse.Namespace) -> int:
    rows = get_status(args.run_dir)
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0 if all(row["status"] == "completed" for row in rows) else 1


def _collect(args: argparse.Namespace) -> int:
    print(collect(args.run_dir))
    return 0


def _supervisor(run_dir: str | Path, concurrency: int = 1) -> Supervisor:
    root = Path(run_dir).resolve()
    return Supervisor(
        root,
        max_concurrency=concurrency,
        state_file=root / "workers.json",
        persistent=True,
    )


def _task(run_dir: str | Path, task_id: str) -> TaskSpec:
    manifest = read_manifest(run_dir)
    item = next((value for value in manifest["tasks"] if value["id"] == task_id), None)
    if item is None:
        raise ValueError(f"unknown task: {task_id}")
    return TaskSpec(
        task_id=task_id,
        worktree=Path(item["worktree"]),
        task_file=Path(item["task_file"]),
        result_file=Path(item["result_file"]),
    )


def _launch(
    run_dir: str | Path,
    task_id: str,
    worker: WorkerSpec,
    *,
    concurrency: int,
) -> object:
    task = _task(run_dir, task_id)
    command = adapter_for(worker.runtime).build_command(worker, task)
    if worker.host != "local":
        command = SSHExecutor(worker.host).command(command, cwd=task.worktree)
    executable = WorkerSpec(
        worker.name,
        worker.runtime,
        worker.host,
        worker.model,
        command,
        worker.capabilities,
    )
    return _supervisor(run_dir, concurrency).start(executable, task)


def _ready_tasks(tasks: list[object], completed: set[str]) -> list[object]:
    """Return tasks whose declared dependencies have completed."""
    return [
        task
        for task in tasks
        if set(getattr(task, "depends_on", ())) <= completed
    ]


def _write_runtime_prompt(
    run_dir: str | Path,
    task_id: str,
    canonical_task: object,
    worker: WorkerSpec,
) -> None:
    """Render the canonical task for the selected runtime before launch."""
    from .transformers import transformer_for

    task = _task(run_dir, task_id)
    prompt = transformer_for(worker.runtime).transform(
        canonical_task,
        task.result_file,
    )
    task.task_file.write_text(prompt, encoding="utf-8")


def _prepare_launch_base(
    run_dir: str | Path,
    task_id: str,
    canonical_task: object,
    state: object,
) -> str:
    """Merge completed dependencies and freeze the task-specific delivery base."""
    from .coordinator import run_git, validate_result

    task = _task(run_dir, task_id)
    task_state = getattr(state, "tasks")[task_id]
    if task_state.launch_base:
        return task_state.launch_base
    if run_git(task.worktree, "status", "--porcelain"):
        raise ValueError(f"task {task_id} worktree is dirty before launch")
    manifest = read_manifest(run_dir)
    by_id = {item["id"]: item for item in manifest["tasks"]}
    for dependency in getattr(canonical_task, "depends_on", ()):
        item = by_id[dependency]
        result = validate_result(
            json.loads(Path(item["result_file"]).read_text(encoding="utf-8")),
            dependency,
        )
        if result["status"] != "completed":
            raise ValueError(f"dependency {dependency} is not completed")
        candidate = result["candidate_commit"]
        if (
            subprocess.run(
                ["git", "-C", str(task.worktree), "merge-base", "--is-ancestor", candidate, "HEAD"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            ).returncode
            != 0
        ):
            run_git(task.worktree, "merge", "--no-edit", candidate)
    task_state.launch_base = run_git(task.worktree, "rev-parse", "HEAD")
    return task_state.launch_base


def _start(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    worker = next((item for item in config.workers if item.name == args.worker), None)
    if worker is None:
        raise ValueError(f"unknown worker: {args.worker}")
    task = _task(args.run_dir, args.task)
    command = adapter_for(worker.runtime).build_command(worker, task)
    if worker.host != "local":
        command = SSHExecutor(worker.host).command(command, cwd=task.worktree)
    executable = WorkerSpec(
        worker.name,
        worker.runtime,
        worker.host,
        worker.model,
        command,
        worker.capabilities,
    )
    supervisor = _supervisor(args.run_dir, config.execution.max_concurrency)
    record = supervisor.start(executable, task, timeout=args.timeout)
    print(json.dumps(record.to_dict(), ensure_ascii=False, indent=2))
    return 0


def _run(args: argparse.Namespace) -> int:
    from .assignment import assign_tasks
    from .planning import load_plan, write_tasks
    from .recovery import RunState, TaskState, save_run_state

    plan_file = Path(args.plan_file).resolve()
    plan = load_plan(plan_file)
    config = load_config(args.config)
    explicit = _assignments(args.assign)
    task_ids = {task.id for task in plan.tasks}
    unknown = set(explicit) - task_ids
    if unknown:
        raise ValueError(f"unknown task in explicit assignment: {sorted(unknown)[0]}")
    ready = _ready_tasks(plan.tasks, set())
    assignments = assign_tasks(
        ready,
        config.workers,
        {task.id: explicit[task.id] for task in ready if task.id in explicit},
    )
    missing = [task.id for task in ready if task.id not in assignments]
    if missing and not config.workers:
        raise ValueError(f"no available worker for task: {missing[0]}")

    with tempfile.NamedTemporaryFile(suffix=".json") as stream:
        write_tasks(plan.tasks, stream.name)
        run_dir = prepare(
            config.project.repo,
            stream.name,
            run_id=plan.plan_id,
            base=plan.base_commit,
        )
    manifest = read_manifest(run_dir)
    by_id = {item["id"]: item for item in manifest["tasks"]}
    state = RunState(
        run_id=manifest["run_id"],
        plan_file=str(plan_file),
        base_commit=manifest["base_commit"],
        tasks={
            task.id: TaskState(
                worker=assignments.get(task.id, explicit.get(task.id)),
                status="prepared",
                branch=by_id[task.id]["branch"],
            )
            for task in plan.tasks
        },
    )
    save_run_state(run_dir, state)
    workers = {worker.name: worker for worker in config.workers}
    for task in (item for item in ready if item.id in assignments):
        task_state = state.tasks[task.id]
        _prepare_launch_base(run_dir, task.id, task, state)
        _write_runtime_prompt(
            run_dir,
            task.id,
            task,
            workers[assignments[task.id]],
        )
        record = _launch(
            run_dir,
            task.id,
            workers[assignments[task.id]],
            concurrency=config.execution.max_concurrency,
        )
        task_state.status = "running"
        task_state.attempt += 1
        task_state.pid = record.pid  # type: ignore[attr-defined]
        task_state.last_event = record.started_at or ""  # type: ignore[attr-defined]
        save_run_state(run_dir, state)
    print(Path(run_dir).resolve())
    return 0


def _resume_one(run_dir: str | Path, config_path: str | Path) -> list[str]:
    from .assignment import assign_tasks
    from .planning import load_plan
    from .recovery import load_run_state, reconcile_run, save_run_state

    root = Path(run_dir).resolve()
    state = load_run_state(root)
    manifest = read_manifest(root)
    config = load_config(config_path)
    plan = load_plan(state.plan_file)
    tasks = {task.id: task for task in plan.tasks}
    result_files = {
        item["id"]: item["result_file"] for item in manifest["tasks"]
    }
    restart = reconcile_run(
        state,
        root,
        manifest["repo"],
        result_files=result_files,
    )
    exhausted = [
        task_id
        for task_id in restart
        if state.tasks[task_id].attempt >= config.execution.max_attempts
    ]
    for task_id in exhausted:
        state.tasks[task_id].status = "failed"
    restart = [task_id for task_id in restart if task_id not in exhausted]
    save_run_state(root, state)
    if not restart:
        return []
    completed = {
        task_id
        for task_id, task_state in state.tasks.items()
        if task_state.status == "completed"
    }
    ready = _ready_tasks([tasks[task_id] for task_id in restart], completed)
    ready_ids = {task.id for task in ready}
    for task_id in restart:
        if task_id not in ready_ids:
            state.tasks[task_id].status = "prepared"
    save_run_state(root, state)
    if not ready:
        return []
    busy = {
        task_state.worker
        for task_state in state.tasks.values()
        if task_state.status == "running" and task_state.worker is not None
    }
    available_workers = tuple(worker for worker in config.workers if worker.name not in busy)
    assignments = assign_tasks(
        ready,
        available_workers,
        {
            task_id: state.tasks[task_id].worker
            for task_id in ready_ids
            if state.tasks[task_id].worker is not None
            and state.tasks[task_id].worker not in busy
        },
    )
    missing = [task_id for task_id in ready_ids if task_id not in assignments]
    if missing and not config.workers:
        raise ValueError(f"no available worker for task: {missing[0]}")
    if missing:
        for task_id in missing:
            state.tasks[task_id].status = "prepared"
        save_run_state(root, state)
    workers = {worker.name: worker for worker in config.workers}
    for task_id in [task.id for task in ready if task.id in assignments]:
        _prepare_launch_base(root, task_id, tasks[task_id], state)
        _write_runtime_prompt(
            root,
            task_id,
            tasks[task_id],
            workers[assignments[task_id]],
        )
        record = _launch(
            root,
            task_id,
            workers[assignments[task_id]],
            concurrency=config.execution.max_concurrency,
        )
        task_state = state.tasks[task_id]
        task_state.worker = assignments[task_id]
        task_state.status = "running"
        task_state.attempt += 1
        task_state.pid = record.pid  # type: ignore[attr-defined]
        task_state.last_event = record.started_at or ""  # type: ignore[attr-defined]
        save_run_state(root, state)
    return [task.id for task in ready if task.id in assignments]


def _resume(args: argparse.Namespace) -> int:
    if args.all:
        root = Path(args.root).resolve()
        run_dirs = sorted(path.parent for path in root.glob("*/state.json"))
    else:
        run_dirs = [Path(args.run_dir).resolve()]
    for run_dir in run_dirs:
        restarted = _resume_one(run_dir, args.config)
        print(f"{run_dir}: {', '.join(restarted) if restarted else 'nothing to restart'}")
    return 0


def _wait(args: argparse.Namespace) -> int:
    from .recovery import load_run_state

    root = Path(args.run_dir).resolve()
    deadline = time.monotonic() + args.timeout if args.timeout else None
    previous = ""
    while True:
        restarted = _resume_one(root, args.config)
        state = load_run_state(root)
        summary = ", ".join(
            f"{task_id}={task.status}" for task_id, task in sorted(state.tasks.items())
        )
        if summary != previous:
            print(summary, flush=True)
            previous = summary
        if state.status == "completed":
            return 0
        if state.status in {"failed", "blocked"}:
            return 1
        if deadline is not None and time.monotonic() >= deadline:
            print("wait timeout reached", file=sys.stderr)
            return 1
        if not restarted:
            time.sleep(args.interval)


def _deliver(args: argparse.Namespace) -> int:
    from .delivery import deliver

    config = load_config(args.config)
    commands = args.command or list(config.project.verify)
    report = deliver(
        args.run_dir,
        config.project.repo,
        commands,
        apply=args.apply,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "completed" else 1


def _remote_arguments(args: argparse.Namespace, operation: str) -> list[str]:
    config = ["--config", args.config]
    if operation == "doctor":
        return ["doctor", *config]
    if operation == "run":
        result = ["run", args.plan, *config]
        for assignment in args.assign:
            result.extend(("--assign", assignment))
        return result
    if operation == "status":
        return ["status", "--run-dir", args.run_dir]
    if operation == "logs":
        return [
            "logs",
            "--run-dir",
            args.run_dir,
            "--worker",
            args.worker,
            "--lines",
            str(args.lines),
        ]
    if operation == "resume":
        return ["resume", "--run-dir", args.run_dir, *config]
    if operation == "wait":
        result = [
            "wait",
            "--run-dir",
            args.run_dir,
            *config,
            "--interval",
            str(args.interval),
        ]
        if args.timeout is not None:
            result.extend(("--timeout", str(args.timeout)))
        return result
    if operation == "deliver":
        result = ["deliver", "--run-dir", args.run_dir, *config]
        for command in args.verify_command:
            result.extend(("--command", command))
        if args.apply:
            result.append("--apply")
        return result
    raise ValueError(f"unknown remote operation: {operation}")


def _remote(args: argparse.Namespace) -> int:
    from .remote import RemoteController, print_captured, remote_run_dir

    controller = RemoteController(
        args.host,
        args.repo,
        aicf=args.aicf,
        executable=args.ssh,
    )
    if args.remote_command != "flow":
        capture = args.remote_command == "run"
        result = controller.run(
            _remote_arguments(args, args.remote_command),
            capture_output=capture,
        )
        if capture:
            print_captured(result)
        return result.exit_code

    doctor = controller.run(["doctor", "--config", args.config])
    if doctor.exit_code:
        return doctor.exit_code
    run_args = ["run", args.plan, "--config", args.config]
    for assignment in args.assign:
        run_args.extend(("--assign", assignment))
    started = controller.run(run_args, capture_output=True)
    print_captured(started)
    run_dir = remote_run_dir(started)
    wait_args = [
        "wait",
        "--run-dir",
        run_dir,
        "--config",
        args.config,
        "--interval",
        str(args.interval),
    ]
    if args.timeout is not None:
        wait_args.extend(("--timeout", str(args.timeout)))
    waited = controller.run(wait_args)
    if waited.exit_code:
        return waited.exit_code
    delivery = [
        "deliver",
        "--run-dir",
        run_dir,
        "--config",
        args.config,
    ]
    for command in args.verify_command:
        delivery.extend(("--command", command))
    if args.apply:
        delivery.append("--apply")
    return controller.run(delivery).exit_code


def _workers(args: argparse.Namespace) -> int:
    supervisor = _supervisor(args.run_dir, args.max_concurrency)
    supervisor.reap()
    print(render_table(supervisor.records))
    return 0


def _stop(args: argparse.Namespace) -> int:
    supervisor = _supervisor(args.run_dir, args.max_concurrency)
    record = supervisor.stop(
        args.worker,
        grace_period=args.grace_period,
        kill=not args.no_kill,
    )
    print(json.dumps(record.to_dict(), ensure_ascii=False, indent=2))
    return 0


def _logs(args: argparse.Namespace) -> int:
    records = load_worker_records(args.run_dir)
    record = next((item for item in records if item.worker_id == args.worker), None)
    if record is None:
        raise ValueError(f"unknown worker: {args.worker}")
    path = Path(record.log_file).resolve()
    allowed = (Path(args.run_dir).resolve() / "logs").resolve()
    if not path.is_relative_to(allowed):
        raise ValueError("worker log is outside the run log directory")
    with path.open(encoding="utf-8", errors="replace") as stream:
        print("".join(deque(stream, maxlen=args.lines)), end="")
    return 0


def _watch(args: argparse.Namespace) -> int:
    watch(
        args.run_dir,
        interval=args.interval,
        iterations=args.iterations,
    )
    return 0


def _dashboard(args: argparse.Namespace) -> int:
    serve(
        args.run_dir,
        host=args.host,
        port=args.port,
        log_root=Path(args.run_dir) / "logs",
        refresh=args.refresh,
    )
    return 0


def _integrate(args: argparse.Namespace) -> int:
    for commit in integrate(args.run_dir, args.repo):
        print(commit)
    return 0


def _verify(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    commands = args.command or list(config.project.verify)
    if not commands:
        raise ValueError("no verification commands configured")
    outcomes = verify(config.project.repo, commands)
    for command, exit_code in outcomes:
        print(f"{'PASS' if exit_code == 0 else 'FAIL'}  {command}")
    return 0 if all(code == 0 for _, code in outcomes) else 1


def _monitor_resume(
    config_path: str | Path,
    run_dir: Path,
    task_id: str | None = None,
) -> list[str]:
    restarted = _resume_one(run_dir, config_path)
    if task_id is not None and task_id not in restarted:
        return []
    return restarted


def _monitor_arguments(args: argparse.Namespace) -> list[str]:
    result: list[str] = []
    if args.repo:
        result.extend(("--repo", args.repo))
    elif args.run_dir:
        result.extend(("--run-dir", args.run_dir))
    if args.control:
        result.append("--control")
    if args.config != "factory.yaml":
        result.extend(("--config", args.config))
    return result


def _monitor_provider(repo: Path | None, run_dir: Path | None):
    from .monitor.models import FactorySnapshot, ProjectSnapshot
    from .monitor.state import snapshot_factory, snapshot_project, snapshot_run

    if run_dir is not None:
        run = snapshot_run(run_dir)
        try:
            manifest = read_manifest(run_dir)
            project = Path(manifest["repo"]).expanduser().resolve()
        except (KeyError, OSError, ValueError, json.JSONDecodeError):
            project = run_dir
        return FactorySnapshot(
            generated_at=dt.datetime.now(dt.timezone.utc),
            projects=(
                ProjectSnapshot(
                    name=project.name,
                    path=project,
                    runs=(run,),
                ),
            ),
        )
    if repo is not None:
        return FactorySnapshot(
            generated_at=dt.datetime.now(dt.timezone.utc),
            projects=(snapshot_project(repo),),
        )
    return snapshot_factory()


def _monitor(args: argparse.Namespace) -> int:
    """Compose the monitor implementation while keeping GUI imports lazy."""
    from .monitor import launcher, service

    operation = args.monitor_command
    if operation == "install":
        path = service.install()
        print(path)
        return 0
    if operation == "uninstall":
        path = service.uninstall()
        print(path)
        return 0
    if operation == "status":
        result = service.status()
        output = result.stdout if result.returncode == 0 else result.stderr
        if output:
            print(output, end="" if output.endswith("\n") else "\n")
        return 0 if result.returncode == 0 else 1

    repo = Path(args.repo).resolve() if args.repo else None
    run_dir = Path(args.run_dir).resolve() if args.run_dir else None
    if args.terminal:
        if run_dir is None:
            raise ValueError("--terminal requires --run-dir")
        launcher.launch_terminal_monitor(run_dir)
        return 0
    if args.detach:
        launcher.detach_monitor(_monitor_arguments(args))
        return 0

    from .monitor.actions import MonitorActions
    from .monitor.app import run_monitor

    launcher.check_environment()
    actions = MonitorActions(
        args.control,
        resume_callback=lambda selected_run, task_id=None: _monitor_resume(
            args.config, selected_run, task_id
        ),
    )
    paths = launcher.runtime_paths()
    commands: SimpleQueue[str] = SimpleQueue()
    instance = launcher.SingleInstance(paths, commands.put)
    if not instance.acquire():
        return 0
    try:
        run_monitor(
            lambda: _monitor_provider(repo, run_dir),
            actions,
            control=args.control,
            command_source=commands.get_nowait,
        )
    finally:
        instance.close()
    return 0


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    initialize = commands.add_parser("init", help="create a starter factory.yaml")
    initialize.add_argument("--config", default="factory.yaml")
    initialize.set_defaults(func=_init)
    diagnose = commands.add_parser("doctor", help="check configuration and local tools")
    diagnose.add_argument("--config", default="factory.yaml")
    diagnose.set_defaults(func=_doctor)
    planning = commands.add_parser("plan", help="create and validate a saved plan")
    mode = planning.add_mutually_exclusive_group()
    mode.add_argument("--fast", action="store_true")
    mode.add_argument("--parallel", action="store_true")
    planning.add_argument("--request", required=True)
    planning.add_argument("--tasks")
    planning.add_argument("--output")
    planning.set_defaults(func=_plan)
    run = commands.add_parser("run", help="prepare and start all tasks in a saved plan")
    run.add_argument("plan_file")
    run.add_argument("--config", default="factory.yaml")
    run.add_argument("--assign", action="append", default=[])
    run.set_defaults(func=_run)
    resume = commands.add_parser("resume", help="restart unfinished tasks")
    resume_target = resume.add_mutually_exclusive_group(required=True)
    resume_target.add_argument("--run-dir")
    resume_target.add_argument("--all", action="store_true")
    resume.add_argument("--root", default=".ai-code-factory/runs")
    resume.add_argument("--config", default="factory.yaml")
    resume.set_defaults(func=_resume)
    wait_for_run = commands.add_parser(
        "wait", help="advance dependencies and wait for a terminal run state"
    )
    wait_for_run.add_argument("--run-dir", required=True)
    wait_for_run.add_argument("--config", default="factory.yaml")
    wait_for_run.add_argument("--interval", type=float, default=2.0)
    wait_for_run.add_argument("--timeout", type=float)
    wait_for_run.set_defaults(func=_wait)
    make = commands.add_parser("prepare", help="create worktrees and task documents")
    make.add_argument("--repo")
    make.add_argument("--tasks")
    make.add_argument("--config", default="factory.yaml")
    make.add_argument("--run-id")
    make.add_argument("--base", default="HEAD")
    make.set_defaults(func=_prepare)
    show = commands.add_parser("status", help="show worker result status")
    show.add_argument("--run-dir", required=True)
    show.set_defaults(func=_status)
    gather = commands.add_parser("collect", help="write a compact run summary")
    gather.add_argument("--run-dir", required=True)
    gather.set_defaults(func=_collect)
    launch = commands.add_parser("start", help="start one configured AI worker")
    launch.add_argument("--run-dir", required=True)
    launch.add_argument("--task", required=True)
    launch.add_argument("--worker", required=True)
    launch.add_argument("--config", default="factory.yaml")
    launch.add_argument("--timeout", type=float)
    launch.set_defaults(func=_start)
    workers = commands.add_parser("workers", help="show supervised worker processes")
    workers.add_argument("--run-dir", required=True)
    workers.add_argument("--max-concurrency", type=int, default=1)
    workers.set_defaults(func=_workers)
    stop = commands.add_parser("stop", help="stop one supervised worker")
    stop.add_argument("--run-dir", required=True)
    stop.add_argument("--worker", required=True)
    stop.add_argument("--grace-period", type=float, default=5.0)
    stop.add_argument("--no-kill", action="store_true")
    stop.add_argument("--max-concurrency", type=int, default=1)
    stop.set_defaults(func=_stop)
    logs = commands.add_parser("logs", help="print the tail of a worker log")
    logs.add_argument("--run-dir", required=True)
    logs.add_argument("--worker", required=True)
    logs.add_argument("--lines", type=int, default=80)
    logs.set_defaults(func=_logs)
    live = commands.add_parser("watch", help="continuously display worker state")
    live.add_argument("--run-dir", required=True)
    live.add_argument("--interval", type=float, default=1.0)
    live.add_argument("--iterations", type=int)
    live.set_defaults(func=_watch)
    dashboard = commands.add_parser("dashboard", help="serve the read-only web UI")
    dashboard.add_argument("--run-dir", required=True)
    dashboard.add_argument("--host", default="127.0.0.1")
    dashboard.add_argument("--port", type=int, default=8787)
    dashboard.add_argument("--refresh", type=int, default=3)
    dashboard.set_defaults(func=_dashboard)
    merge = commands.add_parser("integrate", help="cherry-pick completed candidates")
    merge.add_argument("--run-dir", required=True)
    merge.add_argument("--repo", required=True)
    merge.set_defaults(func=_integrate)
    check = commands.add_parser("verify", help="run project verification commands")
    check.add_argument("--config", default="factory.yaml")
    check.add_argument("--command", action="append")
    check.set_defaults(func=_verify)
    deliver_command = commands.add_parser(
        "deliver", help="safely integrate, verify, and record the final delivery"
    )
    deliver_command.add_argument("--run-dir", required=True)
    deliver_command.add_argument("--config", default="factory.yaml")
    deliver_command.add_argument("--command", action="append")
    deliver_command.add_argument(
        "--apply",
        action="store_true",
        help="fast-forward the clean project worktree after verification",
    )
    deliver_command.set_defaults(func=_deliver)
    remote = commands.add_parser(
        "remote", help="control an always-on Linux factory through an SSH alias"
    )
    remote.add_argument("host", help="configured OpenSSH host alias")
    remote.add_argument("--repo", required=True, help="absolute repository path on Linux")
    remote.add_argument(
        "--aicf",
        default="aicf",
        help="aicf executable name or absolute path on Linux",
    )
    remote.add_argument("--ssh", default="ssh", help=argparse.SUPPRESS)
    remote_commands = remote.add_subparsers(dest="remote_command", required=True)

    remote_doctor = remote_commands.add_parser("doctor")
    remote_doctor.add_argument("--config", default="factory.yaml")
    remote_doctor.set_defaults(func=_remote)

    def add_remote_run_options(command: argparse.ArgumentParser) -> None:
        command.add_argument("--plan", required=True, help="plan path already on Linux")
        command.add_argument("--config", default="factory.yaml")
        command.add_argument("--assign", action="append", default=[])

    remote_run = remote_commands.add_parser("run")
    add_remote_run_options(remote_run)
    remote_run.set_defaults(func=_remote)

    remote_status = remote_commands.add_parser("status")
    remote_status.add_argument("--run-dir", required=True)
    remote_status.set_defaults(func=_remote, config="factory.yaml")

    remote_logs = remote_commands.add_parser("logs")
    remote_logs.add_argument("--run-dir", required=True)
    remote_logs.add_argument("--worker", required=True)
    remote_logs.add_argument("--lines", type=int, default=80)
    remote_logs.set_defaults(func=_remote, config="factory.yaml")

    remote_resume = remote_commands.add_parser("resume")
    remote_resume.add_argument("--run-dir", required=True)
    remote_resume.add_argument("--config", default="factory.yaml")
    remote_resume.set_defaults(func=_remote)

    def add_remote_wait_options(command: argparse.ArgumentParser) -> None:
        command.add_argument("--run-dir", required=True)
        command.add_argument("--config", default="factory.yaml")
        command.add_argument("--interval", type=float, default=2.0)
        command.add_argument("--timeout", type=float)

    remote_wait = remote_commands.add_parser("wait")
    add_remote_wait_options(remote_wait)
    remote_wait.set_defaults(func=_remote)

    def add_remote_delivery_options(
        command: argparse.ArgumentParser, *, include_config: bool = True
    ) -> None:
        if include_config:
            command.add_argument("--config", default="factory.yaml")
        command.add_argument("--command", dest="verify_command", action="append", default=[])
        command.add_argument("--apply", action="store_true")

    remote_deliver = remote_commands.add_parser("deliver")
    remote_deliver.add_argument("--run-dir", required=True)
    add_remote_delivery_options(remote_deliver)
    remote_deliver.set_defaults(func=_remote)

    remote_flow = remote_commands.add_parser(
        "flow", help="doctor, run, wait, and deliver one existing Linux plan"
    )
    add_remote_run_options(remote_flow)
    remote_flow.add_argument("--interval", type=float, default=2.0)
    remote_flow.add_argument("--timeout", type=float)
    add_remote_delivery_options(remote_flow, include_config=False)
    remote_flow.set_defaults(func=_remote)
    monitor = commands.add_parser("monitor", help="open the native run monitor")
    monitor_target = monitor.add_mutually_exclusive_group()
    monitor_target.add_argument("--repo")
    monitor_target.add_argument("--run-dir")
    monitor.add_argument("--control", action="store_true")
    monitor.add_argument("--detach", action="store_true")
    monitor.add_argument(
        "--terminal",
        action="store_true",
        help="open a visible terminal progress window",
    )
    monitor.add_argument("--config", default="factory.yaml")
    monitor.set_defaults(func=_monitor, monitor_command=None)
    monitor_commands = monitor.add_subparsers(dest="monitor_command")
    monitor_install = monitor_commands.add_parser(
        "install", help="install the user monitor service"
    )
    monitor_install.set_defaults(func=_monitor)
    monitor_uninstall = monitor_commands.add_parser(
        "uninstall", help="uninstall the user monitor service"
    )
    monitor_uninstall.set_defaults(func=_monitor)
    monitor_status = monitor_commands.add_parser(
        "status", help="show monitor service status"
    )
    monitor_status.set_defaults(func=_monitor)
    return root


def main(argv: list[str] | None = None) -> int:
    try:
        args = parser().parse_args(argv)
        return args.func(args)
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

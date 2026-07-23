"""Standalone command-line interface for AI Code Factory."""

from __future__ import annotations

import argparse
import json
import sys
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
    )
    supervisor = _supervisor(args.run_dir, config.execution.max_concurrency)
    record = supervisor.start(executable, task, timeout=args.timeout)
    print(json.dumps(record.to_dict(), ensure_ascii=False, indent=2))
    return 0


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


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    initialize = commands.add_parser("init", help="create a starter factory.yaml")
    initialize.add_argument("--config", default="factory.yaml")
    initialize.set_defaults(func=_init)
    diagnose = commands.add_parser("doctor", help="check configuration and local tools")
    diagnose.add_argument("--config", default="factory.yaml")
    diagnose.set_defaults(func=_doctor)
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

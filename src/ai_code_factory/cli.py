"""Standalone command-line interface for AI Code Factory."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import init_config, load_config
from .coordinator import collect, get_status, prepare, read_manifest
from .doctor import run_doctor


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

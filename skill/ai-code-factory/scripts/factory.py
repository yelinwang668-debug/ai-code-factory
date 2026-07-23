#!/usr/bin/env python3
"""Small worktree/task coordinator for AI coding workers."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any


ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
SKILL_DIR = Path(__file__).resolve().parent.parent
TASK_TEMPLATE = SKILL_DIR / "assets" / "TASK.md.template"


def run_git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        message = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"git {' '.join(args)} failed: {message}")
    return result.stdout.strip()


def load_tasks(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError("tasks file must be a non-empty JSON array")
    seen: set[str] = set()
    for item in data:
        if not isinstance(item, dict):
            raise ValueError("each task must be an object")
        task_id = item.get("id")
        if not isinstance(task_id, str) or not ID_RE.fullmatch(task_id):
            raise ValueError(f"invalid task id: {task_id!r}")
        if task_id in seen:
            raise ValueError(f"duplicate task id: {task_id}")
        seen.add(task_id)
        for key in ("title", "instructions"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise ValueError(f"task {task_id}: {key} is required")
        for key in ("write_paths", "verify"):
            value = item.get(key, [])
            if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
                raise ValueError(f"task {task_id}: {key} must be a string array")
            item[key] = value
    return data


def bullet(items: list[str], empty: str) -> str:
    return "\n".join(f"- `{item}`" for item in items) if items else f"- {empty}"


def prepare(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    tasks_path = Path(args.tasks).resolve()
    if not (repo / ".git").exists():
        try:
            run_git(repo, "rev-parse", "--git-dir")
        except RuntimeError as exc:
            raise ValueError(f"not a Git repository: {repo}") from exc

    tasks = load_tasks(tasks_path)
    run_id = args.run_id or dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    if not ID_RE.fullmatch(run_id):
        raise ValueError("run id may only contain letters, numbers, dot, underscore, hyphen")

    control_dir = repo / ".ai-code-factory" / "runs" / run_id
    worktrees_root = repo.parent / ".ai-code-factory-worktrees" / repo.name / run_id
    if control_dir.exists() or worktrees_root.exists():
        raise ValueError(f"run already exists: {run_id}")

    base = run_git(repo, "rev-parse", args.base)
    template = TASK_TEMPLATE.read_text(encoding="utf-8")
    manifest: dict[str, Any] = {
        "run_id": run_id,
        "repo": str(repo),
        "base_commit": base,
        "tasks": [],
    }

    control_dir.mkdir(parents=True)
    worktrees_root.mkdir(parents=True)
    for task in tasks:
        task_id = task["id"]
        branch = f"ai-factory/{run_id}/{task_id}"
        worktree = worktrees_root / task_id
        task_dir = control_dir / task_id
        task_dir.mkdir()
        result_file = task_dir / "RESULT.json"
        run_git(repo, "worktree", "add", "-b", branch, str(worktree), base)

        rendered = (
            template.replace("{{title}}", task["title"])
            .replace("{{task_id}}", task_id)
            .replace("{{branch}}", branch)
            .replace("{{worktree}}", str(worktree))
            .replace("{{result_file}}", str(result_file))
            .replace("{{instructions}}", task["instructions"])
            .replace("{{write_paths}}", bullet(task["write_paths"], "未限定；避免修改无关文件"))
            .replace("{{verify}}", bullet(task["verify"], "执行项目已有的最小 smoke test"))
        )
        task_file = task_dir / "TASK.md"
        task_file.write_text(rendered, encoding="utf-8")
        manifest["tasks"].append(
            {
                "id": task_id,
                "branch": branch,
                "worktree": str(worktree),
                "task_file": str(task_file),
                "result_file": str(result_file),
            }
        )

    (control_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(control_dir)
    for task in manifest["tasks"]:
        print(f"{task['id']}: {task['worktree']} -> {task['task_file']}")
    return 0


def read_manifest(run_dir: Path) -> dict[str, Any]:
    path = run_dir.resolve() / "manifest.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
        raise ValueError(f"invalid manifest: {path}")
    return data


def task_status(task: dict[str, Any]) -> dict[str, Any]:
    result_path = Path(task["result_file"])
    status = "pending"
    candidate = ""
    summary = ""
    if result_path.exists():
        try:
            result = json.loads(result_path.read_text(encoding="utf-8"))
            status = str(result.get("status", "invalid"))
            candidate = str(result.get("candidate_commit") or "")
            summary = str(result.get("summary") or "")
        except (json.JSONDecodeError, OSError):
            status = "invalid"
    return {
        "id": task["id"],
        "status": status,
        "candidate_commit": candidate,
        "summary": summary,
    }


def status(args: argparse.Namespace) -> int:
    manifest = read_manifest(Path(args.run_dir))
    rows = [task_status(task) for task in manifest["tasks"]]
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0 if all(row["status"] == "completed" for row in rows) else 1


def collect(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir).resolve()
    manifest = read_manifest(run_dir)
    rows = [task_status(task) for task in manifest["tasks"]]
    lines = [f"# Run {manifest['run_id']}", "", f"Base: `{manifest['base_commit']}`", ""]
    for row in rows:
        lines.extend(
            [
                f"## {row['id']}: {row['status']}",
                "",
                f"- Candidate: `{row['candidate_commit'] or 'none'}`",
                f"- Summary: {row['summary'] or 'none'}",
                "",
            ]
        )
    summary_path = run_dir / "SUMMARY.md"
    summary_path.write_text("\n".join(lines), encoding="utf-8")
    print(summary_path)
    return 0


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)

    make = commands.add_parser("prepare", help="create worktrees and task documents")
    make.add_argument("--repo", required=True)
    make.add_argument("--tasks", required=True)
    make.add_argument("--run-id")
    make.add_argument("--base", default="HEAD")
    make.set_defaults(func=prepare)

    show = commands.add_parser("status", help="show worker result status")
    show.add_argument("--run-dir", required=True)
    show.set_defaults(func=status)

    gather = commands.add_parser("collect", help="write a compact run summary")
    gather.add_argument("--run-dir", required=True)
    gather.set_defaults(func=collect)
    return root


def main() -> int:
    try:
        args = parser().parse_args()
        return args.func(args)
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

"""Integrate worker commits and run project verification commands."""

from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path
from typing import Iterable

from .coordinator import validate_result


def candidate_commits(run_dir: str | Path) -> list[str]:
    root = Path(run_dir).resolve()
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    commits: list[str] = []
    for task in manifest["tasks"]:
        result_path = Path(task["result_file"])
        result = validate_result(
            json.loads(result_path.read_text(encoding="utf-8")),
            task["id"],
        )
        if result.get("status") != "completed" or not result.get("candidate_commit"):
            raise ValueError(f"task {task['id']} has no completed candidate")
        commits.append(str(result["candidate_commit"]))
    return commits


def integrate(run_dir: str | Path, repo: str | Path) -> list[str]:
    target = Path(repo).resolve()
    commits = candidate_commits(run_dir)
    for commit in commits:
        result = subprocess.run(
            ["git", "-C", str(target), "cherry-pick", commit],
            text=True,
            capture_output=True,
            check=False,
        )
        if result.returncode:
            detail = result.stderr.strip() or result.stdout.strip()
            raise RuntimeError(f"cherry-pick {commit} failed: {detail}")
    return commits


def verify(repo: str | Path, commands: Iterable[str]) -> list[tuple[str, int]]:
    target = Path(repo).resolve()
    outcomes: list[tuple[str, int]] = []
    for command in commands:
        argv = shlex.split(command)
        if not argv:
            raise ValueError("verification command must not be empty")
        result = subprocess.run(argv, cwd=target, check=False)
        outcomes.append((command, result.returncode))
        if result.returncode:
            break
    return outcomes

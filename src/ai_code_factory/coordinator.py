"""Git worktree and task-file coordination."""

from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
from pathlib import Path
from typing import Any


ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
TASK_TEMPLATE = """\
# {{title}}

- Task ID: `{{task_id}}`
- Branch: `{{branch}}`
- Worktree: `{{worktree}}`
- Result file: `{{result_file}}`

## 目标

{{instructions}}

## 允许写入

{{write_paths}}

## 最小验证

{{verify}}

## 完成条件

1. 完成目标范围内的代码。
2. 执行最小验证。
3. 提交代码，并将完整 commit SHA 写入 Result file。
4. 按 `references/task-format.md` 的 `RESULT.json` 格式报告结果。
"""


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


def ensure_local_exclude(repo: Path) -> Path:
    """Keep factory runtime state out of project status without editing .gitignore."""
    relative = run_git(repo, "rev-parse", "--git-path", "info/exclude")
    target = Path(relative)
    if not target.is_absolute():
        target = repo / target
    target = target.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    content = target.read_text(encoding="utf-8") if target.exists() else ""
    rule = ".ai-code-factory/"
    if rule not in {line.strip() for line in content.splitlines()}:
        prefix = "" if not content or content.endswith("\n") else "\n"
        target.write_text(f"{content}{prefix}{rule}\n", encoding="utf-8")
    return target


def validate_result(value: Any, task_id: str) -> dict[str, Any]:
    """Validate the complete Result v2 contract without coercing field types."""
    if not isinstance(value, dict):
        raise ValueError("result must be an object")
    required = {
        "schema_version",
        "task_id",
        "status",
        "summary",
        "candidate_commit",
        "changed_files",
        "verification",
        "risks",
    }
    missing = required - set(value)
    if missing:
        raise ValueError(f"missing result field: {sorted(missing)[0]}")
    if type(value["schema_version"]) is not int or value["schema_version"] != 2:
        raise ValueError("result.schema_version must be integer 2")
    if value["task_id"] != task_id:
        raise ValueError(f"result.task_id must be {task_id!r}")
    if value["status"] not in {"completed", "failed", "blocked"}:
        raise ValueError("result.status must be completed, failed, or blocked")
    for field in ("summary", "candidate_commit"):
        if not isinstance(value[field], str):
            raise ValueError(f"result.{field} must be a string")
    for field in ("changed_files", "risks"):
        if not isinstance(value[field], list) or not all(
            isinstance(item, str) for item in value[field]
        ):
            raise ValueError(f"result.{field} must be a string array")
    if not isinstance(value["verification"], list) or not all(
        isinstance(item, dict) for item in value["verification"]
    ):
        raise ValueError("result.verification must be an object array")
    if value["status"] == "completed" and not value["candidate_commit"]:
        raise ValueError("completed result requires candidate_commit")
    return value


def load_tasks(path: str | Path) -> list[dict[str, Any]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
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
            if not isinstance(value, list) or not all(isinstance(entry, str) for entry in value):
                raise ValueError(f"task {task_id}: {key} must be a string array")
            item[key] = value
    return data


def _bullet(items: list[str], empty: str) -> str:
    return "\n".join(f"- `{item}`" for item in items) if items else f"- {empty}"


def prepare(
    repo: str | Path,
    tasks_path: str | Path,
    *,
    run_id: str | None = None,
    base: str = "HEAD",
) -> Path:
    repo_path = Path(repo).resolve()
    try:
        run_git(repo_path, "rev-parse", "--git-dir")
    except RuntimeError as exc:
        raise ValueError(f"not a Git repository: {repo_path}") from exc
    tasks = load_tasks(tasks_path)
    ensure_local_exclude(repo_path)
    run_id = run_id or dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    if not ID_RE.fullmatch(run_id):
        raise ValueError("run id may only contain letters, numbers, dot, underscore, hyphen")
    control_dir = repo_path / ".ai-code-factory" / "runs" / run_id
    worktrees_root = repo_path.parent / ".ai-code-factory-worktrees" / repo_path.name / run_id
    if control_dir.exists() or worktrees_root.exists():
        raise ValueError(f"run already exists: {run_id}")
    base_commit = run_git(repo_path, "rev-parse", base)
    manifest: dict[str, Any] = {
        "run_id": run_id,
        "repo": str(repo_path),
        "base_commit": base_commit,
        "tasks": [],
    }
    control_dir.mkdir(parents=True)
    worktrees_root.mkdir(parents=True)
    try:
        for task in tasks:
            task_id = task["id"]
            branch = f"ai-factory/{run_id}/{task_id}"
            worktree = worktrees_root / task_id
            task_dir = control_dir / task_id
            task_dir.mkdir()
            result_file = task_dir / "RESULT.json"
            run_git(repo_path, "worktree", "add", "-b", branch, str(worktree), base_commit)
            rendered = (
                TASK_TEMPLATE.replace("{{title}}", task["title"])
                .replace("{{task_id}}", task_id)
                .replace("{{branch}}", branch)
                .replace("{{worktree}}", str(worktree))
                .replace("{{result_file}}", str(result_file))
                .replace("{{instructions}}", task["instructions"])
                .replace("{{write_paths}}", _bullet(task["write_paths"], "未限定；避免修改无关文件"))
                .replace("{{verify}}", _bullet(task["verify"], "执行项目已有的最小 smoke test"))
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
    except Exception:
        # Keep successfully created worktrees discoverable via their task docs;
        # callers receive the original error and can clean them explicitly.
        raise
    (control_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return control_dir


def read_manifest(run_dir: str | Path) -> dict[str, Any]:
    path = Path(run_dir).resolve() / "manifest.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
        raise ValueError(f"invalid manifest: {path}")
    return data


def task_status(task: dict[str, Any]) -> dict[str, Any]:
    result_path = Path(task["result_file"])
    status, candidate, summary = "pending", "", ""
    if result_path.exists():
        try:
            result = json.loads(result_path.read_text(encoding="utf-8"))
            result = validate_result(result, task["id"])
            status = str(result.get("status", "invalid"))
            candidate = str(result.get("candidate_commit") or "")
            summary = str(result.get("summary") or "")
        except (json.JSONDecodeError, OSError, ValueError) as exc:
            status = "invalid"
            summary = str(exc)
    return {
        "id": task["id"],
        "status": status,
        "candidate_commit": candidate,
        "summary": summary,
    }


def get_status(run_dir: str | Path) -> list[dict[str, Any]]:
    manifest = read_manifest(run_dir)
    return [task_status(task) for task in manifest["tasks"]]


def collect(run_dir: str | Path) -> Path:
    target = Path(run_dir).resolve()
    manifest = read_manifest(target)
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
    summary_path = target / "SUMMARY.md"
    summary_path.write_text("\n".join(lines), encoding="utf-8")
    return summary_path

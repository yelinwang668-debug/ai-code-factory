"""Durable run state and restart reconciliation.

This module deliberately does not import or call the process supervisor.  It
only turns persisted evidence into task state and a deterministic restart list.
"""

from __future__ import annotations

import json
import os
import subprocess
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping


STATE_FILE = "state.json"
TASK_STATUSES = {
    "pending",
    "prepared",
    "running",
    "completed",
    "failed",
    "interrupted",
    "blocked",
}
TERMINAL_RESULT_STATUSES = {"completed", "failed", "blocked"}


@dataclass
class TaskState:
    worker: str | None = None
    status: str = "pending"
    attempt: int = 0
    pid: int | None = None
    branch: str = ""
    launch_base: str = ""
    last_event: str = ""

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "TaskState":
        if not isinstance(value, Mapping):
            raise ValueError("task state must be an object")
        status = value.get("status", "pending")
        attempt = value.get("attempt", 0)
        pid = value.get("pid")
        if status not in TASK_STATUSES:
            raise ValueError(f"invalid task status: {status!r}")
        if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 0:
            raise ValueError("task attempt must be a non-negative integer")
        if pid is not None and (
            not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0
        ):
            raise ValueError("task pid must be a positive integer or null")
        for key in ("worker", "branch", "launch_base", "last_event"):
            item = value.get(key, None if key == "worker" else "")
            if item is not None and not isinstance(item, str):
                raise ValueError(f"task {key} must be a string")
        return cls(
            worker=value.get("worker"),
            status=status,
            attempt=attempt,
            pid=pid,
            branch=value.get("branch", ""),
            launch_base=value.get("launch_base", ""),
            last_event=value.get("last_event", ""),
        )


@dataclass
class RunState:
    run_id: str
    plan_file: str
    base_commit: str
    status: str = "pending"
    tasks: dict[str, TaskState] = field(default_factory=dict)
    schema_version: int = 1

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["status"] = derive_run_status(self.tasks)
        return value

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "RunState":
        if not isinstance(value, Mapping) or value.get("schema_version") != 1:
            raise ValueError("run state schema_version must be 1")
        for key in ("run_id", "plan_file", "base_commit"):
            if not isinstance(value.get(key), str):
                raise ValueError(f"run state {key} must be a string")
        raw_tasks = value.get("tasks")
        if not isinstance(raw_tasks, Mapping):
            raise ValueError("run state tasks must be an object")
        tasks: dict[str, TaskState] = {}
        for task_id, task in raw_tasks.items():
            if not isinstance(task_id, str) or not task_id:
                raise ValueError("task id must be a non-empty string")
            tasks[task_id] = TaskState.from_dict(task)
        return cls(
            run_id=value["run_id"],
            plan_file=value["plan_file"],
            base_commit=value["base_commit"],
            status=derive_run_status(tasks),
            tasks=tasks,
        )


def derive_run_status(tasks: Mapping[str, TaskState | Mapping[str, Any]]) -> str:
    """Derive the run status solely from its task statuses."""
    statuses = {
        task.status if isinstance(task, TaskState) else task.get("status", "pending")
        for task in tasks.values()
    }
    if not statuses:
        return "pending"
    if statuses == {"completed"}:
        return "completed"
    if "running" in statuses:
        return "running"
    if "failed" in statuses:
        return "failed"
    if "blocked" in statuses:
        return "blocked"
    if "interrupted" in statuses:
        return "interrupted"
    if "prepared" in statuses:
        return "prepared"
    return "pending"


def _state_path(path: str | Path) -> Path:
    target = Path(path)
    # A JSON suffix denotes an explicit state file.  Everything else is a run
    # directory, including one that has not been created yet.
    return target if target.suffix.lower() == ".json" else target / STATE_FILE


def save_run_state(path: str | Path, state: RunState) -> Path:
    """Atomically save *state*, including an fsync of file and directory."""
    target = _state_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    state.status = derive_run_status(state.tasks)
    temporary = target.with_name(
        f".{target.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    )
    try:
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(state.to_dict(), stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
        try:
            directory_fd = os.open(target.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError:
            pass
    finally:
        temporary.unlink(missing_ok=True)
    return target


def load_run_state(path: str | Path) -> RunState:
    target = _state_path(path)
    try:
        value = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"invalid run state JSON: {target}") from error
    return RunState.from_dict(value)


def pid_is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # PID namespaces may make kill(2) report EPERM for a host PID which is
        # not visible to this worker.  Do not treat that as proof of life.
        return Path(f"/proc/{pid}/stat").is_file()
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        return stat.rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return True


def commit_exists(repo: str | Path, candidate: str) -> bool:
    if not candidate:
        return False
    result = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "-e", f"{candidate}^{{commit}}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.returncode == 0


def _terminal_result(path: Path) -> tuple[str, str] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(value, dict) or value.get("status") not in TERMINAL_RESULT_STATUSES:
        return None
    candidate = value.get("candidate_commit") or ""
    return value["status"], candidate if isinstance(candidate, str) else ""


def reconcile_run(
    state: RunState,
    run_dir: str | Path,
    repo: str | Path,
    *,
    result_files: Mapping[str, str | Path] | None = None,
    is_pid_alive: Callable[[int], bool] = pid_is_alive,
    has_commit: Callable[[str | Path, str], bool] = commit_exists,
) -> list[str]:
    """Reconcile evidence and return task ids that should be restarted.

    Result files default to ``<run_dir>/<task-id>/RESULT.json``.  The state is
    updated in memory; callers choose when to persist it.
    """
    root = Path(run_dir)
    restart: list[str] = []
    for task_id, task in state.tasks.items():
        result_path = (
            Path(result_files[task_id])
            if result_files and task_id in result_files
            else root / task_id / "RESULT.json"
        )
        result = _terminal_result(result_path)
        if result is not None:
            result_status, candidate = result
            if result_status != "completed" or has_commit(repo, candidate):
                task.status = result_status
                task.pid = None
                continue

        if task.status == "running" and task.pid is not None and is_pid_alive(task.pid):
            continue
        task.status = "interrupted"
        task.pid = None
        restart.append(task_id)
    state.status = derive_run_status(state.tasks)
    return restart


def reconcile_and_save(
    state_path: str | Path,
    repo: str | Path,
    **kwargs: Any,
) -> list[str]:
    """Load, reconcile, and atomically persist a run state."""
    target = _state_path(state_path)
    state = load_run_state(target)
    restart = reconcile_run(state, target.parent, repo, **kwargs)
    save_run_state(target, state)
    return restart


# Compact compatibility aliases for callers that use the module as a store.
save_state = save_run_state
load_state = load_run_state
reconcile = reconcile_run

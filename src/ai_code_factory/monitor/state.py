"""Read-only, fault-tolerant monitor state aggregation."""

from __future__ import annotations

import json
import os
import subprocess
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .discovery import discover_projects, discover_runs
from .models import FactorySnapshot, ProjectSnapshot, RunSnapshot, TaskSnapshot

DISPLAY_STATUSES = frozenset(
    {
        "pending", "waiting", "prepared", "starting", "running", "idle",
        "completed", "verification_failed", "delivery_blocked", "interrupted",
        "failed", "blocked",
    }
)
EVENT_PHASES = frozenset(
    {"reading", "implementing", "verifying", "committing", "completed", "blocked"}
)
_TERMINAL = {"completed", "verification_failed", "delivery_blocked", "failed", "blocked"}


def _json_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _path(value: Any, fallback: Path | None = None) -> Path | None:
    if isinstance(value, str) and value:
        return Path(value).expanduser().absolute()
    return fallback.absolute() if fallback is not None else None


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.replace(tzinfo=parsed.tzinfo or timezone.utc)
    except ValueError:
        return None


def _mtime(path: Path | None) -> datetime | None:
    if path is None:
        return None
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    except OSError:
        return None


def read_events(path: str | Path, *, max_bytes: int = 256 * 1024) -> tuple[dict[str, Any], ...]:
    """Read valid Event v1 records from a bounded suffix of an events file."""
    target = Path(path)
    if max_bytes < 1:
        return ()
    try:
        size = target.stat().st_size
        with target.open("rb") as stream:
            start = max(0, size - max_bytes)
            stream.seek(start)
            data = stream.read(max_bytes)
    except OSError:
        return ()
    if start:
        first_newline = data.find(b"\n")
        data = b"" if first_newline < 0 else data[first_newline + 1 :]
    # A concurrently written final record is not evidence until newline-terminated.
    if data and not data.endswith(b"\n"):
        data = data.rsplit(b"\n", 1)[0] + b"\n" if b"\n" in data else b""
    events: list[dict[str, Any]] = []
    for raw in data.splitlines():
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            continue
        if (
            isinstance(value, dict)
            and value.get("schema_version") == 1
            and value.get("phase") in EVENT_PHASES
            and isinstance(value.get("message"), str)
            and len(value["message"]) <= 240
            and _time(value.get("time")) is not None
        ):
            events.append(value)
    return tuple(events)


def tail_log(path: str | Path, *, lines: int = 80, max_bytes: int = 64 * 1024) -> str:
    """Return a line- and byte-bounded UTF-8 log suffix."""
    if lines <= 0 or max_bytes <= 0:
        return ""
    target = Path(path)
    try:
        size = target.stat().st_size
        with target.open("rb") as stream:
            stream.seek(max(0, size - max_bytes))
            data = stream.read(max_bytes)
    except OSError:
        return ""
    if size > max_bytes and b"\n" in data:
        data = data.split(b"\n", 1)[1]
    return b"\n".join(deque(data.splitlines(), maxlen=lines)).decode(
        "utf-8", errors="replace"
    )


def pid_is_alive(pid: int) -> bool:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return Path(f"/proc/{pid}/stat").is_file()
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return True


def commit_exists(repo: str | Path, candidate: str) -> bool:
    if not candidate:
        return False
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), "cat-file", "-e", f"{candidate}^{{commit}}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )
    except OSError:
        return False
    return result.returncode == 0


def _workers(path: Path) -> dict[str, dict[str, Any]]:
    value = _json_object(path)
    raw: Any = value.get("workers", value.get("records", []))
    if not value:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            raw = []
    if isinstance(raw, dict):
        raw = list(raw.values())
    if not isinstance(raw, list):
        return {}
    result: dict[str, dict[str, Any]] = {}
    for record in raw:
        if isinstance(record, dict) and isinstance(record.get("task_id"), str):
            current = result.get(record["task_id"])
            if current is None or _text(record.get("started_at")) >= _text(current.get("started_at")):
                result[record["task_id"]] = record
    return result


def _verification(result: Mapping[str, Any]) -> tuple[str, bool]:
    raw = result.get("verification")
    if not isinstance(raw, list):
        return "", False
    summaries: list[str] = []
    failed = False
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        summary = _text(item.get("summary")) or _text(item.get("command"))
        if summary:
            summaries.append(summary)
        code = item.get("exit_code")
        failed = failed or (isinstance(code, int) and not isinstance(code, bool) and code != 0)
    return "; ".join(summaries), failed


def _title(task: Mapping[str, Any], task_file: Path | None, task_id: str) -> str:
    title = _text(task.get("title"))
    if title:
        return title
    if task_file is not None:
        try:
            for line in task_file.read_text(encoding="utf-8").splitlines():
                if line.startswith("# "):
                    return line[2:].strip() or task_id
        except (OSError, UnicodeError):
            pass
    return task_id


def _task_snapshot(
    task_id: str,
    item: Mapping[str, Any],
    run_dir: Path,
    repo: Path,
    state: Mapping[str, Any],
    worker: Mapping[str, Any],
    *,
    alive: Callable[[int], bool],
    has_commit: Callable[[str | Path, str], bool],
    now: datetime,
    idle_seconds: float,
) -> TaskSnapshot:
    task_dir = run_dir / task_id
    task_file = _path(item.get("task_file"), task_dir / "TASK.md")
    result_file = _path(item.get("result_file"), task_dir / "RESULT.json")
    worktree = _path(item.get("worktree"))
    log_file = _path(worker.get("log_file"))
    result = _json_object(result_file) if result_file else {}
    event_file = task_dir / "EVENTS.jsonl"
    events = read_events(event_file)
    event = events[-1] if events else {}
    verification, verification_failed = _verification(result)
    candidate = _text(result.get("candidate_commit"))
    result_status = (
        result.get("status")
        if result.get("schema_version") == 2
        and result.get("task_id") == task_id
        and result.get("status") in {"completed", "failed", "blocked"}
        else None
    )
    phase = _text(event.get("phase"))
    message = _text(event.get("message"))
    durable = _text(state.get("status"))
    worker_status = _text(worker.get("status"))
    pid = worker.get("pid", state.get("pid"))
    is_live = isinstance(pid, int) and not isinstance(pid, bool) and alive(pid)

    # Result evidence always wins over stale process bookkeeping.
    if result_status == "completed":
        if not candidate or not has_commit(repo, candidate):
            status = "delivery_blocked"
            message = message or "Candidate commit is missing or unavailable"
        elif verification_failed:
            status = "verification_failed"
        else:
            status = "completed"
        phase = phase or "completed"
    elif result_status in {"failed", "blocked"}:
        status = str(result_status)
        phase = phase or ("blocked" if status == "blocked" else "")
        message = message or _text(result.get("summary"))
    elif is_live:
        status = "starting" if worker_status == "starting" else "running"
    elif durable == "running" or worker_status in {"starting", "running"}:
        status = "interrupted"
    elif durable in DISPLAY_STATUSES:
        status = durable
    elif worker_status in {"failed", "timeout", "stopped", "interrupted"}:
        status = "interrupted" if worker_status in {"stopped", "interrupted"} else "failed"
    elif worker_status == "completed":
        status = "delivery_blocked"
        message = message or "Worker exited without a valid Result v2"
    else:
        status = _text(item.get("status")) if item.get("status") in DISPLAY_STATUSES else "pending"

    activities = [
        _time(event.get("time")), _time(state.get("last_event")),
        _time(worker.get("finished_at")), _time(worker.get("started_at")),
        _mtime(result_file), _mtime(event_file), _mtime(log_file),
    ]
    last_activity = max((value for value in activities if value is not None), default=None)
    if status == "running" and last_activity is not None:
        normalized_now = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
        if (normalized_now - last_activity.astimezone(normalized_now.tzinfo)).total_seconds() >= idle_seconds:
            status = "idle"
    return TaskSnapshot(
        task_id=task_id, title=_title(item, task_file, task_id), status=status,
        phase=phase, worker=_text(worker.get("worker_id")) or _text(state.get("worker")) or None,
        runtime=_text(worker.get("runtime")), model=_text(worker.get("model")) or None,
        worktree=worktree, task_file=task_file, result_file=result_file,
        log_file=log_file, candidate_commit=candidate,
        verification_summary=verification, last_activity=last_activity,
        message=message or _text(worker.get("message")) or _text(result.get("summary")),
    )


def snapshot_run(
    run_dir: str | Path,
    *,
    repo: str | Path | None = None,
    is_pid_alive: Callable[[int], bool] = pid_is_alive,
    has_commit: Callable[[str | Path, str], bool] = commit_exists,
    now: datetime | None = None,
    idle_seconds: float = 300,
) -> RunSnapshot:
    root = Path(run_dir).expanduser().absolute()
    manifest = _json_object(root / "manifest.json")
    run_state = _json_object(root / "state.json")
    worker_map = _workers(root / "workers.json")
    raw_tasks = manifest.get("tasks")
    tasks_by_id: dict[str, Mapping[str, Any]] = {}
    if isinstance(raw_tasks, list):
        for item in raw_tasks:
            if isinstance(item, Mapping) and isinstance(item.get("id"), str):
                tasks_by_id[item["id"]] = item
    state_tasks = run_state.get("tasks")
    if not isinstance(state_tasks, Mapping):
        state_tasks = {}
    for task_id in state_tasks:
        if isinstance(task_id, str):
            tasks_by_id.setdefault(task_id, {})
    for task_id in worker_map:
        tasks_by_id.setdefault(task_id, {})
    try:
        for child in root.iterdir():
            if child.is_dir() and (child / "RESULT.json").is_file():
                tasks_by_id.setdefault(child.name, {})
    except OSError:
        pass
    repo_path = Path(repo or manifest.get("repo") or root).expanduser().absolute()
    instant = now or datetime.now(timezone.utc)
    snapshots = tuple(
        _task_snapshot(
            task_id, item, root, repo_path,
            state_tasks.get(task_id, {}) if isinstance(state_tasks.get(task_id), Mapping) else {},
            worker_map.get(task_id, {}), alive=is_pid_alive, has_commit=has_commit,
            now=instant, idle_seconds=idle_seconds,
        )
        for task_id, item in tasks_by_id.items()
    )
    completed = sum(task.status == "completed" for task in snapshots)
    statuses = {task.status for task in snapshots}
    if snapshots and completed == len(snapshots):
        status = "completed"
    elif statuses & {"failed", "verification_failed", "delivery_blocked"}:
        status = "failed"
    elif "blocked" in statuses:
        status = "blocked"
    elif statuses & {"running", "idle", "starting"}:
        status = "running"
    elif "interrupted" in statuses:
        status = "interrupted"
    elif "prepared" in statuses:
        status = "prepared"
    else:
        status = "pending"
    return RunSnapshot(
        run_id=_text(manifest.get("run_id")) or _text(run_state.get("run_id")) or root.name,
        path=root, status=status, completed=completed, total=len(snapshots), tasks=snapshots,
    )


def snapshot_project(project: str | Path, **kwargs: Any) -> ProjectSnapshot:
    path = Path(project).expanduser().absolute()
    return ProjectSnapshot(
        name=path.name, path=path,
        runs=tuple(snapshot_run(run, repo=path, **kwargs) for run in discover_runs(path)),
    )


def build_snapshot(
    roots: Iterable[str | Path] | None = None,
    *,
    projects: Iterable[str | Path] | None = None,
    now: datetime | None = None,
    **kwargs: Any,
) -> FactorySnapshot:
    """Aggregate all discovered (or explicitly supplied) projects."""
    instant = now or datetime.now(timezone.utc)
    paths = tuple(projects) if projects is not None else discover_projects(roots)
    return FactorySnapshot(
        generated_at=instant,
        projects=tuple(snapshot_project(path, now=instant, **kwargs) for path in paths),
    )


aggregate_snapshot = build_snapshot
load_snapshot = build_snapshot

from __future__ import annotations

import json
import os
from dataclasses import FrozenInstanceError
from datetime import datetime, timezone
from pathlib import Path

import pytest

from ai_code_factory.monitor import (
    TaskSnapshot,
    discover_projects,
    read_events,
    pid_is_alive,
    snapshot_run,
    tail_log,
)


def _run(tmp_path: Path) -> tuple[Path, Path]:
    repo = tmp_path / "repo"
    run = repo / ".ai-code-factory" / "runs" / "run-1"
    task = run / "task"
    task.mkdir(parents=True)
    manifest = {
        "run_id": "run-1",
        "repo": str(repo),
        "tasks": [{
            "id": "task", "title": "Do work", "worktree": str(tmp_path / "worktree"),
            "task_file": str(task / "TASK.md"), "result_file": str(task / "RESULT.json"),
        }],
    }
    (run / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return repo, run


def test_models_are_frozen() -> None:
    value = TaskSnapshot(
        "t", "T", "pending", "", None, "", None, None, None, None, None,
        "", "", None, "",
    )
    with pytest.raises(FrozenInstanceError):
        value.status = "running"  # type: ignore[misc]


def test_result_and_commit_override_stale_pid(tmp_path: Path) -> None:
    _, run = _run(tmp_path)
    task = run / "task"
    (run / "state.json").write_text(json.dumps({
        "tasks": {"task": {"status": "running", "pid": 123, "worker": "w"}},
    }))
    (task / "RESULT.json").write_text(json.dumps({
        "schema_version": 2, "task_id": "task", "status": "completed",
        "candidate_commit": "abc", "summary": "done",
        "verification": [{"command": "pytest", "exit_code": 0, "summary": "1 passed"}],
    }))
    snapshot = snapshot_run(
        run, is_pid_alive=lambda _pid: True, has_commit=lambda _repo, sha: sha == "abc"
    )
    assert snapshot.status == "completed"
    assert snapshot.tasks[0].status == "completed"
    assert snapshot.tasks[0].verification_summary == "1 passed"


def test_bad_result_json_and_dead_running_process_are_tolerated(tmp_path: Path) -> None:
    _, run = _run(tmp_path)
    (run / "task" / "RESULT.json").write_text("{")
    (run / "workers.json").write_text(json.dumps({"workers": [{
        "worker_id": "w", "task_id": "task", "runtime": "codex",
        "status": "running", "pid": 123, "log_file": str(run / "logs" / "w.log"),
    }]}))
    assert snapshot_run(run, is_pid_alive=lambda _pid: False).tasks[0].status == "interrupted"


def test_completed_result_requires_available_commit(tmp_path: Path) -> None:
    _, run = _run(tmp_path)
    (run / "task" / "RESULT.json").write_text(json.dumps({
        "schema_version": 2, "task_id": "task", "status": "completed",
        "candidate_commit": "missing",
    }))
    assert snapshot_run(run, has_commit=lambda *_args: False).tasks[0].status == "delivery_blocked"


def test_events_ignore_invalid_and_partial_trailing_lines(tmp_path: Path) -> None:
    path = tmp_path / "EVENTS.jsonl"
    good = {"schema_version": 1, "time": "2026-07-23T12:30:00Z",
            "phase": "verifying", "message": "pytest"}
    path.write_bytes((json.dumps(good) + "\nnot json\n{\"schema_version\":1").encode())
    assert read_events(path) == (good,)


def test_log_tail_is_line_and_byte_bounded(tmp_path: Path) -> None:
    path = tmp_path / "worker.log"
    path.write_text("".join(f"line-{index:03d}\n" for index in range(200)))
    value = tail_log(path, lines=3, max_bytes=40)
    assert value.splitlines() == ["line-197", "line-198", "line-199"]
    assert len(value.encode()) <= 40


def test_discovery_only_checks_direct_children(tmp_path: Path) -> None:
    direct = tmp_path / "direct"
    (direct / ".ai-code-factory" / "runs").mkdir(parents=True)
    (tmp_path / "group" / "nested" / ".ai-code-factory" / "runs").mkdir(parents=True)
    assert discover_projects([tmp_path]) == (direct,)


def test_live_worker_and_event_supply_activity(tmp_path: Path) -> None:
    _, run = _run(tmp_path)
    event = {"schema_version": 1, "time": "2026-07-23T12:30:00Z",
             "phase": "implementing", "message": "editing"}
    (run / "task" / "EVENTS.jsonl").write_text(json.dumps(event) + "\n")
    (run / "workers.json").write_text(json.dumps({"workers": [{
        "worker_id": "w", "task_id": "task", "runtime": "codex",
        "status": "running", "pid": 12,
    }]}))
    task = snapshot_run(
        run, is_pid_alive=lambda _pid: True,
        now=datetime(2026, 7, 23, 12, 31, tzinfo=timezone.utc),
    ).tasks[0]
    assert (task.status, task.phase, task.message) == ("running", "implementing", "editing")


def test_monitor_pid_permission_error_needs_proc_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(os, "kill", lambda *_args: (_ for _ in ()).throw(PermissionError()))
    assert not pid_is_alive(999_999_999)

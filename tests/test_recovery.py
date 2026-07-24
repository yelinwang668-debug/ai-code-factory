from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from ai_code_factory.recovery import (
    RunState,
    TaskState,
    derive_run_status,
    load_run_state,
    reconcile_run,
    save_run_state,
)
from ai_code_factory.recovery import pid_is_alive


def test_atomic_round_trip_and_derived_status(tmp_path: Path) -> None:
    state = RunState(
        "run-1",
        "/tmp/plan.json",
        "abc",
        tasks={
            "a": TaskState(status="completed", launch_base="base-a"),
            "b": TaskState(status="running", pid=4),
        },
    )
    target = save_run_state(tmp_path, state)
    assert target == tmp_path / "state.json"
    assert load_run_state(tmp_path).status == "running"
    assert load_run_state(tmp_path).tasks["a"].launch_base == "base-a"
    assert not list(tmp_path.glob(".*.tmp"))
    assert derive_run_status({"a": {"status": "failed"}, "b": {"status": "pending"}}) == "failed"


def test_load_rejects_invalid_schema_and_task_state(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    path.write_text('{"schema_version": 2}', encoding="utf-8")
    with pytest.raises(ValueError, match="schema_version"):
        load_run_state(path)
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "run_id": "r",
                "plan_file": "p",
                "base_commit": "b",
                "tasks": {"a": {"status": "unknown"}},
            }
        )
    )
    with pytest.raises(ValueError, match="task status"):
        load_run_state(path)


def test_reconcile_uses_result_pid_and_commit_evidence(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    (repo / "file").write_text("x")
    subprocess.run(["git", "-C", str(repo), "add", "file"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "base"], check=True)
    commit = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()

    for task_id, result in {
        "done": {"status": "completed", "candidate_commit": commit},
        "bad-commit": {"status": "completed", "candidate_commit": "missing"},
        "blocked": {"status": "blocked"},
    }.items():
        directory = tmp_path / task_id
        directory.mkdir()
        (directory / "RESULT.json").write_text(json.dumps(result))
    state = RunState(
        "r",
        "plan.json",
        commit,
        tasks={
            "done": TaskState(status="running", pid=1),
            "bad-commit": TaskState(status="running", pid=2),
            "blocked": TaskState(status="running", pid=3),
            "alive": TaskState(status="running", pid=4),
            "dead": TaskState(status="running", pid=5),
        },
    )
    restart = reconcile_run(state, tmp_path, repo, is_pid_alive=lambda pid: pid == 4)
    assert restart == ["bad-commit", "dead"]
    assert state.tasks["done"].status == "completed"
    assert state.tasks["blocked"].status == "blocked"
    assert state.tasks["alive"].status == "running"
    assert state.tasks["dead"].status == "interrupted"


def test_reconcile_never_launches_and_restarts_pending(tmp_path: Path) -> None:
    state = RunState("r", "p", "b", tasks={"next": TaskState()})
    assert reconcile_run(state, tmp_path, tmp_path) == ["next"]
    assert state.tasks["next"].status == "interrupted"


def test_pid_permission_error_needs_proc_evidence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "kill", lambda *_args: (_ for _ in ()).throw(PermissionError()))
    assert not pid_is_alive(999_999_999)

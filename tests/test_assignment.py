from __future__ import annotations

import pytest

from ai_code_factory.assignment import assign_tasks, match_worker


def test_prefers_full_capability_match_then_stable_fallback() -> None:
    workers = [
        {"name": "first", "capabilities": ["python"]},
        {"name": "full", "capabilities": ["python", "backend"]},
        {"name": "last", "capabilities": []},
    ]
    tasks = [
        {"id": "api", "capabilities": ["python", "backend"]},
        {"id": "rust", "capabilities": ["rust"]},
    ]
    assert assign_tasks(tasks, workers) == {"api": "full", "rust": "first"}


def test_only_idle_workers_and_worker_used_once() -> None:
    workers = [
        {"name": "busy", "status": "running", "capabilities": ["python"]},
        {"name": "idle", "status": "idle", "capabilities": []},
    ]
    assert assign_tasks([{"id": "a"}, {"id": "b"}], workers) == {"a": "idle"}


def test_explicit_assignment_precedes_matching_and_is_validated() -> None:
    workers = [
        {"name": "one", "capabilities": ["python"]},
        {"name": "two", "capabilities": []},
    ]
    tasks = [{"id": "a", "capabilities": ["python"]}, {"id": "b"}]
    assert assign_tasks(tasks, workers, {"b": "one"}) == {"b": "one", "a": "two"}
    with pytest.raises(ValueError, match="unknown worker"):
        assign_tasks(tasks, workers, {"a": "missing"})
    with pytest.raises(ValueError, match="not idle"):
        match_worker(tasks[0], [{"name": "one", "status": "running"}], explicit="one")

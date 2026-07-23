"""Deterministic capability-based task assignment."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any


def _field(value: Any, name: str, default: Any = None) -> Any:
    return value.get(name, default) if isinstance(value, Mapping) else getattr(value, name, default)


def _task_id(task: Any) -> str:
    value = _field(task, "id", _field(task, "task_id"))
    if not isinstance(value, str) or not value:
        raise ValueError("task id is required")
    return value


def _worker_name(worker: Any) -> str:
    value = _field(worker, "name", _field(worker, "worker_id"))
    if not isinstance(value, str) or not value:
        raise ValueError("worker name is required")
    return value


def _capabilities(value: Any) -> set[str]:
    raw = _field(value, "capabilities", ())
    if not isinstance(raw, (list, tuple, set, frozenset)) or not all(
        isinstance(item, str) for item in raw
    ):
        raise ValueError("capabilities must be a string array")
    return set(raw)


def _idle(worker: Any) -> bool:
    status = _field(worker, "status", "idle")
    return status in {None, "idle", "available", "pending"}


def assign_tasks(
    tasks: Iterable[Any],
    workers: Iterable[Any],
    explicit: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Assign each possible task to one idle worker, preserving input order.

    Explicit assignments take precedence and are validated before automatic
    matching.  Automatic matching chooses the first worker satisfying every
    requested capability, or otherwise the first idle worker.
    """
    task_list = list(tasks)
    worker_list = list(workers)
    explicit = dict(explicit or {})
    task_ids = [_task_id(task) for task in task_list]
    if len(set(task_ids)) != len(task_ids):
        raise ValueError("duplicate task id")
    by_name: dict[str, Any] = {}
    for worker in worker_list:
        name = _worker_name(worker)
        if name in by_name:
            raise ValueError(f"duplicate worker name: {name}")
        by_name[name] = worker
    unknown_tasks = set(explicit) - set(task_ids)
    if unknown_tasks:
        raise ValueError(f"unknown task in explicit assignment: {sorted(unknown_tasks)[0]}")

    available = [_worker_name(worker) for worker in worker_list if _idle(worker)]
    assignments: dict[str, str] = {}
    for task_id in task_ids:
        if task_id not in explicit:
            continue
        name = explicit[task_id]
        if name not in by_name:
            raise ValueError(f"unknown worker: {name}")
        if name not in available:
            raise ValueError(f"worker is not idle: {name}")
        assignments[task_id] = name
        available.remove(name)

    for task, task_id in zip(task_list, task_ids):
        if task_id in assignments or not available:
            continue
        required = _capabilities(task)
        name = next(
            (
                candidate
                for candidate in available
                if required <= _capabilities(by_name[candidate])
            ),
            available[0],
        )
        assignments[task_id] = name
        available.remove(name)
    return assignments


def match_worker(
    task: Any,
    workers: Iterable[Any],
    *,
    explicit: str | None = None,
) -> str | None:
    mapping = assign_tasks(
        [task],
        workers,
        {_task_id(task): explicit} if explicit is not None else None,
    )
    return mapping.get(_task_id(task))


match_tasks = assign_tasks


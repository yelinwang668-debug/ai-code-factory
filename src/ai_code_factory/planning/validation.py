"""Strict validation, dependency ordering, and path conflict checks."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
import posixpath
from pathlib import PurePosixPath
import re
from typing import Any

from .models import Plan, Task


class PlanValidationError(ValueError):
    """Raised when a plan or task violates the canonical contract."""


ValidationError = PlanValidationError

_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")
_TASK_FIELDS = {
    "schema_version",
    "id",
    "title",
    "instructions",
    "context",
    "write_paths",
    "read_only_paths",
    "depends_on",
    "capabilities",
    "acceptance",
    "verify",
}
_PLAN_FIELDS = {
    "schema_version",
    "plan_id",
    "request",
    "mode",
    "base_commit",
    "tasks",
    "created_at",
}
_LIST_FIELDS = (
    "context",
    "write_paths",
    "read_only_paths",
    "depends_on",
    "capabilities",
    "acceptance",
    "verify",
)


def _fail(message: str) -> None:
    raise PlanValidationError(message)


def _mapping(value: object, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        _fail(f"{label} must be a JSON object")
    if not all(isinstance(key, str) for key in value):
        _fail(f"{label} keys must be strings")
    return value


def _string(value: object, label: str, *, nonempty: bool = True) -> str:
    if not isinstance(value, str):
        _fail(f"{label} must be a string")
    if nonempty and not value.strip():
        _fail(f"{label} must not be empty")
    return value


def _strings(value: object, label: str) -> list[str]:
    if not isinstance(value, list):
        _fail(f"{label} must be a list")
    result: list[str] = []
    for index, item in enumerate(value):
        result.append(_string(item, f"{label}[{index}]"))
    if len(set(result)) != len(result):
        _fail(f"{label} must not contain duplicates")
    return result


def _unknown_fields(value: Mapping[str, Any], allowed: set[str], label: str) -> None:
    unknown = sorted(set(value) - allowed)
    if unknown:
        _fail(f"{label} contains unknown fields: {', '.join(unknown)}")


def _validate_path(path: str, label: str) -> None:
    _string(path, label)
    if "\\" in path:
        _fail(f"{label} must use forward slashes")
    without_trailing_slash = path.rstrip("/")
    if (
        not without_trailing_slash
        or without_trailing_slash == "."
        or posixpath.normpath(without_trailing_slash) != without_trailing_slash
    ):
        _fail(f"{label} must be a normalized relative path")
    pure = PurePosixPath(path)
    if pure.is_absolute() or any(part in (".", "..") for part in pure.parts):
        _fail(f"{label} must be a normalized relative path")


def validate_task(task: Task) -> Task:
    if type(task.schema_version) is not int or task.schema_version != 2:
        _fail("task.schema_version must be 2")
    _string(task.id, "task.id")
    if not _ID_PATTERN.fullmatch(task.id):
        _fail("task.id may contain only letters, digits, dot, underscore, and hyphen")
    _string(task.title, f"task {task.id!r}.title")
    _string(task.instructions, f"task {task.id!r}.instructions")
    for field_name in _LIST_FIELDS:
        values = _strings(getattr(task, field_name), f"task {task.id!r}.{field_name}")
        if field_name in ("write_paths", "read_only_paths"):
            for index, path in enumerate(values):
                _validate_path(path, f"task {task.id!r}.{field_name}[{index}]")
    if task.id in task.depends_on:
        _fail(f"task {task.id!r} cannot depend on itself")
    return task


def task_from_dict(value: dict[str, Any]) -> Task:
    data = _mapping(value, "task")
    _unknown_fields(data, _TASK_FIELDS, "task")
    version = data.get("schema_version", 1)
    if type(version) is not int or version not in (1, 2):
        _fail("task.schema_version must be 1 or 2")
    for required in ("id", "title", "instructions"):
        if required not in data:
            _fail(f"task is missing required field: {required}")
    kwargs: dict[str, Any] = {
        "id": _string(data["id"], "task.id"),
        "title": _string(data["title"], "task.title"),
        "instructions": _string(data["instructions"], "task.instructions"),
        "schema_version": 2,
    }
    for field_name in _LIST_FIELDS:
        kwargs[field_name] = _strings(data.get(field_name, []), f"task.{field_name}")
    return validate_task(Task(**kwargs))


def validate_dependencies(tasks: Iterable[Task]) -> None:
    task_list = list(tasks)
    ids = [task.id for task in task_list]
    if len(ids) != len(set(ids)):
        duplicates = sorted({task_id for task_id in ids if ids.count(task_id) > 1})
        _fail(f"task ids must be unique: {', '.join(duplicates)}")
    known = set(ids)
    for task in task_list:
        missing = [dependency for dependency in task.depends_on if dependency not in known]
        if missing:
            _fail(
                f"task {task.id!r} has unknown dependencies: {', '.join(missing)}"
            )
    topological_sort(task_list)


def topological_sort(tasks: Iterable[Task]) -> list[Task]:
    """Return a stable topological order, preserving input order among peers."""

    task_list = list(tasks)
    by_id = {task.id: task for task in task_list}
    if len(by_id) != len(task_list):
        _fail("task ids must be unique")
    order = {task.id: index for index, task in enumerate(task_list)}
    indegree = {task.id: 0 for task in task_list}
    children = {task.id: [] for task in task_list}
    for task in task_list:
        for dependency in task.depends_on:
            if dependency not in by_id:
                _fail(f"task {task.id!r} has unknown dependency: {dependency}")
            indegree[task.id] += 1
            children[dependency].append(task.id)

    ready = [task.id for task in task_list if indegree[task.id] == 0]
    result: list[Task] = []
    while ready:
        task_id = ready.pop(0)
        result.append(by_id[task_id])
        newly_ready: list[str] = []
        for child in children[task_id]:
            indegree[child] -= 1
            if indegree[child] == 0:
                newly_ready.append(child)
        ready.extend(newly_ready)
        ready.sort(key=order.__getitem__)
    if len(result) != len(task_list):
        cyclic = [task_id for task_id in by_id if indegree[task_id] > 0]
        _fail(f"task dependencies contain a cycle involving: {', '.join(cyclic)}")
    return result


def stable_topological_sort(tasks: Iterable[Task]) -> list[Task]:
    return topological_sort(tasks)


def _path_parts(path: str) -> tuple[str, ...]:
    normalized = path.rstrip("/")
    return PurePosixPath(normalized).parts


def paths_overlap(first: str, second: str) -> bool:
    """Whether normalized relative paths are equal or ancestor/descendant."""

    _validate_path(first, "first path")
    _validate_path(second, "second path")
    first_parts = _path_parts(first)
    second_parts = _path_parts(second)
    shortest = min(len(first_parts), len(second_parts))
    return first_parts[:shortest] == second_parts[:shortest]


def find_write_conflicts(tasks: Iterable[Task]) -> list[tuple[str, str, str, str]]:
    """Return deterministic ``(task, path, task, path)`` conflict records."""

    task_list = list(tasks)
    conflicts: list[tuple[str, str, str, str]] = []
    for left_index, left in enumerate(task_list):
        for right in task_list[left_index + 1 :]:
            for left_path in left.write_paths:
                for right_path in right.write_paths:
                    if paths_overlap(left_path, right_path):
                        conflicts.append((left.id, left_path, right.id, right_path))
    return conflicts


def validate_write_conflicts(tasks: Iterable[Task]) -> None:
    conflicts = find_write_conflicts(tasks)
    if conflicts:
        left_id, left_path, right_id, right_path = conflicts[0]
        _fail(
            f"write path conflict: task {left_id!r} path {left_path!r} overlaps "
            f"task {right_id!r} path {right_path!r}"
        )


def validate_plan(plan: Plan) -> Plan:
    if type(plan.schema_version) is not int or plan.schema_version != 1:
        _fail("plan.schema_version must be 1")
    _string(plan.plan_id, "plan.plan_id")
    if not _ID_PATTERN.fullmatch(plan.plan_id):
        _fail("plan.plan_id may contain only letters, digits, dot, underscore, and hyphen")
    _string(plan.request, "plan.request")
    if plan.mode not in ("fast", "parallel"):
        _fail("plan.mode must be 'fast' or 'parallel'")
    _string(plan.base_commit, "plan.base_commit")
    _string(plan.created_at, "plan.created_at")
    try:
        parsed = datetime.fromisoformat(plan.created_at.replace("Z", "+00:00"))
    except ValueError:
        _fail("plan.created_at must be an ISO-8601 timestamp")
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        _fail("plan.created_at must be a UTC timestamp")
    if not isinstance(plan.tasks, list):
        _fail("plan.tasks must be a list")
    for task in plan.tasks:
        if not isinstance(task, Task):
            _fail("plan.tasks must contain Task objects")
        validate_task(task)
    if plan.mode == "fast" and len(plan.tasks) != 1:
        _fail("fast plan must contain exactly one task")
    if plan.mode == "parallel" and len(plan.tasks) < 2:
        _fail("parallel plan must contain at least two tasks")
    validate_dependencies(plan.tasks)
    validate_write_conflicts(plan.tasks)
    return plan


def plan_from_dict(value: dict[str, Any]) -> Plan:
    data = _mapping(value, "plan")
    _unknown_fields(data, _PLAN_FIELDS, "plan")
    required = _PLAN_FIELDS
    missing = sorted(required - set(data))
    if missing:
        _fail(f"plan is missing required fields: {', '.join(missing)}")
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        _fail("plan.schema_version must be 1")
    if not isinstance(data["tasks"], list):
        _fail("plan.tasks must be a list")
    tasks = [task_from_dict(item) for item in data["tasks"]]
    plan = Plan(
        schema_version=1,
        plan_id=_string(data["plan_id"], "plan.plan_id"),
        request=_string(data["request"], "plan.request"),
        mode=data["mode"],
        base_commit=_string(data["base_commit"], "plan.base_commit"),
        tasks=tasks,
        created_at=_string(data["created_at"], "plan.created_at"),
    )
    return validate_plan(plan)

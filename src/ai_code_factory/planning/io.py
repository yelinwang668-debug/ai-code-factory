"""UTF-8 JSON persistence for canonical plans and tasks."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import Plan, Task
from .validation import PlanValidationError, plan_from_dict, validate_plan, validate_task


def _read_json(path: str | Path) -> Any:
    source = Path(path)
    try:
        with source.open("r", encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise PlanValidationError(f"cannot read JSON from {source}: {exc}") from exc


def read_plan(path: str | Path) -> Plan:
    return plan_from_dict(_read_json(path))


def write_plan(plan: Plan, path: str | Path) -> None:
    validate_plan(plan)
    destination = Path(path)
    with destination.open("w", encoding="utf-8") as stream:
        json.dump(plan.to_dict(), stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def load_plan(path: str | Path) -> Plan:
    return read_plan(path)


def save_plan(plan: Plan, path: str | Path) -> None:
    write_plan(plan, path)


def read_tasks(path: str | Path) -> list[Task]:
    value = _read_json(path)
    if not isinstance(value, list):
        raise PlanValidationError("task file must contain a JSON array")
    return [Task.from_dict(item) for item in value]


def write_tasks(tasks: list[Task], path: str | Path) -> None:
    for task in tasks:
        validate_task(task)
    destination = Path(path)
    with destination.open("w", encoding="utf-8") as stream:
        json.dump([task.to_dict() for task in tasks], stream, ensure_ascii=False, indent=2)
        stream.write("\n")

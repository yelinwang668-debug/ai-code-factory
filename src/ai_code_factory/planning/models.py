"""Canonical plan and task models for the deterministic planner."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal


PlanMode = Literal["fast", "parallel"]


@dataclass(frozen=True)
class Task:
    """A canonical Task v2.

    Defaults on the list fields also make construction from the smaller v0.2
    task shape convenient.
    """

    id: str
    title: str
    instructions: str
    context: list[str] = field(default_factory=list)
    write_paths: list[str] = field(default_factory=list)
    read_only_paths: list[str] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)
    capabilities: list[str] = field(default_factory=list)
    acceptance: list[str] = field(default_factory=list)
    verify: list[str] = field(default_factory=list)
    schema_version: int = 2

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "Task":
        from .validation import task_from_dict

        return task_from_dict(value)


@dataclass(frozen=True)
class Plan:
    """A canonical Plan v1."""

    plan_id: str
    request: str
    mode: PlanMode
    base_commit: str
    tasks: list[Task]
    created_at: str
    schema_version: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "plan_id": self.plan_id,
            "request": self.request,
            "mode": self.mode,
            "base_commit": self.base_commit,
            "tasks": [task.to_dict() for task in self.tasks],
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "Plan":
        from .validation import plan_from_dict

        return plan_from_dict(value)

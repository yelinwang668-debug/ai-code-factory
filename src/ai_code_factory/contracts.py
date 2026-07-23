"""Small shared contracts used across independently developed components."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal


WorkerStatus = Literal[
    "pending",
    "starting",
    "running",
    "completed",
    "failed",
    "timeout",
    "stopped",
    "interrupted",
]


@dataclass(frozen=True)
class WorkerSpec:
    name: str
    runtime: str
    host: str = "local"
    model: str | None = None
    command: tuple[str, ...] = ()
    capabilities: tuple[str, ...] = ()


@dataclass(frozen=True)
class TaskSpec:
    task_id: str
    worktree: Path
    task_file: Path
    result_file: Path


@dataclass
class WorkerRecord:
    worker_id: str
    task_id: str
    runtime: str
    worktree: str
    task_file: str
    result_file: str
    log_file: str
    status: WorkerStatus = "pending"
    pid: int | None = None
    started_at: str | None = None
    finished_at: str | None = None
    exit_code: int | None = None
    message: str = ""
    command: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "WorkerRecord":
        return cls(**value)

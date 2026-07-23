"""Immutable public state returned by the desktop monitor."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class TaskSnapshot:
    task_id: str
    title: str
    status: str
    phase: str
    worker: str | None
    runtime: str
    model: str | None
    worktree: Path | None
    task_file: Path | None
    result_file: Path | None
    log_file: Path | None
    candidate_commit: str
    verification_summary: str
    last_activity: datetime | None
    message: str


@dataclass(frozen=True)
class RunSnapshot:
    run_id: str
    path: Path
    status: str
    completed: int
    total: int
    tasks: tuple[TaskSnapshot, ...]


@dataclass(frozen=True)
class ProjectSnapshot:
    name: str
    path: Path
    runs: tuple[RunSnapshot, ...]


@dataclass(frozen=True)
class FactorySnapshot:
    generated_at: datetime
    projects: tuple[ProjectSnapshot, ...]

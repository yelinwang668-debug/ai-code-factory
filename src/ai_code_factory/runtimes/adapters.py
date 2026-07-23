"""Translate shared worker/task contracts into executable argument arrays."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from string import Formatter
from typing import Protocol

from ai_code_factory.contracts import TaskSpec, WorkerSpec


def _task_prompt(task_file: Path) -> str:
    return f"请完整读取并执行任务文档：{task_file}"


class RuntimeAdapter(Protocol):
    """Interface implemented by runtime-specific command builders."""

    def build_command(self, worker: WorkerSpec, task: TaskSpec) -> tuple[str, ...]:
        """Return an argv tuple suitable for subprocess without a shell."""


@dataclass(frozen=True)
class CodexAdapter:
    executable: str = "codex"

    def build_command(self, worker: WorkerSpec, task: TaskSpec) -> tuple[str, ...]:
        command = [
            self.executable,
            "exec",
            "--sandbox",
            "workspace-write",
            "-C",
            str(task.worktree),
            "--add-dir",
            str(task.result_file.parent),
        ]
        if worker.model:
            command.extend(("--model", worker.model))
        command.append(_task_prompt(task.task_file))
        return tuple(command)


@dataclass(frozen=True)
class ClaudeCodeAdapter:
    """Keep Claude Code's CLI details out of the shared execution layer."""

    executable: str = "claude"

    def build_command(self, worker: WorkerSpec, task: TaskSpec) -> tuple[str, ...]:
        command = [self.executable, "--print"]
        if worker.model:
            command.extend(("--model", worker.model))
        command.append(_task_prompt(task.task_file))
        return tuple(command)


@dataclass(frozen=True)
class GenericCommandAdapter:
    """Expand an explicitly templated command from ``WorkerSpec.command``."""

    allowed_placeholders = frozenset(
        {"worktree", "task_file", "result_file", "task_id", "model"}
    )

    def build_command(self, worker: WorkerSpec, task: TaskSpec) -> tuple[str, ...]:
        if not worker.command:
            raise ValueError("generic runtime requires a non-empty command")

        values = {
            "worktree": str(task.worktree),
            "task_file": str(task.task_file),
            "result_file": str(task.result_file),
            "task_id": task.task_id,
            "model": worker.model or "",
        }
        expanded: list[str] = []
        formatter = Formatter()
        for argument in worker.command:
            fields = {
                field_name
                for _, field_name, _, _ in formatter.parse(argument)
                if field_name is not None
            }
            unsupported = fields - self.allowed_placeholders
            if unsupported:
                names = ", ".join(sorted(unsupported))
                raise ValueError(f"unsupported generic command placeholder(s): {names}")
            expanded.append(argument.format_map(values))
        return tuple(expanded)


def adapter_for(runtime: str) -> RuntimeAdapter:
    """Resolve the built-in adapter for a configured runtime name."""

    normalized = runtime.strip().lower()
    if normalized == "codex":
        return CodexAdapter()
    if normalized in {"claude", "claude-code"}:
        return ClaudeCodeAdapter()
    if normalized in {"generic", "command"}:
        return GenericCommandAdapter()
    raise ValueError(f"unsupported runtime: {runtime}")

"""Translate shared worker/task contracts into executable argument arrays."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from string import Formatter
from typing import Protocol

from ai_code_factory.contracts import TaskSpec, WorkerSpec


def _task_prompt(task_file: Path) -> str:
    return f"请完整读取并执行任务文档：{task_file}"


def _linked_worktree_git_dirs(worktree: Path) -> tuple[Path, ...]:
    marker = worktree / ".git"
    if not marker.is_file():
        return ()
    prefix = "gitdir:"
    try:
        value = marker.read_text(encoding="utf-8").strip()
    except OSError:
        return ()
    if not value.lower().startswith(prefix):
        return ()
    git_dir = Path(value[len(prefix) :].strip())
    if not git_dir.is_absolute():
        git_dir = marker.parent / git_dir
    common_marker = git_dir / "commondir"
    try:
        common_value = common_marker.read_text(encoding="utf-8").strip()
    except OSError:
        return (git_dir.resolve(),)
    common_dir = Path(common_value)
    if not common_dir.is_absolute():
        common_dir = git_dir / common_dir
    resolved_git_dir = git_dir.resolve()
    resolved_common_dir = common_dir.resolve()
    if resolved_git_dir == resolved_common_dir:
        return (resolved_git_dir,)
    # Codex resolves the linked-worktree marker and otherwise mounts this
    # per-worktree directory read-only even when the common .git directory is
    # writable. Both paths are required for index.lock plus refs/objects.
    return (resolved_common_dir, resolved_git_dir)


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
        for git_dir in _linked_worktree_git_dirs(task.worktree):
            command.extend(("--add-dir", str(git_dir)))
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

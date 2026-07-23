"""Render canonical v0.3 tasks as self-contained worker prompts."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, runtime_checkable


_SECRET_KEY = re.compile(
    r"(?:^|_)(?:api_?key|access_?key|password|passwd|secret|token|private_?key)(?:$|_)",
    re.IGNORECASE,
)
_MISSING = object()


@runtime_checkable
class CanonicalTask(Protocol):
    """The attribute subset required from a planning Task model."""

    id: str
    title: str
    instructions: str
    context: Sequence[str]
    write_paths: Sequence[str]
    read_only_paths: Sequence[str]
    depends_on: Sequence[str]
    acceptance: Sequence[str]
    verify: Sequence[str]


class PromptTransformer(Protocol):
    """A runtime-specific canonical-task prompt renderer."""

    def transform(
        self,
        task: Mapping[str, Any] | CanonicalTask,
        result_path: str | Path | None = None,
    ) -> str:
        """Return prompt text without launching a runtime."""


@dataclass(frozen=True)
class _TaskView:
    task_id: str
    title: str
    instructions: str
    context: tuple[str, ...]
    write_paths: tuple[str, ...]
    read_only_paths: tuple[str, ...]
    depends_on: tuple[str, ...]
    acceptance: tuple[str, ...]
    verify: tuple[str, ...]
    result_path: Path


def _value(task: Mapping[str, Any] | CanonicalTask, *names: str) -> Any:
    for name in names:
        if isinstance(task, Mapping):
            value = task.get(name, _MISSING)
        else:
            value = getattr(task, name, _MISSING)
        if value is not _MISSING:
            return value
    return _MISSING


def _required_text(
    task: Mapping[str, Any] | CanonicalTask, label: str, *names: str
) -> str:
    value = _value(task, *names)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"canonical task requires non-empty {label}")
    return value.strip()


def _strings(
    task: Mapping[str, Any] | CanonicalTask, label: str, *names: str
) -> tuple[str, ...]:
    value = _value(task, *names)
    if value is _MISSING or value is None:
        return ()
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise ValueError(f"canonical task {label} must be a string sequence")
    if not all(isinstance(item, str) and item.strip() for item in value):
        raise ValueError(f"canonical task {label} must contain non-empty strings")
    return tuple(item.strip() for item in value)


def _reject_secret_fields(task: Mapping[str, Any] | CanonicalTask) -> None:
    if not isinstance(task, Mapping):
        return
    secret_fields = sorted(str(key) for key in task if _SECRET_KEY.search(str(key)))
    if secret_fields:
        names = ", ".join(secret_fields)
        raise ValueError(f"secret fields are forbidden in canonical tasks: {names}")


def _normalize(
    task: Mapping[str, Any] | CanonicalTask, result_path: str | Path | None
) -> _TaskView:
    if not isinstance(task, Mapping) and not hasattr(task, "id"):
        raise TypeError("task must be a mapping or planning Task model")
    _reject_secret_fields(task)

    resolved_result = result_path
    if resolved_result is None:
        value = _value(task, "result_path", "result_file")
        if value is not _MISSING:
            resolved_result = value
    if resolved_result is None:
        raise ValueError("an absolute RESULT path is required")
    path = Path(resolved_result)
    if not path.is_absolute():
        raise ValueError("RESULT path must be absolute")

    return _TaskView(
        task_id=_required_text(task, "id", "id", "task_id"),
        title=_required_text(task, "title", "title"),
        instructions=_required_text(task, "instructions", "instructions", "objective"),
        context=_strings(task, "context", "context"),
        write_paths=_strings(task, "write_paths", "write_paths"),
        read_only_paths=_strings(task, "read_only_paths", "read_only_paths"),
        depends_on=_strings(task, "depends_on", "depends_on", "dependencies"),
        acceptance=_strings(task, "acceptance", "acceptance"),
        verify=_strings(task, "verify", "verify", "verification"),
        result_path=path,
    )


def _bullets(items: Sequence[str], empty: str) -> str:
    return "\n".join(f"- {item}" for item in items) if items else f"- {empty}"


def _render(task: _TaskView, runtime_note: str) -> str:
    return f"""# Task: {task.title}

Task ID: `{task.task_id}`

## Goal

{task.instructions}

## Context

{_bullets(task.context, "None provided.")}

## Path boundaries

Writable paths:
{_bullets(task.write_paths, "None. Do not modify repository files.")}

Read-only paths:
{_bullets(task.read_only_paths, "None explicitly listed.")}

Do not modify files outside the writable paths. Reading other files for context is allowed unless prohibited by the environment.

## Dependencies

{_bullets(task.depends_on, "None.")}

## Acceptance criteria

{_bullets(task.acceptance, "Satisfy the goal and existing project contracts.")}

## Verification

{_bullets(task.verify, "Run the smallest relevant existing test or smoke check.")}

## Completion

{runtime_note}
Perform only this task. Run the listed verification where possible. Write the final Result v2 JSON to this exact absolute path:

`{task.result_path}`

The result must include `schema_version`, `task_id`, `status`, `summary`, `candidate_commit`, `changed_files`, `verification`, and `risks`. Use status `completed`, `failed`, or `blocked`. Never include secret values in output, prompts, logs, commits, or the result.
"""


@dataclass(frozen=True)
class GenericTransformer:
    """Render a runtime-neutral prompt."""

    def transform(
        self,
        task: Mapping[str, Any] | CanonicalTask,
        result_path: str | Path | None = None,
    ) -> str:
        return _render(_normalize(task, result_path), "")

    __call__ = transform


@dataclass(frozen=True)
class CodexTransformer:
    """Render a prompt with a small Codex-oriented instruction."""

    def transform(
        self,
        task: Mapping[str, Any] | CanonicalTask,
        result_path: str | Path | None = None,
    ) -> str:
        note = "Follow repository instruction files that apply to each changed file.\n"
        return _render(_normalize(task, result_path), note)

    __call__ = transform


@dataclass(frozen=True)
class ClaudeCodeTransformer:
    """Render a prompt with a small Claude Code-oriented instruction."""

    def transform(
        self,
        task: Mapping[str, Any] | CanonicalTask,
        result_path: str | Path | None = None,
    ) -> str:
        note = "Follow applicable repository guidance before editing files.\n"
        return _render(_normalize(task, result_path), note)

    __call__ = transform


def transformer_for(runtime: str) -> PromptTransformer:
    """Resolve a built-in transformer without inspecting or invoking a CLI."""

    if not isinstance(runtime, str):
        raise TypeError("runtime must be a string")
    normalized = runtime.strip().lower()
    if normalized == "codex":
        return CodexTransformer()
    if normalized in {"claude", "claude-code"}:
        return ClaudeCodeTransformer()
    if normalized in {"generic", "command"}:
        return GenericTransformer()
    raise ValueError(f"unsupported runtime transformer: {runtime}")

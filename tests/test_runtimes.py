from pathlib import Path

import pytest

from ai_code_factory.contracts import TaskSpec, WorkerSpec
from ai_code_factory.runtimes import (
    ClaudeCodeAdapter,
    CodexAdapter,
    GenericCommandAdapter,
    adapter_for,
)


@pytest.fixture
def task(tmp_path: Path) -> TaskSpec:
    return TaskSpec(
        task_id="api",
        worktree=tmp_path / "work tree",
        task_file=tmp_path / "run" / "TASK.md",
        result_file=tmp_path / "run" / "RESULT.json",
    )


def test_codex_command_references_task_and_supports_model(task: TaskSpec) -> None:
    command = CodexAdapter().build_command(
        WorkerSpec(name="worker", runtime="codex", model="gpt-5"), task
    )
    assert command == (
        "codex",
        "exec",
        "--sandbox",
        "workspace-write",
        "-C",
        str(task.worktree),
        "--add-dir",
        str(task.result_file.parent),
        "--model",
        "gpt-5",
        f"请完整读取并执行任务文档：{task.task_file}",
    )


def test_codex_allows_linked_worktree_git_metadata(task: TaskSpec) -> None:
    common = task.worktree.parent / "repo" / ".git"
    git_dir = common / "worktrees" / "api"
    git_dir.mkdir(parents=True)
    (git_dir / "commondir").write_text("../..\n", encoding="utf-8")
    task.worktree.mkdir(parents=True)
    (task.worktree / ".git").write_text(f"gitdir: {git_dir}\n", encoding="utf-8")

    command = CodexAdapter().build_command(
        WorkerSpec(name="worker", runtime="codex"), task
    )

    assert command[-5:-1] == (
        "--add-dir",
        str(common.resolve()),
        "--add-dir",
        str(git_dir.resolve()),
    )


def test_claude_arguments_are_owned_by_adapter(task: TaskSpec) -> None:
    command = ClaudeCodeAdapter().build_command(
        WorkerSpec(name="worker", runtime="claude-code", model="sonnet"), task
    )
    assert command == (
        "claude",
        "--print",
        "--model",
        "sonnet",
        f"请完整读取并执行任务文档：{task.task_file}",
    )


def test_generic_command_expands_only_explicit_placeholders(task: TaskSpec) -> None:
    worker = WorkerSpec(
        name="worker",
        runtime="generic",
        model="local-model",
        command=(
            "agent",
            "--cwd={worktree}",
            "--task",
            "{task_file}",
            "--result={result_file}",
            "--id={task_id}",
            "--model={model}",
        ),
    )
    assert GenericCommandAdapter().build_command(worker, task) == (
        "agent",
        f"--cwd={task.worktree}",
        "--task",
        str(task.task_file),
        f"--result={task.result_file}",
        "--id=api",
        "--model=local-model",
    )


def test_generic_command_rejects_empty_and_unknown_placeholder(task: TaskSpec) -> None:
    with pytest.raises(ValueError, match="non-empty"):
        GenericCommandAdapter().build_command(
            WorkerSpec(name="worker", runtime="generic"), task
        )
    with pytest.raises(ValueError, match="unsupported"):
        GenericCommandAdapter().build_command(
            WorkerSpec(
                name="worker", runtime="generic", command=("tool", "{secret}")
            ),
            task,
        )


def test_adapter_lookup() -> None:
    assert isinstance(adapter_for("codex"), CodexAdapter)
    assert isinstance(adapter_for("claude-code"), ClaudeCodeAdapter)
    assert isinstance(adapter_for("generic"), GenericCommandAdapter)
    with pytest.raises(ValueError, match="unsupported runtime"):
        adapter_for("mystery")

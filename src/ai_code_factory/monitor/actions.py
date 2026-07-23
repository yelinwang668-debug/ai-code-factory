"""Safe actions exposed by the desktop monitor."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Callable, Protocol

from ai_code_factory.supervisor import Supervisor


class ResumeCallback(Protocol):
    def __call__(self, run_dir: Path, task_id: str | None = None) -> object: ...


class ControlDisabledError(PermissionError):
    """Raised when a mutating action is attempted in observation mode."""


def _default_supervisor(run_dir: Path) -> Supervisor:
    return Supervisor(run_dir, state_file=run_dir / "workers.json")


class MonitorActions:
    """Compose monitor buttons with existing process and recovery APIs."""

    def __init__(
        self,
        control: bool = False,
        *,
        supervisor_factory: Callable[[Path], Supervisor] = _default_supervisor,
        resume_callback: ResumeCallback | None = None,
        runner: Callable[..., object] = subprocess.run,
    ) -> None:
        self.control = control
        self._supervisor_factory = supervisor_factory
        self._resume_callback = resume_callback
        self._runner = runner

    def _require_control(self) -> None:
        if not self.control:
            raise ControlDisabledError(
                "monitor is read-only; restart with --control to change a run"
            )

    @staticmethod
    def _selection(
        selection: object, worker_id: str | None = None
    ) -> tuple[Path, str | None, str | None]:
        """Accept either explicit paths or the GUI's TaskSnapshot object."""
        task_file = getattr(selection, "task_file", None)
        result_file = getattr(selection, "result_file", None)
        evidence = task_file or result_file
        if evidence is not None:
            task_dir = Path(evidence).expanduser().resolve().parent
            return (
                task_dir.parent,
                worker_id or getattr(selection, "worker", None),
                getattr(selection, "task_id", None),
            )
        return Path(selection).expanduser().resolve(), worker_id, None  # type: ignore[arg-type]

    def stop(
        self,
        run_dir: str | Path | object,
        worker_id: str | None = None,
        *,
        grace_period: float = 5.0,
        kill: bool = True,
    ) -> object:
        self._require_control()
        selected_run, selected_worker, _task_id = self._selection(run_dir, worker_id)
        if not selected_worker:
            raise ValueError("selected task has no worker to stop")
        return self._supervisor_factory(selected_run).stop(
            selected_worker, grace_period=grace_period, kill=kill
        )

    def resume(
        self, run_dir: str | Path | object, task_id: str | None = None
    ) -> object:
        self._require_control()
        if self._resume_callback is None:
            raise RuntimeError("resume action is not configured")
        selected_run, _worker, selected_task = self._selection(run_dir)
        return self._resume_callback(selected_run, task_id or selected_task)

    def retry(
        self, run_dir: str | Path | object, task_id: str | None = None
    ) -> object:
        self._require_control()
        if self._resume_callback is None:
            raise RuntimeError("retry action is not configured")
        selected_run, _worker, selected_task = self._selection(run_dir)
        return self._resume_callback(selected_run, task_id or selected_task)

    def _open(self, path: str | Path) -> object:
        target = Path(path).expanduser().resolve()
        return self._runner(["xdg-open", str(target)], check=False, shell=False)

    def open_worktree(self, path: str | Path | object) -> object:
        target = getattr(path, "worktree", path)
        if target is None:
            raise ValueError("selected task has no worktree")
        return self._open(target)

    def open_log(self, path: str | Path | object) -> object:
        target = getattr(path, "log_file", path)
        if target is None:
            raise ValueError("selected task has no log file")
        return self._open(target)


__all__ = ["ControlDisabledError", "MonitorActions", "ResumeCallback"]

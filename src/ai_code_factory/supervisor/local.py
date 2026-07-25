"""Durable supervision for local worker processes.

This module deliberately accepts an already-built command.  Runtime adapters own
command construction; the supervisor only owns process lifetime and bookkeeping.
"""

from __future__ import annotations

import json
import os
import re
import signal
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import IO, Any, Iterable

from ai_code_factory.contracts import TaskSpec, WorkerRecord, WorkerSpec
from ai_code_factory.paths import ensure_state_dirs


_ACTIVE = {"starting", "running"}
_TERMINAL = {"completed", "failed", "timeout", "stopped", "interrupted"}


class ConcurrencyLimitError(RuntimeError):
    """Raised when starting a worker would exceed the configured limit."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return Path(f"/proc/{pid}/stat").is_file()
    # kill(pid, 0) also succeeds for zombies.  They no longer execute and
    # therefore must not occupy a concurrency slot after reconciliation.
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        if stat.rsplit(")", 1)[1].split()[0] == "Z":
            return False
    except (OSError, IndexError):
        pass
    return True


class Supervisor:
    """Supervise local subprocesses and persist their state.

    ``state_dir`` defaults to :func:`ai_code_factory.paths.ensure_state_dirs`.
    State is stored in ``runs/workers.json`` and combined stdout/stderr logs in
    ``logs``.  Commands are never restarted automatically.
    """

    def __init__(
        self,
        state_dir: str | Path | None = None,
        *,
        max_concurrency: int = 1,
        state_file: str | Path | None = None,
        persistent: bool = False,
    ) -> None:
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be at least 1")
        root = Path(state_dir).resolve() if state_dir is not None else ensure_state_dirs()
        self.root = root
        self.logs_dir = root / "logs"
        self.runs_dir = root / "runs"
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = (
            Path(state_file).resolve()
            if state_file is not None
            else self.runs_dir / "workers.json"
        )
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.max_concurrency = max_concurrency
        self.persistent = persistent
        self._lock = threading.RLock()
        self._records: dict[str, WorkerRecord] = {}
        self._processes: dict[str, subprocess.Popen[bytes]] = {}
        self._logs: dict[str, IO[bytes]] = {}
        self._timeouts: dict[str, float | None] = {}
        self._load()
        self.reconcile()

    def _load(self) -> None:
        if not self.state_file.exists():
            return
        with self.state_file.open(encoding="utf-8") as stream:
            value = json.load(stream)
        raw_records: Iterable[dict[str, Any]]
        if isinstance(value, list):  # Accept the simple v0.2 development format.
            raw_records = value
            timeout_values: dict[str, Any] = {}
        else:
            raw_records = value.get("workers", value.get("records", []))
            timeout_values = value.get("timeouts", {})
        self._records = {
            item["worker_id"]: WorkerRecord.from_dict(item) for item in raw_records
        }
        self._timeouts = {
            worker_id: float(seconds) if seconds is not None else None
            for worker_id, seconds in timeout_values.items()
        }

    def _save(self) -> None:
        payload = {
            "version": 1,
            "workers": [
                record.to_dict()
                for record in sorted(
                    self._records.values(), key=lambda item: item.worker_id
                )
            ],
            "timeouts": self._timeouts,
        }
        temporary = self.state_file.with_name(
            f".{self.state_file.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
        )
        try:
            with temporary.open("w", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.state_file)
            try:
                directory_fd = os.open(self.state_file.parent, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
            except OSError:
                pass
        finally:
            temporary.unlink(missing_ok=True)

    @property
    def records(self) -> list[WorkerRecord]:
        """Return a snapshot of all known worker records."""
        with self._lock:
            return [
                WorkerRecord.from_dict(record.to_dict())
                for record in self._records.values()
            ]

    def get(self, worker_id: str) -> WorkerRecord | None:
        """Return a snapshot of one worker record."""
        with self._lock:
            record = self._records.get(worker_id)
            return None if record is None else WorkerRecord.from_dict(record.to_dict())

    def start(
        self,
        worker: WorkerSpec,
        task: TaskSpec,
        *,
        timeout: float | None = None,
    ) -> WorkerRecord:
        """Start one worker in a new process session.

        ``worker.command`` must already contain the complete argv.  ``timeout``
        is expressed in seconds and is enforced by :meth:`reap` or :meth:`wait`.
        """
        if not worker.command:
            raise ValueError("worker.command must not be empty")
        if timeout is not None and timeout <= 0:
            raise ValueError("timeout must be positive")
        with self._lock:
            self.reap()
            existing = self._records.get(worker.name)
            if existing is not None and existing.status in _ACTIVE:
                raise ValueError(f"worker {worker.name!r} is already running")
            if sum(record.status in _ACTIVE for record in self._records.values()) >= (
                self.max_concurrency
            ):
                raise ConcurrencyLimitError(
                    f"worker concurrency limit ({self.max_concurrency}) reached"
                )
            log_file = self.logs_dir / f"{worker.name}.log"
            record = WorkerRecord(
                worker_id=worker.name,
                task_id=task.task_id,
                runtime=worker.runtime,
                worktree=str(task.worktree),
                task_file=str(task.task_file),
                result_file=str(task.result_file),
                log_file=str(log_file),
                status="starting",
                started_at=_now(),
                command=list(worker.command),
            )
            self._records[worker.name] = record
            self._timeouts[worker.name] = timeout
            self._save()

            if self.persistent and self._systemd_available():
                try:
                    pid = self._start_systemd(worker, task, log_file)
                except BaseException as error:
                    record.status = "failed"
                    record.finished_at = _now()
                    record.message = f"failed to start persistent worker: {error}"
                    self._save()
                    raise
                record.pid = pid
                record.status = "running"
                record.message = "running under a systemd transient unit"
                self._save()
                return WorkerRecord.from_dict(record.to_dict())

            log_stream = log_file.open("ab", buffering=0)
            try:
                process = subprocess.Popen(
                    worker.command,
                    cwd=task.worktree,
                    stdout=log_stream,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            except BaseException as error:
                log_stream.close()
                record.status = "failed"
                record.finished_at = _now()
                record.message = f"failed to start: {error}"
                self._save()
                raise
            record.pid = process.pid
            record.status = "running"
            self._processes[worker.name] = process
            self._logs[worker.name] = log_stream
            self._save()
            return WorkerRecord.from_dict(record.to_dict())

    @staticmethod
    def _systemd_available() -> bool:
        if not shutil.which("systemd-run"):
            return False
        result = subprocess.run(
            ["systemctl", "--user", "show-environment"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return result.returncode == 0

    def _start_systemd(
        self,
        worker: WorkerSpec,
        task: TaskSpec,
        log_file: Path,
    ) -> int:
        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "-", worker.name).strip("-") or "worker"
        unit = f"aicf-worker-{safe_name}-{uuid.uuid4().hex[:8]}"
        command = [
            "systemd-run",
            "--user",
            f"--unit={unit}",
            "--collect",
            f"--setenv=PATH={os.environ.get('PATH', os.defpath)}",
            f"--property=WorkingDirectory={task.worktree}",
            f"--property=StandardOutput=append:{log_file}",
            f"--property=StandardError=append:{log_file}",
            "--",
            *worker.command,
        ]
        started = subprocess.run(command, text=True, capture_output=True, check=False)
        if started.returncode:
            raise RuntimeError(started.stderr.strip() or started.stdout.strip())
        pid = 0
        for _ in range(20):
            shown = subprocess.run(
                [
                    "systemctl",
                    "--user",
                    "show",
                    f"{unit}.service",
                    "-p",
                    "MainPID",
                    "--value",
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            if shown.returncode == 0 and shown.stdout.strip().isdigit():
                pid = int(shown.stdout.strip())
                if pid > 0:
                    return pid
            time.sleep(0.05)
        raise RuntimeError(f"systemd unit {unit}.service did not expose a MainPID")

    launch = start

    def _finish(
        self, worker_id: str, status: str, exit_code: int | None, message: str = ""
    ) -> None:
        record = self._records[worker_id]
        record.status = status  # type: ignore[assignment]
        record.exit_code = exit_code
        record.finished_at = _now()
        record.message = message
        self._processes.pop(worker_id, None)
        log_stream = self._logs.pop(worker_id, None)
        if log_stream is not None:
            log_stream.close()

    def _timed_out(self, worker_id: str, now: datetime) -> bool:
        timeout = self._timeouts.get(worker_id)
        record = self._records[worker_id]
        if timeout is None or record.started_at is None:
            return False
        started = datetime.fromisoformat(record.started_at)
        return (now - started).total_seconds() >= timeout

    def reap(self) -> list[WorkerRecord]:
        """Collect exits and enforce timeouts without blocking."""
        changed: list[str] = []
        with self._lock:
            now = datetime.now(timezone.utc)
            for worker_id, process in list(self._processes.items()):
                exit_code = process.poll()
                if exit_code is not None:
                    self._finish(
                        worker_id,
                        "completed" if exit_code == 0 else "failed",
                        exit_code,
                        f"process exited with code {exit_code}",
                    )
                    changed.append(worker_id)
                elif self._timed_out(worker_id, now):
                    exit_code = self._terminate(
                        worker_id, grace_period=1.0, kill=True
                    )
                    self._finish(
                        worker_id,
                        "timeout",
                        exit_code,
                        "process exceeded its timeout",
                    )
                    changed.append(worker_id)
            # A freshly-created Supervisor cannot call waitpid for processes
            # launched by its predecessor.  It can still enforce their timeout
            # and notice when their PID disappears.
            for worker_id, record in list(self._records.items()):
                if worker_id in self._processes or record.status not in _ACTIVE:
                    continue
                if self._timed_out(worker_id, now):
                    exit_code = self._terminate(
                        worker_id, grace_period=1.0, kill=True
                    )
                    self._finish(
                        worker_id,
                        "timeout",
                        exit_code,
                        "process exceeded its timeout",
                    )
                    changed.append(worker_id)
                elif record.pid is None or not _pid_alive(record.pid):
                    self._finish(
                        worker_id,
                        "interrupted",
                        None,
                        "process exited after its original supervisor stopped",
                    )
                    changed.append(worker_id)
            if changed:
                self._save()
            return [
                WorkerRecord.from_dict(self._records[item].to_dict())
                for item in changed
            ]

    poll = reap

    def _terminate(self, worker_id: str, grace_period: float, kill: bool) -> int | None:
        record = self._records[worker_id]
        process = self._processes.get(worker_id)
        if record.pid is None:
            return None
        try:
            os.killpg(record.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        deadline = time.monotonic() + max(grace_period, 0)
        while time.monotonic() < deadline:
            exit_code = process.poll() if process is not None else None
            if exit_code is not None or not _pid_alive(record.pid):
                break
            time.sleep(min(0.02, max(0, deadline - time.monotonic())))
        if _pid_alive(record.pid) and kill:
            try:
                os.killpg(record.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if process is not None:
            try:
                return process.wait(timeout=1 if kill else 0)
            except subprocess.TimeoutExpired:
                return None
        return None

    def stop(
        self,
        worker_id: str,
        *,
        grace_period: float = 5.0,
        kill: bool = True,
    ) -> WorkerRecord:
        """Stop a process group with TERM, followed by optional KILL."""
        with self._lock:
            record = self._records.get(worker_id)
            if record is None:
                raise KeyError(worker_id)
            if record.status not in _ACTIVE:
                return WorkerRecord.from_dict(record.to_dict())
            exit_code = self._terminate(worker_id, grace_period, kill)
            if exit_code is None and record.pid is not None and _pid_alive(record.pid):
                record.message = "TERM sent; process is still running"
                self._save()
                return WorkerRecord.from_dict(record.to_dict())
            self._finish(worker_id, "stopped", exit_code, "stopped by supervisor")
            self._save()
            return WorkerRecord.from_dict(record.to_dict())

    def wait(
        self, worker_id: str, *, poll_interval: float = 0.02
    ) -> WorkerRecord:
        """Wait until a worker reaches a terminal state."""
        while True:
            self.reap()
            record = self.get(worker_id)
            if record is None:
                raise KeyError(worker_id)
            if record.status in _TERMINAL:
                return record
            time.sleep(poll_interval)

    def reconcile(self) -> list[WorkerRecord]:
        """Reconcile persisted state after supervisor restart.

        Surviving processes remain ``running``.  A missing process becomes
        ``interrupted`` because its exit status cannot be recovered by a new
        parent.  Neither case causes a command to be restarted.
        """
        changed: list[str] = []
        with self._lock:
            for worker_id, record in self._records.items():
                if record.status not in _ACTIVE:
                    continue
                if record.pid is not None and _pid_alive(record.pid):
                    if record.status != "running":
                        record.status = "running"
                        changed.append(worker_id)
                else:
                    record.status = "interrupted"
                    record.finished_at = _now()
                    record.message = (
                        "process was not running when supervisor state was reconciled"
                    )
                    changed.append(worker_id)
            if changed:
                self._save()
            return [
                WorkerRecord.from_dict(self._records[item].to_dict())
                for item in changed
            ]

    def close(self) -> None:
        """Close owned log descriptors without stopping workers."""
        with self._lock:
            for stream in self._logs.values():
                stream.close()
            self._logs.clear()

    def __enter__(self) -> "Supervisor":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


ProcessSupervisor = Supervisor

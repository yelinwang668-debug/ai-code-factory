from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from ai_code_factory.contracts import TaskSpec, WorkerSpec
from ai_code_factory.supervisor import ConcurrencyLimitError, Supervisor


FAKE_WORKER = Path(__file__).parent / "fixtures" / "fake_worker.py"


def task(tmp_path: Path, task_id: str = "task") -> TaskSpec:
    return TaskSpec(
        task_id=task_id,
        worktree=tmp_path,
        task_file=tmp_path / "TASK.md",
        result_file=tmp_path / "RESULT.json",
    )


def worker(name: str, *arguments: str) -> WorkerSpec:
    return WorkerSpec(
        name=name,
        runtime="fake",
        command=(sys.executable, str(FAKE_WORKER), *arguments),
    )


def test_captures_log_and_exit_codes_atomically(tmp_path: Path) -> None:
    supervisor = Supervisor(tmp_path / "state", max_concurrency=2)
    completed = supervisor.wait(
        supervisor.start(
            worker("ok", "--stdout", "hello", "--stderr", "warning"),
            task(tmp_path),
        ).worker_id
    )
    failed = supervisor.wait(
        supervisor.start(
            worker("bad", "--exit-code", "7"), task(tmp_path, "bad")
        ).worker_id
    )

    assert (completed.status, completed.exit_code) == ("completed", 0)
    assert (failed.status, failed.exit_code) == ("failed", 7)
    assert Path(completed.log_file).read_text() == "hello\nwarning\n"
    state = json.loads(supervisor.state_file.read_text())
    assert {item["worker_id"] for item in state["workers"]} == {"ok", "bad"}
    assert not list(supervisor.state_file.parent.glob(".*.tmp"))


def test_concurrency_stop_and_timeout(tmp_path: Path) -> None:
    supervisor = Supervisor(tmp_path / "state", max_concurrency=1)
    running = supervisor.start(worker("running", "--sleep", "30"), task(tmp_path))
    with pytest.raises(ConcurrencyLimitError):
        supervisor.start(worker("extra"), task(tmp_path, "extra"))
    stopped = supervisor.stop(running.worker_id, grace_period=0.1)
    assert stopped.status == "stopped"
    assert stopped.finished_at is not None

    supervisor.start(
        worker("timeout", "--sleep", "30"), task(tmp_path, "timeout"), timeout=0.05
    )
    timed_out = supervisor.wait("timeout")
    assert timed_out.status == "timeout"
    assert timed_out.exit_code is not None


def test_reconcile_does_not_restart_workers(tmp_path: Path) -> None:
    state_root = tmp_path / "state"
    first = Supervisor(state_root)
    original = first.start(worker("survivor", "--sleep", "30"), task(tmp_path))
    first.close()

    second = Supervisor(state_root)
    reconciled = second.get("survivor")
    assert reconciled is not None
    assert reconciled.status == "running"
    assert reconciled.pid == original.pid
    second.stop("survivor", grace_period=0.1)

    payload = json.loads(second.state_file.read_text())
    record = payload["workers"][0]
    record.update(status="running", pid=999_999_999, finished_at=None)
    second.state_file.write_text(json.dumps(payload))
    third = Supervisor(state_root)
    missing = third.get("survivor")
    assert missing is not None
    assert missing.status == "interrupted"
    assert missing.exit_code is None


def test_stop_can_leave_process_after_term_when_kill_disabled(tmp_path: Path) -> None:
    script = tmp_path / "ignore_term.py"
    script.write_text(
        "import signal,time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "print('ready', flush=True)\ntime.sleep(30)\n"
    )
    supervisor = Supervisor(tmp_path / "state")
    record = supervisor.start(
        WorkerSpec(
            name="stubborn",
            runtime="fake",
            command=(sys.executable, str(script)),
        ),
        task(tmp_path),
    )
    time.sleep(0.1)
    unchanged = supervisor.stop("stubborn", grace_period=0.05, kill=False)
    assert unchanged.status == "running"
    assert "still running" in unchanged.message
    os.killpg(record.pid, signal.SIGKILL)
    supervisor.wait("stubborn")


def test_persistent_worker_uses_systemd_transient_unit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        if command[:3] == ["systemctl", "--user", "show-environment"]:
            return subprocess.CompletedProcess(command, 0, "", "")
        if command[0] == "systemd-run":
            return subprocess.CompletedProcess(command, 0, "Running as unit", "")
        return subprocess.CompletedProcess(command, 0, "4242\n", "")

    monkeypatch.setattr(
        "ai_code_factory.supervisor.local.shutil.which",
        lambda _: "/bin/systemd-run",
    )
    monkeypatch.setattr(
        "ai_code_factory.supervisor.local.subprocess.run",
        fake_run,
    )
    supervisor = Supervisor(tmp_path / "state", persistent=True)
    durable = worker("durable")
    record = supervisor.start(durable, task(tmp_path))

    assert record.pid == 4242
    assert record.status == "running"
    assert "systemd transient" in record.message
    assert calls[1][0][0:2] == ["systemd-run", "--user"]
    assert any(item.startswith("--setenv=PATH=") for item in calls[1][0])
    assert "--collect" in calls[1][0]
    assert calls[1][0][-len(durable.command):] == list(durable.command)

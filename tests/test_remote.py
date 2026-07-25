from __future__ import annotations

import subprocess

import pytest

from ai_code_factory.cli import main, parser
from ai_code_factory.remote import RemoteController, RemoteResult, remote_run_dir


def test_remote_controller_builds_safe_ssh_argv(monkeypatch) -> None:
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, "ok\n", "")

    monkeypatch.setattr("ai_code_factory.executors.ssh.subprocess.run", fake_run)
    controller = RemoteController(
        "ubuntu-worker",
        "/srv/project with space",
        aicf="/opt/aicf/bin/aicf",
    )

    result = controller.run(
        ("run", "plans/$(literal).json", "--config", "factory.yaml"),
        capture_output=True,
    )

    assert result == RemoteResult(0, "ok\n", "")
    assert calls[0][0] == (
        "ssh",
        "ubuntu-worker",
        "--",
        "cd '/srv/project with space' && exec /opt/aicf/bin/aicf run "
        "'plans/$(literal).json' --config factory.yaml",
    )
    assert calls[0][1]["shell"] is False


@pytest.mark.parametrize("repo", ["", "relative/repo"])
def test_remote_controller_requires_absolute_linux_repo(repo: str) -> None:
    with pytest.raises(ValueError, match="absolute"):
        RemoteController("worker", repo)


def test_remote_run_dir_uses_last_absolute_output_line() -> None:
    result = RemoteResult(0, "starting\n/srv/project/.ai-code-factory/runs/demo\n")
    assert remote_run_dir(result) == "/srv/project/.ai-code-factory/runs/demo"
    with pytest.raises(RuntimeError, match="non-absolute"):
        remote_run_dir(RemoteResult(0, "relative/run\n"))


def test_remote_parser_exposes_operations() -> None:
    flow = parser().parse_args(
        [
            "remote",
            "linux-box",
            "--repo",
            "/srv/repo",
            "flow",
            "--plan",
            "plans/release.json",
            "--apply",
        ]
    )
    assert flow.remote_command == "flow"
    assert flow.apply is True
    logs = parser().parse_args(
        [
            "remote",
            "linux-box",
            "--repo",
            "/srv/repo",
            "logs",
            "--run-dir",
            "/srv/run",
            "--worker",
            "codex-1",
        ]
    )
    assert logs.lines == 80


def test_remote_flow_sequences_doctor_run_wait_deliver(monkeypatch, capsys) -> None:
    calls: list[tuple[tuple[str, ...], bool]] = []

    class FakeController:
        def __init__(self, host, repo, *, aicf, executable):
            assert (host, repo, aicf, executable) == (
                "linux-box",
                "/srv/repo",
                "aicf",
                "ssh",
            )

        def run(self, arguments, *, capture_output=False):
            calls.append((tuple(arguments), capture_output))
            if arguments[0] == "run":
                return RemoteResult(0, "/srv/repo/.ai-code-factory/runs/demo\n")
            return RemoteResult(0)

    monkeypatch.setattr("ai_code_factory.remote.RemoteController", FakeController)
    assert (
        main(
            [
                "remote",
                "linux-box",
                "--repo",
                "/srv/repo",
                "flow",
                "--plan",
                "plans/demo.json",
                "--command",
                "pytest -q",
                "--apply",
            ]
        )
        == 0
    )
    run_dir = "/srv/repo/.ai-code-factory/runs/demo"
    assert calls == [
        (("doctor", "--config", "factory.yaml"), False),
        (("run", "plans/demo.json", "--config", "factory.yaml"), True),
        (
            (
                "wait",
                "--run-dir",
                run_dir,
                "--config",
                "factory.yaml",
                "--interval",
                "2.0",
            ),
            False,
        ),
        (
            (
                "deliver",
                "--run-dir",
                run_dir,
                "--config",
                "factory.yaml",
                "--command",
                "pytest -q",
                "--apply",
            ),
            False,
        ),
    ]
    assert run_dir in capsys.readouterr().out

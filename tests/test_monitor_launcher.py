from __future__ import annotations

import subprocess
import time
from pathlib import Path

import pytest

from ai_code_factory.monitor import launcher, service


def _paths(tmp_path: Path) -> launcher.RuntimePaths:
    return launcher.runtime_paths({"XDG_STATE_HOME": str(tmp_path)})


def test_runtime_paths_use_xdg_state_home(tmp_path):
    paths = _paths(tmp_path)
    assert paths.root == tmp_path / "ai-code-factory"
    assert paths.pid.name == "monitor.pid"
    assert paths.socket.name == "monitor.sock"
    assert paths.log.name == "monitor.log"


def test_repeated_instance_sends_show(tmp_path):
    commands = []
    first = launcher.SingleInstance(_paths(tmp_path), commands.append)
    second = launcher.SingleInstance(_paths(tmp_path), commands.append)
    try:
        acquired = first.acquire()
    except PermissionError:
        pytest.skip("the execution sandbox prohibits Unix domain sockets")
    assert acquired
    try:
        assert not second.acquire()
        deadline = time.monotonic() + 1
        while not commands and time.monotonic() < deadline:
            time.sleep(0.01)
        assert commands == ["show"]
    finally:
        first.close()
    assert not _paths(tmp_path).socket.exists()
    assert not _paths(tmp_path).pid.exists()


def test_non_owner_close_does_not_remove_running_instance_files(tmp_path):
    first = launcher.SingleInstance(_paths(tmp_path), lambda _command: None)
    second = launcher.SingleInstance(_paths(tmp_path), lambda _command: None)
    try:
        acquired = first.acquire()
    except PermissionError:
        pytest.skip("the execution sandbox prohibits Unix domain sockets")
    assert acquired
    try:
        assert not second.acquire()
        second.close()
        assert _paths(tmp_path).socket.exists()
        assert _paths(tmp_path).pid.exists()
    finally:
        first.close()


def test_detach_uses_no_shell_and_new_session(tmp_path):
    seen = {}

    def fake_popen(argv, **kwargs):
        seen.update(argv=argv, **kwargs)
        return object()

    result = launcher.detach(["aicf", "monitor"], paths=_paths(tmp_path), popen=fake_popen)
    assert result is not None
    assert seen["argv"] == ["aicf", "monitor"]
    assert seen["shell"] is False
    assert seen["start_new_session"] is True
    assert seen["stdin"] == subprocess.DEVNULL
    assert seen["stderr"] == subprocess.STDOUT


def test_terminal_monitor_prefers_ptyxis_and_uses_no_shell(tmp_path):
    seen = {}

    def fake_popen(argv, **kwargs):
        seen.update(argv=argv, **kwargs)
        return object()

    launcher.launch_terminal_monitor(
        tmp_path,
        executable="/usr/bin/python3",
        which=lambda name: "/usr/bin/ptyxis" if name == "ptyxis" else None,
        popen=fake_popen,
    )
    assert seen["argv"][:6] == [
        "/usr/bin/ptyxis",
        "--new-window",
        "--maximize",
        "--title",
        "AI Code Factory",
        "--",
    ]
    assert seen["argv"][-6:] == [
        "/usr/bin/python3",
        "-m",
        "ai_code_factory.cli",
        "watch",
        "--run-dir",
        str(tmp_path.resolve()),
    ]
    assert seen["start_new_session"] is True


@pytest.mark.parametrize(
    ("environment", "message"),
    [
        ({}, "DISPLAY"),
        ({"DISPLAY": ":0"}, "DBUS_SESSION_BUS_ADDRESS"),
    ],
)
def test_environment_diagnostics_are_explicit(environment, message):
    with pytest.raises(launcher.LauncherError, match=message):
        launcher.check_environment(environment, tkinter_loader=lambda: object())


def test_environment_reports_missing_tkinter():
    def missing():
        raise ModuleNotFoundError("tkinter")

    with pytest.raises(launcher.LauncherError, match="Tkinter"):
        launcher.check_environment(
            {
                "WAYLAND_DISPLAY": "wayland-0",
                "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1/bus",
            },
            tkinter_loader=missing,
        )


class FakeRunner:
    def __init__(self):
        self.calls = []

    def __call__(self, command, **kwargs):
        self.calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, "ok", "")


def test_systemd_install_and_uninstall_touch_only_project_unit(tmp_path):
    user_dir = tmp_path / "systemd/user"
    target = user_dir / service.SERVICE_NAME
    unrelated = user_dir / "unrelated.service"
    user_dir.mkdir(parents=True)
    unrelated.write_text("keep", encoding="utf-8")
    runner = FakeRunner()

    assert service.install(path=target, runner=runner, executable="/usr/bin/python3") == target
    assert target.exists()
    assert "ai_code_factory.cli monitor" in target.read_text(encoding="utf-8")
    assert runner.calls[0][0] == ["systemctl", "--user", "daemon-reload"]
    assert service.uninstall(path=target, runner=runner) == target
    assert not target.exists()
    assert unrelated.read_text(encoding="utf-8") == "keep"
    assert runner.calls[-1][0] == ["systemctl", "--user", "daemon-reload"]


def test_service_rejects_an_unexpected_filename(tmp_path):
    with pytest.raises(ValueError, match="Refusing"):
        service.install(path=tmp_path / "other.service", runner=FakeRunner())


def test_install_replaces_symlink_without_touching_its_target(tmp_path):
    target = tmp_path / service.SERVICE_NAME
    unrelated = tmp_path / "unrelated.service"
    unrelated.write_text("keep", encoding="utf-8")
    target.symlink_to(unrelated)

    service.install(path=target, runner=FakeRunner(), executable="/usr/bin/python3")

    assert not target.is_symlink()
    assert "ai_code_factory.cli monitor" in target.read_text(encoding="utf-8")
    assert unrelated.read_text(encoding="utf-8") == "keep"


def test_status_runner_is_injected():
    runner = FakeRunner()
    result = service.status(runner=runner)
    assert result.returncode == 0
    assert runner.calls == [
        (
            ["systemctl", "--user", "status", service.SERVICE_NAME],
            {"check": False, "text": True, "capture_output": True},
        )
    ]

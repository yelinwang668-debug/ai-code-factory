"""Safe, testable systemd user-service management for the desktop monitor."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

SERVICE_NAME = "aicf-monitor.service"

Runner = Callable[..., subprocess.CompletedProcess[str]]


def service_path(
    environ: Mapping[str, str] | None = None, *, home: Path | None = None
) -> Path:
    env = os.environ if environ is None else environ
    configured = env.get("XDG_CONFIG_HOME")
    config_home = (
        Path(configured).expanduser()
        if configured
        else (home or Path.home()) / ".config"
    )
    return config_home / "systemd" / "user" / SERVICE_NAME


def service_unit(executable: str | Path | None = None) -> str:
    python = str(executable or sys.executable)
    if "\n" in python:
        raise ValueError("The executable path must not contain a newline")
    # systemd accepts quoted command words; escape its two special characters.
    escaped = python.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return (
        "[Unit]\n"
        "Description=AI Code Factory desktop monitor\n"
        "After=graphical-session.target\n\n"
        "[Service]\n"
        f'ExecStart="{escaped}" -m ai_code_factory.cli monitor\n'
        "Restart=on-failure\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def _run(runner: Runner, command: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return runner(list(command), check=True, text=True, capture_output=True)


def install(
    *,
    path: Path | None = None,
    runner: Runner = subprocess.run,
    executable: str | Path | None = None,
) -> Path:
    """Create only this project's unit and enable it for the current user."""
    target = path or service_path()
    if target.name != SERVICE_NAME:
        raise ValueError(f"Refusing to write unexpected service path: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    # Replace the directory entry atomically so an existing symlink cannot make
    # installation overwrite a file outside this project's unit path.
    descriptor, temporary_name = tempfile.mkstemp(
        dir=target.parent, prefix=f".{SERVICE_NAME}.", text=True
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(service_unit(executable))
        temporary.replace(target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    _run(runner, ("systemctl", "--user", "daemon-reload"))
    _run(runner, ("systemctl", "--user", "enable", "--now", SERVICE_NAME))
    return target


def uninstall(
    *, path: Path | None = None, runner: Runner = subprocess.run
) -> Path:
    """Disable this service and remove exactly its own unit file."""
    target = path or service_path()
    if target.name != SERVICE_NAME:
        raise ValueError(f"Refusing to remove unexpected service path: {target}")
    _run(runner, ("systemctl", "--user", "disable", "--now", SERVICE_NAME))
    try:
        target.unlink()
    except FileNotFoundError:
        pass
    _run(runner, ("systemctl", "--user", "daemon-reload"))
    return target


def status(*, runner: Runner = subprocess.run) -> subprocess.CompletedProcess[str]:
    """Return the unmodified ``systemctl status`` result for presentation."""
    return runner(
        ["systemctl", "--user", "status", SERVICE_NAME],
        check=False,
        text=True,
        capture_output=True,
    )


install_service = install
uninstall_service = uninstall
service_status = status

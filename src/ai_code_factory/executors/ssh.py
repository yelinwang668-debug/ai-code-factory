"""Execute argument arrays through a configured OpenSSH host alias."""

from __future__ import annotations

import shlex
import subprocess
from collections.abc import Mapping, Sequence
from os import PathLike
from typing import IO, Any

from ._common import build_environment, validate_command


class SSHExecutor:
    def __init__(
        self,
        host: str,
        *,
        executable: str = "ssh",
        inherit_environment: bool = True,
    ) -> None:
        if not host or host.startswith("-") or any(char.isspace() for char in host):
            raise ValueError("host must be a configured SSH alias")
        self.host = host
        self.executable = executable
        self.inherit_environment = inherit_environment

    @staticmethod
    def _remote_command(command: Sequence[str], cwd: str | PathLike[str]) -> str:
        argv = validate_command(command)
        quoted_command = shlex.join(argv)
        return f"cd {shlex.quote(str(cwd))} && exec {quoted_command}"

    def command(self, command: Sequence[str], *, cwd: str | PathLike[str]) -> tuple[str, ...]:
        return (
            self.executable,
            self.host,
            "--",
            self._remote_command(command, cwd),
        )

    def start(
        self,
        command: Sequence[str],
        *,
        cwd: str | PathLike[str],
        env: Mapping[str, str] | None = None,
        stdout: int | IO[Any] | None = None,
        stderr: int | IO[Any] | None = None,
    ) -> subprocess.Popen[str]:
        return subprocess.Popen(
            self.command(command, cwd=cwd),
            env=build_environment(
                env, inherit_environment=self.inherit_environment
            ),
            stdout=stdout,
            stderr=stderr,
            text=True,
            shell=False,
        )

    def run(
        self,
        command: Sequence[str],
        *,
        cwd: str | PathLike[str],
        env: Mapping[str, str] | None = None,
        check: bool = False,
        timeout: float | None = None,
        capture_output: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            self.command(command, cwd=cwd),
            env=build_environment(
                env, inherit_environment=self.inherit_environment
            ),
            check=check,
            timeout=timeout,
            capture_output=capture_output,
            text=True,
            shell=False,
        )

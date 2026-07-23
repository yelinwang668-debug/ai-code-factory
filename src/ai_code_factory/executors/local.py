"""Execute argument arrays on the local machine."""

from __future__ import annotations

import subprocess
from collections.abc import Mapping, Sequence
from os import PathLike
from typing import IO, Any

from ._common import build_environment, validate_command


class LocalExecutor:
    def __init__(self, *, inherit_environment: bool = True) -> None:
        self.inherit_environment = inherit_environment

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
            validate_command(command),
            cwd=cwd,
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
            validate_command(command),
            cwd=cwd,
            env=build_environment(
                env, inherit_environment=self.inherit_environment
            ),
            check=check,
            timeout=timeout,
            capture_output=capture_output,
            text=True,
            shell=False,
        )

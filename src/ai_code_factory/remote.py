"""Windows-friendly orchestration of an AI Code Factory repository over SSH."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

from .executors import SSHExecutor


@dataclass(frozen=True)
class RemoteResult:
    exit_code: int
    stdout: str = ""
    stderr: str = ""


class RemoteController:
    """Run ``aicf`` argv on a configured OpenSSH host alias.

    The local process never invokes a shell. ``SSHExecutor`` performs the single
    required POSIX-shell boundary on the Linux host and quotes every argument.
    """

    def __init__(
        self,
        host: str,
        repo: str,
        *,
        aicf: str = "aicf",
        executable: str = "ssh",
    ) -> None:
        if not repo or not PurePosixPath(repo).is_absolute():
            raise ValueError("remote repo must be an absolute Linux path")
        if not aicf:
            raise ValueError("--aicf must not be empty")
        self.repo = repo
        self.aicf = aicf
        self.executor = SSHExecutor(host, executable=executable)

    def run(
        self,
        arguments: Sequence[str],
        *,
        capture_output: bool = False,
    ) -> RemoteResult:
        completed = self.executor.run(
            (self.aicf, *arguments),
            cwd=self.repo,
            capture_output=capture_output,
        )
        return RemoteResult(
            completed.returncode,
            completed.stdout or "",
            completed.stderr or "",
        )


def print_captured(result: RemoteResult) -> None:
    if result.stdout:
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
    if result.stderr:
        print(
            result.stderr,
            end="" if result.stderr.endswith("\n") else "\n",
            file=sys.stderr,
        )


def remote_run_dir(result: RemoteResult) -> str:
    """Extract the final run-directory line emitted by ``aicf run``."""
    if result.exit_code:
        raise RuntimeError("remote run failed")
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    if not lines:
        raise RuntimeError("remote run did not return a run directory")
    run_dir = lines[-1]
    if not PurePosixPath(run_dir).is_absolute():
        raise RuntimeError(f"remote run returned a non-absolute run directory: {run_dir}")
    return run_dir

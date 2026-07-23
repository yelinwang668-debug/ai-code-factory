"""Environment diagnostics for the standalone CLI."""

from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from .config import FactoryConfig, load_config


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    message: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _git_repo(repo: Path) -> Check:
    result = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--git-dir"],
        text=True,
        capture_output=True,
        check=False,
    )
    return Check("git_repository", result.returncode == 0, str(repo))


def run_doctor(
    config_path: str | Path = "factory.yaml",
) -> tuple[list[Check], FactoryConfig | None]:
    checks = [
        Check("python", sys.version_info >= (3, 11), sys.version.split()[0]),
        Check("git", shutil.which("git") is not None, shutil.which("git") or "not found"),
    ]
    try:
        config = load_config(config_path)
        checks.append(Check("configuration", True, str(Path(config_path).resolve())))
    except (OSError, ValueError) as exc:
        checks.append(Check("configuration", False, str(exc)))
        return checks, None
    if checks[1].ok:
        checks.append(_git_repo(config.project.repo))
    for worker in config.workers:
        if worker.host != "local":
            checks.append(Check(f"worker:{worker.name}", True, f"remote host {worker.host}"))
            continue
        runtime_executables = {
            "codex": "codex",
            "claude": "claude",
            "claude-code": "claude",
        }
        executable = (
            worker.command[0]
            if worker.command
            else runtime_executables.get(worker.runtime.strip().lower(), worker.runtime)
        )
        location = shutil.which(executable)
        checks.append(Check(f"worker:{worker.name}", location is not None, location or f"{executable} not found"))
    return checks, config

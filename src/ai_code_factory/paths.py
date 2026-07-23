"""Filesystem locations shared by the CLI, supervisor, and UIs."""

from __future__ import annotations

import os
from pathlib import Path


def state_root() -> Path:
    configured = os.environ.get("AICF_STATE_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    return Path.home() / ".local" / "state" / "ai-code-factory"


def ensure_state_dirs() -> Path:
    root = state_root()
    (root / "runs").mkdir(parents=True, exist_ok=True)
    (root / "logs").mkdir(parents=True, exist_ok=True)
    return root

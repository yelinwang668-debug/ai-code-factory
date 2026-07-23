"""Read-only terminal views for worker state."""

from __future__ import annotations

from typing import Any

__all__ = ["load_worker_records", "render_table", "watch"]


def __getattr__(name: str) -> Any:
    if name in __all__:
        from . import terminal

        return getattr(terminal, name)
    raise AttributeError(name)

"""Read-only web dashboard for worker state."""

from __future__ import annotations

from typing import Any

__all__ = ["create_server", "serve"]


def __getattr__(name: str) -> Any:
    if name in __all__:
        from . import dashboard

        return getattr(dashboard, name)
    raise AttributeError(name)

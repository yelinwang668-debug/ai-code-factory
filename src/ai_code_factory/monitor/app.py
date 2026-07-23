"""Runtime helpers for the native desktop monitor."""

from __future__ import annotations

from typing import Any, Callable


def run_monitor(
    provider: Callable[[], Any],
    actions: Any = None,
    *,
    refresh_ms: int = 2000,
    control: bool = False,
    command_source: Callable[[], str] | None = None,
) -> None:
    """Create and run a monitor window.

    The caller supplies state and action adapters.  Discovery, aggregation,
    process control, and CLI argument handling intentionally live outside this
    desktop-view module.
    """

    try:
        import tkinter as tk
    except (ImportError, ModuleNotFoundError) as exc:
        raise RuntimeError(
            "Tkinter is not installed; install the Python Tk package to use the monitor"
        ) from exc

    from .window import MonitorApp

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        raise RuntimeError(
            "No graphical session is available; set DISPLAY or start the monitor in a desktop session"
        ) from exc
    MonitorApp(
        root,
        provider,
        actions,
        refresh_ms=refresh_ms,
        control=control,
        command_source=command_source,
    )
    root.mainloop()

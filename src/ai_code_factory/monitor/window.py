"""Native Tkinter window for observing AI Code Factory snapshots.

Tkinter is deliberately imported only while constructing the window.  Importing
this module is therefore safe on headless machines and on Python installations
where Tk is not available.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime
from pathlib import Path
from queue import Empty
from typing import Any, Callable


Provider = Callable[[], Any]
_LOG_LINES = 200
_DETAIL_FIELDS = (
    ("Status", "status"),
    ("Phase", "phase"),
    ("Worker", "worker"),
    ("Runtime", "runtime"),
    ("Model", "model"),
    ("Candidate commit", "candidate_commit"),
    ("Verification", "verification_summary"),
    ("Last activity", "last_activity"),
    ("Message", "message"),
    ("Worktree", "worktree"),
)


def _load_tk() -> tuple[Any, Any]:
    """Load Tk modules on demand and report an actionable runtime error."""

    try:
        import tkinter as tk
        from tkinter import ttk
    except (ImportError, ModuleNotFoundError) as exc:
        raise RuntimeError(
            "Tkinter is not installed; install the Python Tk package to use the monitor"
        ) from exc
    return tk, ttk


def _text(value: object | None) -> str:
    if value is None or value == "":
        return "-"
    if isinstance(value, datetime):
        return value.astimezone().isoformat(timespec="seconds") if value.tzinfo else value.isoformat(timespec="seconds")
    return str(value)


def _read_log_tail(path: Path | None, lines: int = _LOG_LINES) -> str:
    """Read a bounded UTF-8 tail, tolerating a log that changes mid-refresh."""

    if path is None:
        return "No log available."
    try:
        with Path(path).open(encoding="utf-8", errors="replace") as handle:
            content = "".join(deque(handle, maxlen=lines))
    except OSError as exc:
        return f"Log unavailable: {exc}"
    return content or "Log is empty."


class MonitorApp:
    """Tkinter desktop view driven exclusively by a snapshot provider."""

    def __init__(
        self,
        root: Any,
        provider: Provider,
        actions: Any = None,
        refresh_ms: int = 2000,
        control: bool = False,
        command_source: Callable[[], str] | None = None,
    ) -> None:
        if refresh_ms <= 0:
            raise ValueError("refresh_ms must be positive")
        if not callable(provider):
            raise TypeError("provider must be callable")

        self.root = root
        self.provider = provider
        self.actions = actions
        self.refresh_ms = refresh_ms
        self.control = control
        self.command_source = command_source
        self.snapshot: Any = None
        self.selected_run: Any = None
        self.selected_task: Any = None
        self._runs: dict[str, Any] = {}
        self._tasks: dict[str, Any] = {}
        self.tk, self.ttk = _load_tk()

        root.title("AI Code Factory Monitor")
        root.geometry("1120x720")
        self.status_var = self.tk.StringVar(value="Loading…")
        self.progress_var = self.tk.StringVar(value="0/0 completed")
        self.details_var = self.tk.StringVar(value="Select a task to see details.")
        self._build()
        self.refresh()
        if self.command_source is not None:
            self.root.after(100, self._poll_commands)

    def show(self) -> None:
        """Restore and focus the existing window."""
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def close(self) -> None:
        self.root.destroy()

    def _poll_commands(self) -> None:
        if self.command_source is None:
            return
        while True:
            try:
                command = self.command_source()
            except Empty:
                break
            if command == "show":
                self.show()
            elif command == "quit":
                self.close()
                return
        self.root.after(100, self._poll_commands)

    def _build(self) -> None:
        ttk = self.ttk
        outer = ttk.Frame(self.root, padding=8)
        outer.pack(fill="both", expand=True)

        header = ttk.Frame(outer)
        header.pack(fill="x")
        ttk.Label(header, textvariable=self.progress_var).pack(side="left")
        ttk.Label(header, textvariable=self.status_var).pack(side="right")

        split = ttk.Panedwindow(outer, orient="horizontal")
        split.pack(fill="both", expand=True, pady=(8, 0))
        navigation = ttk.Frame(split, padding=4)
        content = ttk.Frame(split, padding=4)
        split.add(navigation, weight=1)
        split.add(content, weight=4)

        ttk.Label(navigation, text="Projects and runs").pack(anchor="w")
        self.navigation = ttk.Treeview(navigation, show="tree", selectmode="browse")
        self.navigation.pack(fill="both", expand=True)
        self.navigation.bind("<<TreeviewSelect>>", self._on_run_selected)

        columns = ("status", "phase", "worker", "runtime", "activity")
        self.task_table = ttk.Treeview(
            content, columns=columns, show="tree headings", selectmode="browse"
        )
        self.task_table.heading("#0", text="Task")
        for column, title in zip(
            columns, ("Status", "Phase", "Worker", "Runtime", "Last activity")
        ):
            self.task_table.heading(column, text=title)
        self.task_table.pack(fill="both", expand=True)
        self.task_table.bind("<<TreeviewSelect>>", self._on_task_selected)

        lower = ttk.Panedwindow(content, orient="horizontal")
        lower.pack(fill="both", expand=True, pady=(8, 0))
        details = ttk.LabelFrame(lower, text="Task details", padding=6)
        logs = ttk.LabelFrame(lower, text=f"Log tail (last {_LOG_LINES} lines)", padding=6)
        lower.add(details, weight=2)
        lower.add(logs, weight=3)
        ttk.Label(details, textvariable=self.details_var, justify="left").pack(
            fill="both", expand=True, anchor="nw"
        )
        self.log = self.tk.Text(logs, height=12, wrap="none", state="disabled")
        self.log.pack(fill="both", expand=True)

        controls = ttk.Frame(content)
        controls.pack(fill="x", pady=(8, 0))
        self.action_buttons: dict[str, Any] = {}
        for label, method in (("Stop", "stop"), ("Retry", "retry"), ("Resume", "resume")):
            button = ttk.Button(
                controls,
                text=label,
                command=lambda name=method: self._perform_action(name),
            )
            button.pack(side="left", padx=(0, 6))
            self.action_buttons[method] = button
        self._update_action_buttons()

    def refresh(self) -> None:
        """Fetch and render a snapshot, always scheduling the next attempt."""

        try:
            snapshot = self.provider()
            self.snapshot = snapshot
            self.status_var.set(f"Updated {_text(snapshot.generated_at)}")
            self._render_snapshot(snapshot)
        except Exception as exc:  # provider errors must not terminate the Tk loop
            self.status_var.set(f"Refresh error: {exc}")
        finally:
            self.root.after(self.refresh_ms, self.refresh)

    def _render_snapshot(self, snapshot: Any) -> None:
        previous_run = getattr(self.selected_run, "path", None)
        self.navigation.delete(*self.navigation.get_children())
        self._runs.clear()
        first_run_id: str | None = None
        selected_id: str | None = None
        for project_index, project in enumerate(snapshot.projects):
            project_id = f"project:{project_index}"
            self.navigation.insert("", "end", iid=project_id, text=project.name, open=True)
            for run_index, run in enumerate(project.runs):
                item_id = f"run:{project_index}:{run_index}"
                self._runs[item_id] = run
                self.navigation.insert(
                    project_id,
                    "end",
                    iid=item_id,
                    text=f"{run.run_id}  [{run.status}]  {run.completed}/{run.total}",
                )
                first_run_id = first_run_id or item_id
                if run.path == previous_run:
                    selected_id = item_id
        target = selected_id or first_run_id
        if target is None:
            self.selected_run = None
            self.progress_var.set("0/0 completed")
            self._render_tasks(None)
        else:
            self.navigation.selection_set(target)
            self.navigation.focus(target)
            self.navigation.see(target)
            self._select_run(target)

    def _on_run_selected(self, _event: object = None) -> None:
        selection = self.navigation.selection()
        if selection:
            self._select_run(selection[0])

    def _select_run(self, item_id: str) -> None:
        run = self._runs.get(item_id)
        if run is None:
            return
        self.selected_run = run
        self.progress_var.set(f"{run.completed}/{run.total} completed")
        self._render_tasks(run)

    def _render_tasks(self, run: Any | None) -> None:
        previous_task_id = getattr(self.selected_task, "task_id", None)
        self.task_table.delete(*self.task_table.get_children())
        self._tasks.clear()
        self.selected_task = None
        target: str | None = None
        if run is not None:
            for index, task in enumerate(run.tasks):
                item_id = f"task:{index}"
                self._tasks[item_id] = task
                self.task_table.insert(
                    "",
                    "end",
                    iid=item_id,
                    text=f"{task.task_id}: {task.title}",
                    values=(
                        task.status,
                        task.phase,
                        _text(task.worker),
                        task.runtime,
                        _text(task.last_activity),
                    ),
                )
                if target is None or task.task_id == previous_task_id:
                    target = item_id
        if target:
            self.task_table.selection_set(target)
            self.task_table.focus(target)
            self.task_table.see(target)
            self._select_task(target)
        else:
            self.details_var.set("No tasks in this run.")
            self._set_log("No log available.")
            self._update_action_buttons()

    def _on_task_selected(self, _event: object = None) -> None:
        selection = self.task_table.selection()
        if selection:
            self._select_task(selection[0])

    def _select_task(self, item_id: str) -> None:
        task = self._tasks.get(item_id)
        if task is None:
            return
        self.selected_task = task
        values = [f"Task: {task.task_id} — {task.title}"]
        values.extend(f"{label}: {_text(getattr(task, field))}" for label, field in _DETAIL_FIELDS)
        self.details_var.set("\n".join(values))
        self._set_log(_read_log_tail(task.log_file))
        self._update_action_buttons()

    def _set_log(self, value: str) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.insert("end", value)
        self.log.configure(state="disabled")
        self.log.see("end")

    def _update_action_buttons(self) -> None:
        for method, button in self.action_buttons.items():
            enabled = (
                self.control
                and self.selected_task is not None
                and callable(getattr(self.actions, method, None))
            )
            button.configure(state="normal" if enabled else "disabled")

    def _perform_action(self, method: str) -> None:
        if not self.control:
            self.status_var.set("Control actions are disabled in observation mode.")
            return
        action = getattr(self.actions, method, None)
        if self.selected_task is None or not callable(action):
            self.status_var.set(f"Action unavailable: {method}")
            return
        try:
            action(self.selected_task)
            self.status_var.set(f"{method.title()} requested for {self.selected_task.task_id}")
        except Exception as exc:
            self.status_var.set(f"{method.title()} failed: {exc}")

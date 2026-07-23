from __future__ import annotations

import builtins
import importlib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest


@dataclass(frozen=True)
class Task:
    task_id: str = "desktop-ui"
    title: str = "Desktop monitor"
    status: str = "running"
    phase: str = "implementing"
    worker: str | None = "worker-1"
    runtime: str = "codex"
    model: str | None = "gpt"
    worktree: Path | None = Path("/tmp/worktree")
    task_file: Path | None = None
    result_file: Path | None = None
    log_file: Path | None = None
    candidate_commit: str = ""
    verification_summary: str = ""
    last_activity: datetime | None = datetime(2026, 7, 23, tzinfo=timezone.utc)
    message: str = "Building"


def snapshot(task: Task) -> SimpleNamespace:
    run = SimpleNamespace(
        run_id="v0.3.1",
        path=Path("/tmp/run"),
        status="running",
        completed=2,
        total=5,
        tasks=(task,),
    )
    project = SimpleNamespace(name="factory", path=Path("/tmp/repo"), runs=(run,))
    return SimpleNamespace(
        generated_at=datetime(2026, 7, 23, tzinfo=timezone.utc),
        projects=(project,),
    )


class Variable:
    def __init__(self, value=""):
        self.value = value

    def set(self, value):
        self.value = value

    def get(self):
        return self.value


class Widget:
    def __init__(self, *args, **kwargs):
        self.options = dict(kwargs)
        self.content = ""

    def pack(self, **kwargs):
        pass

    def add(self, *args, **kwargs):
        pass

    def bind(self, *args):
        pass

    def configure(self, **kwargs):
        self.options.update(kwargs)

    def delete(self, *args):
        self.content = ""

    def insert(self, index, value):
        self.content += value

    def see(self, *args):
        pass


class Tree(Widget):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.items = {}
        self.selected = ()

    def heading(self, *args, **kwargs):
        pass

    def insert(self, parent, index, iid, **kwargs):
        self.items[iid] = (parent, kwargs)

    def delete(self, *items):
        for item in items:
            self.items.pop(item, None)

    def get_children(self):
        return tuple(self.items)

    def selection(self):
        return self.selected

    def selection_set(self, item):
        self.selected = (item,)

    def focus(self, item):
        pass


class Root:
    def __init__(self):
        self.after_calls = []
        self.calls = []

    def title(self, value):
        self.window_title = value

    def geometry(self, value):
        self.window_geometry = value

    def after(self, delay, callback):
        self.after_calls.append((delay, callback))

    def deiconify(self):
        self.calls.append("deiconify")

    def lift(self):
        self.calls.append("lift")

    def focus_force(self):
        self.calls.append("focus_force")

    def destroy(self):
        self.calls.append("destroy")


@pytest.fixture
def fake_tk(monkeypatch):
    from ai_code_factory.monitor import window

    tk = SimpleNamespace(StringVar=Variable, Text=Widget)
    ttk = SimpleNamespace(
        Frame=Widget,
        Label=Widget,
        Panedwindow=Widget,
        Treeview=Tree,
        LabelFrame=Widget,
        Button=Widget,
    )
    monkeypatch.setattr(window, "_load_tk", lambda: (tk, ttk))
    return window


def test_modules_import_without_loading_tkinter(monkeypatch):
    real_import = builtins.__import__

    def guarded(name, *args, **kwargs):
        if name == "tkinter":
            raise AssertionError("Tkinter imported eagerly")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded)
    import ai_code_factory.monitor.app as app
    import ai_code_factory.monitor.window as window

    importlib.reload(app)
    importlib.reload(window)


def test_renders_navigation_count_details_and_bounded_log(fake_tk, tmp_path):
    log = tmp_path / "worker.log"
    log.write_text("".join(f"line {index}\n" for index in range(250)), encoding="utf-8")
    root = Root()
    app = fake_tk.MonitorApp(root, lambda: snapshot(Task(log_file=log)))

    assert app.progress_var.get() == "2/5 completed"
    assert any("factory" in item[1]["text"] for item in app.navigation.items.values())
    assert any("desktop-ui" in item[1]["text"] for item in app.task_table.items.values())
    assert "Status: running" in app.details_var.get()
    assert "line 49\n" not in app.log.content
    assert "line 50\n" in app.log.content
    assert "line 249\n" in app.log.content
    assert root.after_calls[0][0] == 2000


def test_provider_error_is_shown_and_refresh_continues(fake_tk):
    root = Root()

    def failed_provider():
        raise OSError("snapshot unavailable")

    app = fake_tk.MonitorApp(root, failed_provider)
    assert app.status_var.get() == "Refresh error: snapshot unavailable"
    assert len(root.after_calls) == 1

    app.provider = lambda: snapshot(Task())
    root.after_calls[0][1]()
    assert app.progress_var.get() == "2/5 completed"
    assert len(root.after_calls) == 2


def test_actions_disabled_by_default_and_enabled_in_control_mode(fake_tk):
    actions = SimpleNamespace(stop=lambda task: None, retry=lambda task: None)
    observed = fake_tk.MonitorApp(Root(), lambda: snapshot(Task()), actions)
    assert observed.action_buttons["stop"].options["state"] == "disabled"

    controlled = fake_tk.MonitorApp(
        Root(), lambda: snapshot(Task()), actions, control=True
    )
    assert controlled.action_buttons["stop"].options["state"] == "normal"
    assert controlled.action_buttons["retry"].options["state"] == "normal"
    assert controlled.action_buttons["resume"].options["state"] == "disabled"


def test_single_instance_commands_show_and_close_on_tk_thread(fake_tk):
    commands = iter(("show", "quit"))
    root = Root()
    fake_tk.MonitorApp(root, lambda: snapshot(Task()), command_source=lambda: next(commands))
    root.after_calls[1][1]()
    assert root.calls == ["deiconify", "lift", "focus_force", "destroy"]

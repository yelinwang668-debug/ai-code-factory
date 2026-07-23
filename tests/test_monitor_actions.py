import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from ai_code_factory.monitor.actions import ControlDisabledError, MonitorActions
from ai_code_factory.monitor.events import append_event, validate_event


def test_events_are_validated_and_concurrent_appends_stay_whole(tmp_path):
    path = tmp_path / "EVENTS.jsonl"
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(
            pool.map(
                lambda number: append_event(
                    path,
                    time="2026-07-23T12:30:00Z",
                    phase="implementing",
                    message=f"event {number}",
                ),
                range(40),
            )
        )
    assert len([json.loads(line) for line in path.read_text().splitlines()]) == 40
    with pytest.raises(ValueError, match="secret"):
        append_event(
            path,
            {
                "time": "2026-07-23T12:30:00Z",
                "phase": "reading",
                "message": "safe",
                "secret": "redacted",
            },
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"time": "not-a-time"},
        {"time": "2026-07-23T12:30:00"},
        {"phase": "unknown"},
        {"message": ""},
        {"message": "x" * 241},
    ],
)
def test_event_fields_are_validated(changes):
    with pytest.raises(ValueError):
        validate_event(
            {
                "time": "2026-07-23T12:30:00Z",
                "phase": "reading",
                "message": "Reading contracts",
                **changes,
            }
        )


def test_read_only_rejects_mutations_and_open_uses_argv(tmp_path):
    calls = []
    actions = MonitorActions(runner=lambda *args, **kwargs: calls.append((args, kwargs)))
    with pytest.raises(ControlDisabledError):
        actions.stop(tmp_path, "worker")
    with pytest.raises(ControlDisabledError):
        actions.retry(tmp_path, "task")
    with pytest.raises(ControlDisabledError):
        actions.resume(tmp_path, "task")
    actions.open_log(tmp_path / "a log")
    assert calls[0][0][0] == ["xdg-open", str((tmp_path / "a log").resolve())]
    assert calls[0][1]["shell"] is False
    actions.open_worktree(SimpleNamespace(worktree=tmp_path / "tree"))
    assert calls[1][0][0] == ["xdg-open", str((tmp_path / "tree").resolve())]


def test_control_composes_supervisor_and_resume(tmp_path):
    class FakeSupervisor:
        def stop(self, worker_id, **kwargs):
            return worker_id, kwargs

    resumed = []
    actions = MonitorActions(
        True,
        supervisor_factory=lambda path: FakeSupervisor(),
        resume_callback=lambda path, task: resumed.append((path, task)),
    )
    assert actions.stop(tmp_path, "worker")[0] == "worker"
    actions.resume(tmp_path, "task")
    assert resumed == [(tmp_path.resolve(), "task")]

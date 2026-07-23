from __future__ import annotations

import io
import json
from datetime import datetime, timezone

import pytest

from ai_code_factory.ui.terminal import load_worker_records, render_table, watch


def record(**updates: object) -> dict[str, object]:
    value: dict[str, object] = {
        "worker_id": "worker-1",
        "task_id": "visibility",
        "runtime": "codex",
        "worktree": "/tmp/worktree",
        "task_file": "/tmp/TASK.md",
        "result_file": "/tmp/RESULT.json",
        "log_file": "/tmp/worker.log",
        "status": "running",
        "pid": 123,
        "started_at": "2026-07-23T10:00:00+00:00",
        "message": "building dashboard",
    }
    value.update(updates)
    return value


def test_loads_workers_envelope_from_run_directory(tmp_path):
    (tmp_path / "workers.json").write_text(
        json.dumps({"workers": [record()]}), encoding="utf-8"
    )
    records = load_worker_records(tmp_path)
    assert records[0].worker_id == "worker-1"
    assert records[0].pid == 123


def test_render_table_includes_status_and_elapsed_time():
    from ai_code_factory.contracts import WorkerRecord

    table = render_table(
        [WorkerRecord.from_dict(record())],
        now=datetime(2026, 7, 23, 10, 1, 5, tzinfo=timezone.utc),
    )
    assert "WORKER" in table
    assert "worker-1" in table
    assert "running" in table
    assert "0:01:05" in table


def test_watch_redraws_for_requested_iterations(tmp_path):
    state = tmp_path / "state.json"
    state.write_text(json.dumps([record()]), encoding="utf-8")
    output = io.StringIO()
    watch(state, interval=0, output=output, iterations=1)
    assert output.getvalue().startswith("\x1b[2J\x1b[H")
    assert "visibility" in output.getvalue()


def test_invalid_state_shape_is_rejected(tmp_path):
    state = tmp_path / "state.json"
    state.write_text('"bad"', encoding="utf-8")
    with pytest.raises(ValueError):
        load_worker_records(state)

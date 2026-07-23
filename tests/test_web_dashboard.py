from __future__ import annotations

import json
import threading
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

from ai_code_factory.web.dashboard import create_server


def _record(log_file, result_file):
    return {
        "worker_id": "worker-1",
        "task_id": "visibility",
        "runtime": "codex",
        "worktree": "/tmp/worktree",
        "task_file": "/tmp/TASK.md",
        "result_file": str(result_file),
        "log_file": str(log_file),
        "status": "completed",
        "pid": 123,
        "started_at": "2026-07-23T10:00:00Z",
        "finished_at": "2026-07-23T10:00:05Z",
    }


@pytest.fixture
def dashboard(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    log = logs / "worker.log"
    log.write_text("first\n<script>alert(1)</script>\n", encoding="utf-8")
    result = tmp_path / "RESULT.json"
    result.write_text(
        json.dumps({"status": "completed", "candidate_commit": "a" * 40}),
        encoding="utf-8",
    )
    state = tmp_path / "workers.json"
    state.write_text(json.dumps([_record(log, result)]), encoding="utf-8")
    server = create_server(state, port=0, log_root=logs, refresh=7)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()
    thread.join()


def test_dashboard_page_shows_worker_and_escapes_log(dashboard):
    page = urlopen(dashboard + "/").read().decode()
    assert "worker-1" in page
    assert 'content="7"' in page
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page


def test_json_api_exposes_result_and_log_tail(dashboard):
    response = json.load(urlopen(dashboard + "/api/workers"))
    worker = response["workers"][0]
    assert worker["elapsed_seconds"] == 5
    assert worker["result"]["status"] == "completed"
    assert worker["result"]["commit"] == "a" * 40
    assert "first" in worker["log_tail"]


def test_log_endpoint_rejects_path_outside_log_root(tmp_path):
    outside = tmp_path / "secret.log"
    outside.write_text("secret", encoding="utf-8")
    allowed = tmp_path / "logs"
    allowed.mkdir()
    state = tmp_path / "workers.json"
    state.write_text(json.dumps([_record(outside, tmp_path / "none")]), encoding="utf-8")
    server = create_server(state, port=0, log_root=allowed)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        api = json.load(urlopen(base + "/api/workers"))
        assert api["workers"][0]["log_tail"] == ""
        with pytest.raises(HTTPError) as exc:
            urlopen(base + "/api/logs?worker_id=worker-1")
        assert exc.value.code == 403
    finally:
        server.shutdown()
        server.server_close()
        thread.join()

import json
import subprocess

import pytest

from ai_code_factory.coordinator import (
    collect,
    get_status,
    load_tasks,
    prepare,
    validate_result,
)


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    (repo / "README").write_text("test")
    subprocess.run(["git", "-C", str(repo), "add", "README"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "initial"], check=True)
    return repo


def test_load_tasks_validation(tmp_path):
    path = tmp_path / "tasks.json"
    path.write_text(json.dumps([{"id": "bad id", "title": "x", "instructions": "x"}]))
    with pytest.raises(ValueError, match="invalid task id"):
        load_tasks(path)


def test_prepare_status_and_collect(tmp_path):
    repo = _repo(tmp_path)
    tasks = tmp_path / "tasks.json"
    tasks.write_text(
        json.dumps([{"id": "api", "title": "API", "instructions": "Build it"}])
    )
    run_dir = prepare(repo, tasks, run_id="test-run")
    manifest = json.loads((run_dir / "manifest.json").read_text())
    task = manifest["tasks"][0]
    assert get_status(run_dir)[0]["status"] == "pending"
    result = {
        "schema_version": 2,
        "task_id": "api",
        "status": "completed",
        "candidate_commit": manifest["base_commit"],
        "summary": "done",
        "changed_files": [],
        "verification": [],
        "risks": [],
    }
    with open(task["result_file"], "w", encoding="utf-8") as stream:
        json.dump(result, stream)
    assert get_status(run_dir)[0]["status"] == "completed"
    summary = collect(run_dir)
    assert "api: completed" in summary.read_text()
    assert "Build it" in open(task["task_file"], encoding="utf-8").read()
    assert ".ai-code-factory/" in (repo / ".git/info/exclude").read_text()
    assert not subprocess.run(
        ["git", "-C", str(repo), "status", "--short"],
        text=True,
        capture_output=True,
        check=True,
    ).stdout


def test_result_v2_rejects_string_version_and_missing_candidate() -> None:
    valid = {
        "schema_version": 2,
        "task_id": "task",
        "status": "completed",
        "summary": "done",
        "candidate_commit": "a" * 40,
        "changed_files": [],
        "verification": [],
        "risks": [],
    }
    assert validate_result(valid, "task") is valid
    with pytest.raises(ValueError, match="integer 2"):
        validate_result({**valid, "schema_version": "2"}, "task")
    with pytest.raises(ValueError, match="candidate_commit"):
        validate_result({**valid, "candidate_commit": ""}, "task")

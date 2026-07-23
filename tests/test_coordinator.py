import json
import subprocess

import pytest

from ai_code_factory.coordinator import collect, get_status, load_tasks, prepare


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
        "status": "completed",
        "candidate_commit": manifest["base_commit"],
        "summary": "done",
    }
    with open(task["result_file"], "w", encoding="utf-8") as stream:
        json.dump(result, stream)
    assert get_status(run_dir)[0]["status"] == "completed"
    summary = collect(run_dir)
    assert "api: completed" in summary.read_text()
    assert "Build it" in open(task["task_file"], encoding="utf-8").read()

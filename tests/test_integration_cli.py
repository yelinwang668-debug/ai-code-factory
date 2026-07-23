from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from ai_code_factory.cli import main
from ai_code_factory.integration import candidate_commits, verify


def test_candidate_commits_requires_completed_results(tmp_path: Path) -> None:
    result = tmp_path / "RESULT.json"
    result.write_text(
        json.dumps({
            "schema_version": 2,
            "task_id": "one",
            "status": "completed",
            "summary": "done",
            "candidate_commit": "abc",
            "changed_files": [],
            "verification": [],
            "risks": [],
        }),
        encoding="utf-8",
    )
    (tmp_path / "manifest.json").write_text(
        json.dumps({"tasks": [{"id": "one", "result_file": str(result)}]}),
        encoding="utf-8",
    )
    assert candidate_commits(tmp_path) == ["abc"]


def test_verify_stops_after_failure(tmp_path: Path) -> None:
    outcomes = verify(
        tmp_path,
        [
            f"{sys.executable} -c \"raise SystemExit(0)\"",
            f"{sys.executable} -c \"raise SystemExit(3)\"",
            f"{sys.executable} -c \"raise SystemExit(0)\"",
        ],
    )
    assert [code for _, code in outcomes] == [0, 3]


def test_start_watch_logs_and_stop_fake_worker(tmp_path: Path) -> None:
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    task_file = tmp_path / "TASK.md"
    task_file.write_text("work", encoding="utf-8")
    result_file = tmp_path / "RESULT.json"
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "manifest.json").write_text(
        json.dumps(
            {
                "tasks": [
                    {
                        "id": "demo",
                        "worktree": str(worktree),
                        "task_file": str(task_file),
                        "result_file": str(result_file),
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    config = tmp_path / "factory.yaml"
    config.write_text(
        json.dumps(
            {
                "project": {"repo": str(worktree)},
                "execution": {"max_concurrency": 2},
                "workers": [
                    {
                        "name": "fake",
                        "runtime": "generic",
                        "command": [
                            sys.executable,
                            "-c",
                            "import time; print('visible', flush=True); time.sleep(30)",
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    assert (
        main(
            [
                "start",
                "--run-dir",
                str(run_dir),
                "--task",
                "demo",
                "--worker",
                "fake",
                "--config",
                str(config),
            ]
        )
        == 0
    )
    assert main(["watch", "--run-dir", str(run_dir), "--iterations", "1"]) == 0
    assert (
        main(
            [
                "stop",
                "--run-dir",
                str(run_dir),
                "--worker",
                "fake",
                "--max-concurrency",
                "2",
            ]
        )
        == 0
    )

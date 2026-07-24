from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from ai_code_factory.delivery import deliver


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), *args],
        text=True,
    ).strip()


def _repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "project"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.name", "Factory Test"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "factory@example.invalid"],
        check=True,
    )
    (repo / "README.md").write_text("base\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "base"], check=True)
    return repo, _git(repo, "rev-parse", "HEAD")


def _candidate(repo: Path, base: str, path: str = "src/feature.py") -> str:
    subprocess.run(["git", "-C", str(repo), "switch", "-qc", "worker", base], check=True)
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("VALUE = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", path], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "worker result"], check=True)
    candidate = _git(repo, "rev-parse", "HEAD")
    subprocess.run(["git", "-C", str(repo), "switch", "-q", "-"], check=True)
    return candidate


def _run(
    tmp_path: Path,
    repo: Path,
    base: str,
    candidate: str,
    *,
    write_paths: list[str] | None = None,
) -> Path:
    run = tmp_path / "run"
    task = run / "feature"
    task.mkdir(parents=True)
    plan = tmp_path / "plan.json"
    plan.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "plan_id": "delivery-test",
                "request": "ship feature",
                "mode": "fast",
                "base_commit": base,
                "created_at": "2026-07-24T00:00:00Z",
                "tasks": [
                    {
                        "schema_version": 2,
                        "id": "feature",
                        "title": "feature",
                        "instructions": "implement",
                        "context": [],
                        "write_paths": write_paths or ["src/"],
                        "read_only_paths": [],
                        "depends_on": [],
                        "capabilities": [],
                        "acceptance": ["works"],
                        "verify": [],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    result = task / "RESULT.json"
    result.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "task_id": "feature",
                "status": "completed",
                "summary": "done",
                "candidate_commit": candidate,
                "changed_files": ["src/feature.py"],
                "verification": [],
                "risks": [],
            }
        ),
        encoding="utf-8",
    )
    (run / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": "delivery-test",
                "repo": str(repo),
                "base_commit": base,
                "tasks": [{"id": "feature", "result_file": str(result)}],
            }
        ),
        encoding="utf-8",
    )
    (run / "state.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "run_id": "delivery-test",
                "plan_file": str(plan),
                "base_commit": base,
                "tasks": {
                    "feature": {
                        "status": "completed",
                        "branch": "worker",
                        "launch_base": base,
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    return run


def test_delivery_integrates_verifies_records_and_applies(tmp_path: Path) -> None:
    repo, base = _repo(tmp_path)
    candidate = _candidate(repo, base)
    run = _run(tmp_path, repo, base, candidate)

    report = deliver(
        run,
        repo,
        (
            f"{sys.executable} -c "
            "\"from pathlib import Path; assert Path('src/feature.py').is_file()\"",
        ),
        apply=True,
    )

    assert report["status"] == "completed"
    assert report["applied_to_project"] is True
    assert _git(repo, "rev-parse", "HEAD") == report["final_commit"]
    assert (repo / "src/feature.py").read_text() == "VALUE = 1\n"
    assert json.loads((run / "DELIVERY.json").read_text())["status"] == "completed"
    assert deliver(run, repo, (), apply=True) == report


def test_delivery_rejects_candidate_outside_write_set(tmp_path: Path) -> None:
    repo, base = _repo(tmp_path)
    candidate = _candidate(repo, base, "outside.txt")
    run = _run(tmp_path, repo, base, candidate, write_paths=["src/"])

    with pytest.raises(ValueError, match="outside its write set"):
        deliver(run, repo, ())
    assert _git(repo, "rev-parse", "HEAD") == base


def test_delivery_does_not_apply_failed_verification(tmp_path: Path) -> None:
    repo, base = _repo(tmp_path)
    candidate = _candidate(repo, base)
    run = _run(tmp_path, repo, base, candidate)

    report = deliver(
        run,
        repo,
        (f"{sys.executable} -c \"raise SystemExit(7)\"",),
        apply=True,
    )

    assert report["status"] == "verification_failed"
    assert report["verification"][0]["exit_code"] == 7
    assert _git(repo, "rev-parse", "HEAD") == base

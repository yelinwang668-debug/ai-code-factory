import json

import pytest

from ai_code_factory.cli import main, parser


def test_parser_has_all_commands():
    for command in (
        "init",
        "doctor",
        "plan",
        "run",
        "resume",
        "prepare",
        "status",
        "collect",
        "monitor",
    ):
        with pytest.raises(SystemExit) as exit_info:
            parser().parse_args([command, "--help"])
        assert exit_info.value.code == 0


def test_init_and_error(tmp_path, capsys):
    path = tmp_path / "factory.yaml"
    assert main(["init", "--config", str(path)]) == 0
    assert path.exists()
    assert main(["init", "--config", str(path)]) == 2
    assert "already exists" in capsys.readouterr().err


def test_status_exit_codes(tmp_path, capsys):
    result = tmp_path / "RESULT.json"
    run = tmp_path / "run"
    run.mkdir()
    manifest = {
        "run_id": "run",
        "base_commit": "abc",
        "tasks": [{"id": "one", "result_file": str(result)}],
    }
    (run / "manifest.json").write_text(json.dumps(manifest))
    assert main(["status", "--run-dir", str(run)]) == 1
    result.write_text(json.dumps({
        "schema_version": 2,
        "task_id": "one",
        "status": "completed",
        "summary": "done",
        "candidate_commit": "abc",
        "changed_files": [],
        "verification": [],
        "risks": [],
    }))
    assert main(["status", "--run-dir", str(run)]) == 0

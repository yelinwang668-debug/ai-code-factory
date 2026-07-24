import json

import pytest

from ai_code_factory.config import init_config, load_config


def test_load_yaml_resolves_paths_and_workers(tmp_path):
    path = tmp_path / "factory.yaml"
    path.write_text(
        """project:
  repo: repo
  verify:
    - pytest -q
execution:
  max_concurrency: 2
  logs_dir: logs
workers:
  - name: codex-local
    runtime: codex
    model: gpt-5
    capabilities:
      - python
      - backend
    api_key_env: CODEX_API_KEY
""",
        encoding="utf-8",
    )
    config = load_config(path)
    assert config.project.repo == (tmp_path / "repo").resolve()
    assert config.project.verify == ("pytest -q",)
    assert config.execution.max_concurrency == 2
    assert config.execution.max_attempts == 2
    assert config.workers[0].name == "codex-local"
    assert config.workers[0].capabilities == ("python", "backend")


def test_worker_capabilities_default_empty_for_old_configs(tmp_path):
    path = tmp_path / "factory.yaml"
    path.write_text(
        "project:\n  repo: .\nworkers:\n"
        "  - name: codex-local\n    runtime: codex\n",
        encoding="utf-8",
    )
    assert load_config(path).workers[0].capabilities == ()


def test_load_json_and_reject_secret(tmp_path):
    path = tmp_path / "factory.yaml"
    path.write_text(json.dumps({"project": {"repo": "."}, "api_key": "actual-secret"}))
    with pytest.raises(ValueError, match="secret values are forbidden"):
        load_config(path)


def test_validation_rejects_duplicate_workers(tmp_path):
    path = tmp_path / "factory.yaml"
    path.write_text(
        "project:\n  repo: .\nworkers:\n"
        "  - name: same\n    runtime: codex\n"
        "  - name: same\n    runtime: claude-code\n"
    )
    with pytest.raises(ValueError, match="duplicate worker"):
        load_config(path)


def test_execution_rejects_invalid_max_attempts(tmp_path):
    path = tmp_path / "factory.yaml"
    path.write_text(
        "project:\n  repo: .\nexecution:\n  max_attempts: 0\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="max_attempts"):
        load_config(path)


def test_init_does_not_overwrite(tmp_path):
    path = tmp_path / "factory.yaml"
    assert init_config(path) == path.resolve()
    assert "api_key" not in path.read_text()
    with pytest.raises(ValueError, match="already exists"):
        init_config(path)

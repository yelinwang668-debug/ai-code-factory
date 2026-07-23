import argparse
import sys
import types
from dataclasses import dataclass
from pathlib import Path

import pytest

from ai_code_factory import cli
from ai_code_factory.cli import main, parser


def test_parser_exposes_v03_commands():
    plan = parser().parse_args(["plan", "--request", "ship it"])
    assert plan.command == "plan"
    assert plan.tasks is None
    run = parser().parse_args(
        ["run", "plan.json", "--assign", "api=python", "--assign", "ui=node"]
    )
    assert run.assign == ["api=python", "ui=node"]
    resume = parser().parse_args(["resume", "--all"])
    assert resume.all is True


def test_resume_requires_exactly_one_target():
    with pytest.raises(SystemExit):
        parser().parse_args(["resume"])
    with pytest.raises(SystemExit):
        parser().parse_args(["resume", "--all", "--run-dir", "run"])


def test_assignment_option_validation():
    assert cli._assignments(["api=python"]) == {"api": "python"}
    with pytest.raises(ValueError, match="expected task=worker"):
        cli._assignments(["api"])
    with pytest.raises(ValueError, match="duplicate assignment"):
        cli._assignments(["api=one", "api=two"])


def test_ready_tasks_respects_dependencies():
    @dataclass
    class Task:
        id: str
        depends_on: tuple[str, ...] = ()

    tasks = [
        Task("schema"),
        Task("api", ("schema",)),
        Task("ui", ("api",)),
    ]
    assert [task.id for task in cli._ready_tasks(tasks, set())] == ["schema"]
    assert [task.id for task in cli._ready_tasks(tasks, {"schema"})] == [
        "schema",
        "api",
    ]


def test_write_runtime_prompt_uses_selected_transformer(tmp_path, monkeypatch):
    task_file = tmp_path / "TASK.md"
    result_file = tmp_path / "RESULT.json"
    monkeypatch.setattr(
        cli,
        "_task",
        lambda run_dir, task_id: types.SimpleNamespace(
            task_file=task_file,
            result_file=result_file,
        ),
    )
    transformer = types.SimpleNamespace(
        transform=lambda task, result: f"{task.id}:{result}"
    )
    module = types.ModuleType("ai_code_factory.transformers")
    module.transformer_for = lambda runtime: transformer
    monkeypatch.setitem(sys.modules, "ai_code_factory.transformers", module)
    worker = types.SimpleNamespace(runtime="codex")
    task = types.SimpleNamespace(id="api")

    cli._write_runtime_prompt(tmp_path, "api", task, worker)

    assert task_file.read_text() == f"api:{result_file}"


def test_plan_uses_planning_api_for_fast_scaffold(tmp_path, monkeypatch, capsys):
    @dataclass
    class FakePlan:
        plan_id: str = "ship-it"

    saved = {}
    module = types.ModuleType("ai_code_factory.planning")
    module.Plan = object
    module.read_tasks = lambda path: pytest.fail("tasks should not be read")
    module.validate_plan = lambda plan: pytest.fail("scaffold validates the plan")
    module.scaffold_fast_plan = lambda request, base: FakePlan()

    def save_plan(plan, path):
        saved["plan"] = plan
        saved["path"] = Path(path)

    module.save_plan = save_plan
    monkeypatch.setitem(sys.modules, "ai_code_factory.planning", module)
    monkeypatch.setattr(cli, "_git_head", lambda repo: "a" * 40)
    monkeypatch.chdir(tmp_path)

    assert main(["plan", "--request", "Ship it"]) == 0
    assert saved["plan"].plan_id == "ship-it"
    assert saved["path"] == Path("ship-it.plan.json")
    assert str(tmp_path / "ship-it.plan.json") in capsys.readouterr().out


def test_parallel_plan_requires_tasks(monkeypatch):
    module = types.ModuleType("ai_code_factory.planning")
    module.Plan = object
    module.read_tasks = lambda path: []
    module.save_plan = lambda plan, path: None
    module.scaffold_fast_plan = lambda request, base: None
    module.validate_plan = lambda plan: None
    monkeypatch.setitem(sys.modules, "ai_code_factory.planning", module)
    monkeypatch.setattr(cli, "_git_head", lambda repo: "a" * 40)
    assert main(["plan", "--parallel", "--request", "split"]) == 2


def test_resume_all_only_visits_saved_runs(tmp_path, monkeypatch, capsys):
    first = tmp_path / "one"
    second = tmp_path / "two"
    ignored = tmp_path / "ignored"
    for path in (first, second, ignored):
        path.mkdir()
    (first / "state.json").write_text("{}")
    (second / "state.json").write_text("{}")
    visited = []
    monkeypatch.setattr(
        cli,
        "_resume_one",
        lambda run_dir, config: visited.append(Path(run_dir).name) or [],
    )
    assert main(["resume", "--all", "--root", str(tmp_path)]) == 0
    assert visited == ["one", "two"]
    assert "nothing to restart" in capsys.readouterr().out

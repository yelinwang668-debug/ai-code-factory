import json
import subprocess
import sys
import types
from dataclasses import dataclass
from pathlib import Path

import pytest

from ai_code_factory import cli
from ai_code_factory.cli import main, parser
from ai_code_factory.recovery import RunState, TaskState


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


def test_prepare_launch_base_merges_completed_dependencies(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "test@example.invalid"],
        check=True,
    )
    (repo / "base.txt").write_text("base\n")
    subprocess.run(["git", "-C", str(repo), "add", "base.txt"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "base"], check=True)
    base = subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True
    ).strip()
    dep = tmp_path / "dep"
    downstream = tmp_path / "downstream"
    subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "-qb", "dep", str(dep), base],
        check=True,
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "worktree",
            "add",
            "-qb",
            "downstream",
            str(downstream),
            base,
        ],
        check=True,
    )
    (dep / "dependency.txt").write_text("ready\n")
    subprocess.run(["git", "-C", str(dep), "add", "dependency.txt"], check=True)
    subprocess.run(["git", "-C", str(dep), "commit", "-qm", "dependency"], check=True)
    candidate = subprocess.check_output(
        ["git", "-C", str(dep), "rev-parse", "HEAD"], text=True
    ).strip()
    run = tmp_path / "run"
    (run / "dep").mkdir(parents=True)
    (run / "downstream").mkdir()
    result = run / "dep" / "RESULT.json"
    result.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "task_id": "dep",
                "status": "completed",
                "summary": "done",
                "candidate_commit": candidate,
                "changed_files": ["dependency.txt"],
                "verification": [],
                "risks": [],
            }
        )
    )
    (run / "manifest.json").write_text(
        json.dumps(
            {
                "tasks": [
                    {
                        "id": "dep",
                        "worktree": str(dep),
                        "task_file": str(run / "dep" / "TASK.md"),
                        "result_file": str(result),
                    },
                    {
                        "id": "downstream",
                        "worktree": str(downstream),
                        "task_file": str(run / "downstream" / "TASK.md"),
                        "result_file": str(run / "downstream" / "RESULT.json"),
                    },
                ]
            }
        )
    )
    state = RunState(
        "run",
        "plan.json",
        base,
        tasks={
            "dep": TaskState(status="completed", launch_base=base),
            "downstream": TaskState(status="prepared"),
        },
    )
    task = types.SimpleNamespace(id="downstream", depends_on=("dep",))

    launch_base = cli._prepare_launch_base(run, "downstream", task, state)

    assert (downstream / "dependency.txt").read_text() == "ready\n"
    assert launch_base == subprocess.check_output(
        ["git", "-C", str(downstream), "rev-parse", "HEAD"], text=True
    ).strip()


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

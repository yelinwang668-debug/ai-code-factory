from __future__ import annotations

import json

import pytest

from ai_code_factory.planning import (
    Plan,
    PlanValidationError,
    Task,
    find_write_conflicts,
    paths_overlap,
    read_plan,
    read_tasks,
    scaffold_fast_plan,
    topological_sort,
    validate_plan,
    write_plan,
)


def task(identifier: str, **kwargs: object) -> Task:
    return Task(
        id=identifier,
        title=kwargs.pop("title", f"Task {identifier}"),  # type: ignore[arg-type]
        instructions=kwargs.pop("instructions", f"Implement {identifier}"),  # type: ignore[arg-type]
        **kwargs,
    )


def plan(tasks: list[Task], mode: str = "parallel") -> Plan:
    return Plan(
        plan_id="example",
        request="Implement example",
        mode=mode,  # type: ignore[arg-type]
        base_commit="a" * 40,
        tasks=tasks,
        created_at="2026-07-23T00:00:00Z",
    )


def test_plan_round_trip_utf8(tmp_path) -> None:
    source = plan(
        [
            task("api", title="实现 API", write_paths=["src/api/"]),
            task("ui", depends_on=["api"], write_paths=["src/ui/"]),
        ]
    )
    path = tmp_path / "plan.json"
    write_plan(source, path)
    assert read_plan(path) == source
    assert "实现 API" in path.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("mode", "tasks"),
    [("fast", []), ("fast", [task("one"), task("two")]), ("parallel", [task("one")])],
)
def test_mode_task_count_is_strict(mode, tasks) -> None:
    with pytest.raises(PlanValidationError):
        validate_plan(plan(tasks, mode))


def test_dependency_references_and_cycles_are_rejected() -> None:
    with pytest.raises(PlanValidationError, match="unknown"):
        validate_plan(plan([task("a"), task("b", depends_on=["missing"])]))
    with pytest.raises(PlanValidationError, match="cycle"):
        validate_plan(
            plan([task("a", depends_on=["b"]), task("b", depends_on=["a"])])
        )


def test_topological_sort_is_stable() -> None:
    tasks = [
        task("first", depends_on=["base"]),
        task("peer"),
        task("base"),
        task("last", depends_on=["base"]),
    ]
    assert [item.id for item in topological_sort(tasks)] == [
        "peer",
        "base",
        "first",
        "last",
    ]


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        ("src/api", "src/api/", True),
        ("src", "src/api/login.py", True),
        ("src/api", "src/application", False),
    ],
)
def test_paths_overlap(left, right, expected) -> None:
    assert paths_overlap(left, right) is expected


def test_parallel_write_conflict_is_rejected_and_reported() -> None:
    tasks = [
        task("a", write_paths=["src/api"]),
        task("b", write_paths=["src/api/auth"]),
    ]
    assert find_write_conflicts(tasks) == [
        ("a", "src/api", "b", "src/api/auth")
    ]
    with pytest.raises(PlanValidationError, match="write path conflict"):
        validate_plan(plan(tasks))


def test_v1_task_input_is_upgraded(tmp_path) -> None:
    path = tmp_path / "tasks.json"
    path.write_text(
        json.dumps(
            [
                {
                    "id": "api",
                    "title": "API",
                    "instructions": "Build it",
                    "write_paths": [],
                    "verify": [],
                }
            ]
        ),
        encoding="utf-8",
    )
    loaded = read_tasks(path)
    assert loaded[0].schema_version == 2
    assert loaded[0].capabilities == []


def test_unknown_fields_and_bad_types_are_rejected(tmp_path) -> None:
    path = tmp_path / "plan.json"
    value = plan([task("one")], "fast").to_dict()
    value["surprise"] = True
    path.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(PlanValidationError, match="unknown fields"):
        read_plan(path)


def test_fast_scaffold_is_deterministic_and_valid() -> None:
    first = scaffold_fast_plan(
        "Implement user login",
        "b" * 40,
        created_at="2026-07-23T00:00:00Z",
    )
    second = scaffold_fast_plan(
        "Implement user login",
        "b" * 40,
        created_at="2026-07-23T00:00:00Z",
    )
    assert first == second
    assert first.mode == "fast"
    assert first.plan_id == "implement-user-login"
    assert len(first.tasks) == 1

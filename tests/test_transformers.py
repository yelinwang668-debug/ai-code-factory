from dataclasses import dataclass, field

import pytest

from ai_code_factory.transformers import (
    ClaudeCodeTransformer,
    CodexTransformer,
    GenericTransformer,
    transformer_for,
)


TASK = {
    "schema_version": 2,
    "id": "auth-api",
    "title": "Implement authentication API",
    "instructions": "Add the login endpoint.",
    "context": ["docs/architecture.md"],
    "write_paths": ["src/api/auth/", "tests/api/auth/"],
    "read_only_paths": ["src/domain/"],
    "depends_on": ["domain"],
    "capabilities": ["python"],
    "acceptance": ["Wrong passwords return HTTP 401"],
    "verify": ["pytest -q tests/api/auth"],
}


def test_generic_prompt_contains_complete_canonical_task():
    prompt = GenericTransformer().transform(TASK, "/tmp/run/auth-api/RESULT.json")

    for expected in (
        "auth-api",
        "Implement authentication API",
        "Add the login endpoint.",
        "docs/architecture.md",
        "src/api/auth/",
        "src/domain/",
        "domain",
        "Wrong passwords return HTTP 401",
        "pytest -q tests/api/auth",
        "/tmp/run/auth-api/RESULT.json",
        "candidate_commit",
        "changed_files",
    ):
        assert expected in prompt


@dataclass
class PlanningTask:
    id: str = "docs"
    title: str = "Update docs"
    instructions: str = "Clarify setup."
    context: list[str] = field(default_factory=list)
    write_paths: list[str] = field(default_factory=lambda: ["docs/"])
    read_only_paths: list[str] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)
    acceptance: list[str] = field(default_factory=lambda: ["Setup is clear"])
    verify: list[str] = field(default_factory=list)


def test_accepts_planning_task_model_and_is_callable():
    prompt = CodexTransformer()(PlanningTask(), "/absolute/RESULT.json")
    assert "Clarify setup." in prompt
    assert "Follow repository instruction files" in prompt


@pytest.mark.parametrize(
    ("runtime", "kind"),
    [
        (" CODEX ", CodexTransformer),
        ("claude", ClaudeCodeTransformer),
        ("claude-code", ClaudeCodeTransformer),
        ("generic", GenericTransformer),
        ("command", GenericTransformer),
    ],
)
def test_transformer_for(runtime, kind):
    assert isinstance(transformer_for(runtime), kind)


def test_transformer_for_rejects_unsupported_runtime():
    with pytest.raises(ValueError, match="unsupported runtime transformer: unknown"):
        transformer_for("unknown")


def test_requires_absolute_result_path():
    with pytest.raises(ValueError, match="RESULT path must be absolute"):
        GenericTransformer().transform(TASK, "RESULT.json")


def test_can_read_result_path_from_mapping():
    task = {**TASK, "result_file": "/tmp/RESULT.json"}
    assert "/tmp/RESULT.json" in GenericTransformer().transform(task)


@pytest.mark.parametrize("secret_key", ["token", "api_key", "private_key"])
def test_rejects_secret_fields_without_leaking_values(secret_key):
    secret = "highly-sensitive-value"
    with pytest.raises(ValueError) as error:
        GenericTransformer().transform(
            {**TASK, secret_key: secret}, "/tmp/RESULT.json"
        )
    assert secret not in str(error.value)


def test_unknown_fields_are_not_serialized():
    prompt = GenericTransformer().transform(
        {**TASK, "internal_metadata": "must-not-leak"}, "/tmp/RESULT.json"
    )
    assert "must-not-leak" not in prompt

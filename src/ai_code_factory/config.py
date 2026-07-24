"""Load and validate the small, dependency-free ``factory.yaml`` format."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .contracts import WorkerSpec


DEFAULT_CONFIG = """\
project:
  repo: .
  verify: []
execution:
  max_concurrency: 4
  max_attempts: 2
workers:
  - name: codex-local
    runtime: codex
    host: local
"""

_KEY_VALUE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):(?:\s+(.*))?$")
_SECRET_KEYS = re.compile(r"(?:^|_)(?:api_?key|password|secret|token|private_?key)$", re.I)


@dataclass(frozen=True)
class ProjectConfig:
    repo: Path
    verify: tuple[str, ...] = ()


@dataclass(frozen=True)
class ExecutionConfig:
    max_concurrency: int = 4
    max_attempts: int = 2
    logs_dir: Path | None = None


@dataclass(frozen=True)
class FactoryConfig:
    project: ProjectConfig
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)
    workers: tuple[WorkerSpec, ...] = ()


def _scalar(value: str) -> Any:
    value = value.strip()
    if not value:
        return {}
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        if value in {"null", "~"}:
            return None
        if value.lower() in {"true", "false"}:
            return value.lower() == "true"
        if re.fullmatch(r"-?[0-9]+", value):
            return int(value)
        if value[0:1] in {"'", '"'}:
            raise ValueError(f"invalid quoted value: {value}")
        # This deliberately supports plain strings, not YAML's implicit types.
        return value


def _parse_yaml(text: str) -> dict[str, Any]:
    """Parse mappings, lists, and scalars used by factory.yaml.

    This is intentionally not a general YAML parser: anchors, tags, block
    strings, and inline comments are rejected instead of being guessed.
    """

    root: dict[str, Any] = {}
    stack: list[tuple[int, Any]] = [(-1, root)]
    lines = text.splitlines()
    for number, raw in enumerate(lines, 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raise ValueError(f"line {number}: tabs are not allowed")
        indent = len(raw) - len(raw.lstrip(" "))
        if indent % 2:
            raise ValueError(f"line {number}: indentation must use two spaces")
        content = raw.strip()
        if " #" in content or content.startswith(("&", "*", "!")):
            raise ValueError(f"line {number}: unsupported YAML syntax")
        while stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1]

        if content.startswith("- "):
            if not isinstance(parent, list):
                raise ValueError(f"line {number}: list item in a mapping")
            item_text = content[2:].strip()
            match = _KEY_VALUE.fullmatch(item_text)
            if match:
                item: dict[str, Any] = {}
                parent.append(item)
                key, raw_value = match.groups()
                item[key] = _scalar(raw_value or "")
                stack.append((indent, item))
            else:
                parent.append(_scalar(item_text))
            continue

        match = _KEY_VALUE.fullmatch(content)
        if not match or not isinstance(parent, dict):
            raise ValueError(f"line {number}: expected key: value")
        key, raw_value = match.groups()
        if key in parent:
            raise ValueError(f"line {number}: duplicate key: {key}")
        if raw_value is None:
            # Determine whether the nested value is a list from the next
            # meaningful, more-indented line.
            nested: Any = {}
            for following in lines[number:]:
                if not following.strip() or following.lstrip().startswith("#"):
                    continue
                next_indent = len(following) - len(following.lstrip(" "))
                if next_indent > indent and following.strip().startswith("- "):
                    nested = []
                break
            parent[key] = nested
            stack.append((indent, nested))
        else:
            parent[key] = _scalar(raw_value)
    return root


def _reject_secrets(value: Any, path: str = "") -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else str(key)
            if _SECRET_KEYS.search(str(key)) and not str(key).lower().endswith("_env"):
                raise ValueError(
                    f"{child_path}: secret values are forbidden; store an environment variable name"
                )
            _reject_secrets(child, child_path)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _reject_secrets(child, f"{path}[{index}]")


def _string_list(value: Any, label: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{label} must be a string array")
    return tuple(value)


def parse_config(data: dict[str, Any], *, base_dir: Path = Path(".")) -> FactoryConfig:
    if not isinstance(data, dict):
        raise ValueError("configuration root must be an object")
    _reject_secrets(data)
    project = data.get("project")
    if not isinstance(project, dict):
        raise ValueError("project must be an object")
    repo_value = project.get("repo")
    if not isinstance(repo_value, str) or not repo_value.strip():
        raise ValueError("project.repo is required")
    repo = Path(repo_value).expanduser()
    if not repo.is_absolute():
        repo = base_dir / repo
    verify = _string_list(project.get("verify", []), "project.verify")

    execution = data.get("execution", {})
    if not isinstance(execution, dict):
        raise ValueError("execution must be an object")
    concurrency = execution.get("max_concurrency", 4)
    if not isinstance(concurrency, int) or isinstance(concurrency, bool) or concurrency < 1:
        raise ValueError("execution.max_concurrency must be a positive integer")
    max_attempts = execution.get("max_attempts", 2)
    if (
        not isinstance(max_attempts, int)
        or isinstance(max_attempts, bool)
        or max_attempts < 1
    ):
        raise ValueError("execution.max_attempts must be a positive integer")
    logs_value = execution.get("logs_dir")
    if logs_value is not None and not isinstance(logs_value, str):
        raise ValueError("execution.logs_dir must be a string")
    logs_dir = Path(logs_value).expanduser() if logs_value else None
    if logs_dir is not None and not logs_dir.is_absolute():
        logs_dir = base_dir / logs_dir

    raw_workers = data.get("workers", [])
    if not isinstance(raw_workers, list):
        raise ValueError("workers must be an array")
    workers: list[WorkerSpec] = []
    names: set[str] = set()
    for index, item in enumerate(raw_workers):
        if not isinstance(item, dict):
            raise ValueError(f"workers[{index}] must be an object")
        name, runtime = item.get("name"), item.get("runtime")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"workers[{index}].name is required")
        if name in names:
            raise ValueError(f"duplicate worker name: {name}")
        if not isinstance(runtime, str) or not runtime.strip():
            raise ValueError(f"workers[{index}].runtime is required")
        host, model = item.get("host", "local"), item.get("model")
        if not isinstance(host, str) or not host:
            raise ValueError(f"workers[{index}].host must be a string")
        if model is not None and not isinstance(model, str):
            raise ValueError(f"workers[{index}].model must be a string")
        command = _string_list(item.get("command", []), f"workers[{index}].command")
        capabilities = _string_list(
            item.get("capabilities", []), f"workers[{index}].capabilities"
        )
        workers.append(WorkerSpec(name, runtime, host, model, command, capabilities))
        names.add(name)
    return FactoryConfig(
        ProjectConfig(repo.resolve(), verify),
        ExecutionConfig(
            concurrency,
            max_attempts,
            logs_dir.resolve() if logs_dir else None,
        ),
        tuple(workers),
    )


def load_config(path: str | Path = "factory.yaml") -> FactoryConfig:
    config_path = Path(path).expanduser().resolve()
    text = config_path.read_text(encoding="utf-8")
    try:
        raw = json.loads(text)
    except json.JSONDecodeError:
        raw = _parse_yaml(text)
    return parse_config(raw, base_dir=config_path.parent)


def init_config(path: str | Path = "factory.yaml") -> Path:
    target = Path(path).expanduser()
    if target.exists():
        raise ValueError(f"configuration already exists: {target}")
    target.write_text(DEFAULT_CONFIG, encoding="utf-8")
    return target.resolve()

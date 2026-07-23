from __future__ import annotations

import os
from collections.abc import Mapping, Sequence


def validate_command(command: Sequence[str]) -> tuple[str, ...]:
    argv = tuple(command)
    if not argv:
        raise ValueError("command must not be empty")
    if any(not isinstance(argument, str) for argument in argv):
        raise TypeError("every command argument must be a string")
    if not argv[0]:
        raise ValueError("command executable must not be empty")
    return argv


def build_environment(
    environment: Mapping[str, str] | None, *, inherit_environment: bool
) -> dict[str, str]:
    result = dict(os.environ) if inherit_environment else {}
    if environment:
        result.update(environment)
    return result

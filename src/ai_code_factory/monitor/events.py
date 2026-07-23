"""Validated, append-only worker events for the desktop monitor."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping


ALLOWED_PHASES = frozenset(
    {"reading", "implementing", "verifying", "committing", "completed", "blocked"}
)
_SECRET_KEY = re.compile(
    r"(?:secret|password|passwd|token|api[_-]?key|private[_-]?key|credential)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Event:
    """The stable Event v1 wire representation."""

    time: str
    phase: str
    message: str
    schema_version: int = 1

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "time": self.time,
            "phase": self.phase,
            "message": self.message,
        }


EventV1 = Event


def _has_secret_field(value: object) -> bool:
    if isinstance(value, Mapping):
        return any(
            _SECRET_KEY.search(str(key)) is not None or _has_secret_field(item)
            for key, item in value.items()
        )
    if isinstance(value, (list, tuple)):
        return any(_has_secret_field(item) for item in value)
    return False


def _valid_time(value: object) -> bool:
    if not isinstance(value, str) or not value or value != value.strip():
        return False
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def validate_event(event: Event | Mapping[str, Any]) -> Event:
    """Validate and normalize one Event v1 value.

    Unknown fields are rejected, with a distinct error for secret-like fields.
    """

    raw = asdict(event) if isinstance(event, Event) else dict(event)
    if _has_secret_field(raw):
        raise ValueError("event must not contain secret fields")
    allowed = {"schema_version", "time", "phase", "message"}
    unknown = set(raw) - allowed
    if unknown:
        raise ValueError(f"unknown event field: {sorted(unknown)[0]}")
    if raw.get("schema_version", 1) != 1:
        raise ValueError("schema_version must be 1")
    if not _valid_time(raw.get("time")):
        raise ValueError("event time must be an ISO 8601 timestamp with timezone")
    phase = raw.get("phase")
    if not isinstance(phase, str) or phase not in ALLOWED_PHASES:
        raise ValueError(f"invalid event phase: {phase!r}")
    message = raw.get("message")
    if not isinstance(message, str) or not message or len(message) > 240:
        raise ValueError("event message must contain 1 to 240 characters")
    return Event(time=raw["time"], phase=phase, message=message)


def append_event(
    path: str | Path,
    event: Event | Mapping[str, Any] | None = None,
    *,
    time: str | None = None,
    phase: str | None = None,
    message: str | None = None,
    **fields: object,
) -> Event:
    """Atomically append one compact UTF-8 JSON line.

    ``path`` may name ``EVENTS.jsonl`` or its containing task directory.
    A regular file opened with ``O_APPEND`` plus a single ``os.write`` prevents
    concurrent writers from overwriting one another or interleaving fragments.
    """

    if event is not None and any(value is not None for value in (time, phase, message)):
        raise ValueError("provide either event or event fields, not both")
    raw: Mapping[str, Any]
    if event is None:
        raw = {"time": time, "phase": phase, "message": message, **fields}
    elif fields:
        raw = {**(event.to_dict() if isinstance(event, Event) else event), **fields}
    else:
        raw = event.to_dict() if isinstance(event, Event) else event
    validated = validate_event(raw)
    target = Path(path)
    if target.name != "EVENTS.jsonl":
        target = target / "EVENTS.jsonl"
    target.parent.mkdir(parents=True, exist_ok=True)
    line = (
        json.dumps(validated.to_dict(), ensure_ascii=False, separators=(",", ":"))
        + "\n"
    ).encode("utf-8")
    flags = os.O_APPEND | os.O_CREAT | os.O_WRONLY
    descriptor = os.open(target, flags, 0o600)
    try:
        written = os.write(descriptor, line)
        if written != len(line):
            raise OSError("short event append")
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    return validated


__all__ = ["ALLOWED_PHASES", "Event", "EventV1", "append_event", "validate_event"]

"""Terminal table and watch support for AI Code Factory run state."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import TextIO

from ai_code_factory.contracts import WorkerRecord


_STATE_FILENAMES = ("workers.json", "state.json", "run.json")


def _state_file(path: str | Path) -> Path:
    candidate = Path(path).expanduser()
    if candidate.is_dir():
        for name in _STATE_FILENAMES:
            state_file = candidate / name
            if state_file.is_file():
                return state_file
        raise FileNotFoundError(
            f"no worker state file in {candidate} "
            f"(expected one of {', '.join(_STATE_FILENAMES)})"
        )
    return candidate


def load_worker_records(path: str | Path) -> list[WorkerRecord]:
    """Load worker records from a run directory or JSON state file.

    Accepted top-level shapes are a record, a list of records, or an object
    containing a ``workers`` list. This keeps the UI independent of state-file
    envelope details while retaining the shared WorkerRecord contract.
    """

    state_file = _state_file(path)
    with state_file.open(encoding="utf-8") as handle:
        value = json.load(handle)
    if isinstance(value, dict) and "workers" in value:
        value = value["workers"]
    elif isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        raise ValueError("worker state JSON must be a record, list, or workers object")
    try:
        return [WorkerRecord.from_dict(item) for item in value]
    except (TypeError, KeyError) as exc:
        raise ValueError(f"invalid worker record in {state_file}: {exc}") from exc


def elapsed_seconds(record: WorkerRecord, now: datetime | None = None) -> int | None:
    if not record.started_at:
        return None
    try:
        started = datetime.fromisoformat(record.started_at.replace("Z", "+00:00"))
        end = (
            datetime.fromisoformat(record.finished_at.replace("Z", "+00:00"))
            if record.finished_at
            else (now or datetime.now(timezone.utc))
        )
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        return max(0, int((end - started).total_seconds()))
    except ValueError:
        return None


def format_duration(seconds: int | None) -> str:
    if seconds is None:
        return "-"
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:d}:{minutes:02d}:{seconds:02d}"


def _cell(value: object) -> str:
    text = "-" if value is None or value == "" else str(value)
    return " ".join(text.split())


def render_table(
    records: list[WorkerRecord], *, now: datetime | None = None
) -> str:
    """Render worker state as a stable, dependency-free terminal table."""

    headers = ("WORKER", "STATUS", "TASK", "RUNTIME", "PID", "ELAPSED", "MESSAGE")
    rows = [
        (
            _cell(record.worker_id),
            _cell(record.status),
            _cell(record.task_id),
            _cell(record.runtime),
            _cell(record.pid),
            format_duration(elapsed_seconds(record, now)),
            _cell(record.message),
        )
        for record in records
    ]
    widths = [
        max(len(headers[index]), *(len(row[index]) for row in rows))
        for index in range(len(headers))
    ]

    def line(row: tuple[str, ...]) -> str:
        return "  ".join(value.ljust(widths[index]) for index, value in enumerate(row)).rstrip()

    separator = tuple("-" * width for width in widths)
    return "\n".join([line(headers), line(separator), *(line(row) for row in rows)])


def watch(
    path: str | Path,
    *,
    interval: float = 1.0,
    output: TextIO = sys.stdout,
    iterations: int | None = None,
) -> None:
    """Continuously redraw worker state until interrupted.

    ``iterations`` is primarily useful to callers embedding the watch and to
    deterministic tests; ``None`` means run indefinitely.
    """

    if interval < 0:
        raise ValueError("interval must be non-negative")
    count = 0
    try:
        while iterations is None or count < iterations:
            records = load_worker_records(path)
            output.write("\x1b[2J\x1b[H")
            output.write(render_table(records))
            output.write("\n")
            output.flush()
            count += 1
            if iterations is None or count < iterations:
                time.sleep(interval)
    except KeyboardInterrupt:
        return


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Display AI Code Factory worker state")
    parser.add_argument("state", help="run directory or worker state JSON")
    parser.add_argument("-w", "--watch", action="store_true", help="refresh continuously")
    parser.add_argument(
        "-i", "--interval", type=float, default=1.0, help="watch refresh interval"
    )
    args = parser.parse_args(argv)
    if args.watch:
        watch(args.state, interval=args.interval)
    else:
        print(render_table(load_worker_records(args.state)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

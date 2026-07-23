"""Bounded project and run discovery."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path


def default_roots(extra_roots: Iterable[str | Path] = ()) -> tuple[Path, ...]:
    """Return the conventional project root followed by configured roots."""
    values = [Path.home() / "Projects", *(Path(item).expanduser() for item in extra_roots)]
    result: list[Path] = []
    for value in values:
        path = value.absolute()
        if path not in result:
            result.append(path)
    return tuple(result)


def discover_projects(
    roots: Iterable[str | Path] | None = None,
) -> tuple[Path, ...]:
    """Find direct child repositories containing an AICF runs directory.

    Discovery deliberately does not recurse: a large home or mounted filesystem
    must not turn a monitor refresh into an unbounded tree walk.
    """
    found: set[Path] = set()
    for root in default_roots() if roots is None else roots:
        parent = Path(root).expanduser()
        try:
            children = parent.iterdir()
            for child in children:
                if child.is_dir() and (child / ".ai-code-factory" / "runs").is_dir():
                    found.add(child.absolute())
        except OSError:
            continue
    return tuple(sorted(found, key=lambda item: (item.name.casefold(), str(item))))


def discover_runs(project: str | Path) -> tuple[Path, ...]:
    """Return direct run directories for *project*, newest first."""
    runs_root = Path(project).expanduser() / ".ai-code-factory" / "runs"
    found: list[tuple[int, str, Path]] = []
    try:
        for child in runs_root.iterdir():
            if not child.is_dir():
                continue
            if not any(
                (child / name).is_file()
                for name in ("manifest.json", "state.json", "workers.json")
            ):
                continue
            try:
                modified = child.stat().st_mtime_ns
            except OSError:
                modified = 0
            found.append((modified, child.name, child.absolute()))
    except OSError:
        return ()
    return tuple(path for _, _, path in sorted(found, key=lambda item: (-item[0], item[1])))

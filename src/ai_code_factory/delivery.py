"""Safe final assembly of completed worker candidates."""

from __future__ import annotations

import json
import os
import re
import subprocess
import uuid
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

from .coordinator import read_manifest, validate_result
from .planning import load_plan, topological_sort
from .recovery import load_run_state


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        text=True,
        capture_output=True,
        check=False,
    )
    if check and result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"git {' '.join(args)} failed: {detail}")
    return result


def _write_json(path: Path, value: dict[str, Any]) -> None:
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _within(path: str, roots: Iterable[str]) -> bool:
    candidate = PurePosixPath(path)
    for raw in roots:
        root = PurePosixPath(raw.rstrip("/"))
        if root.parts and (candidate == root or root in candidate.parents):
            return True
    return False


def _changed_files(repo: Path, base: str, candidate: str) -> tuple[str, ...]:
    output = _git(repo, "diff", "--name-only", "-z", base, candidate, "--").stdout
    return tuple(sorted(path for path in output.split("\0") if path))


def _candidate_commits(repo: Path, base: str, candidate: str) -> tuple[str, ...]:
    if _git(repo, "cat-file", "-e", f"{candidate}^{{commit}}", check=False).returncode:
        raise ValueError(f"candidate commit is unavailable: {candidate}")
    if _git(repo, "merge-base", "--is-ancestor", base, candidate, check=False).returncode:
        raise ValueError(f"candidate {candidate} does not descend from launch base {base}")
    output = _git(
        repo,
        "rev-list",
        "--reverse",
        "--first-parent",
        f"{base}..{candidate}",
    ).stdout
    commits = tuple(line for line in output.splitlines() if line)
    if not commits:
        raise ValueError(f"candidate {candidate} contains no task commits")
    return commits


def _report(
    *,
    run_id: str,
    status: str,
    branch: str,
    worktree: Path,
    applied_commits: list[str],
    verification: list[dict[str, Any]],
    final_commit: str = "",
    message: str = "",
    applied_to_project: bool = False,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "run_id": run_id,
        "status": status,
        "branch": branch,
        "worktree": str(worktree),
        "applied_commits": applied_commits,
        "verification": verification,
        "final_commit": final_commit,
        "applied_to_project": applied_to_project,
        "message": message,
    }


def deliver(
    run_dir: str | Path,
    repo: str | Path,
    commands: Iterable[str],
    *,
    apply: bool = False,
) -> dict[str, Any]:
    """Assemble candidates in an isolated branch, verify, and optionally fast-forward."""
    root = Path(run_dir).resolve()
    project = Path(repo).resolve()
    manifest = read_manifest(root)
    state = load_run_state(root)
    plan = load_plan(state.plan_file)
    if project != Path(manifest["repo"]).resolve():
        raise ValueError("delivery repo does not match the prepared run")
    if state.base_commit != manifest["base_commit"] or plan.base_commit != state.base_commit:
        raise ValueError("plan, run state, and manifest base commits do not match")

    report_path = root / "DELIVERY.json"
    if report_path.is_file():
        previous = json.loads(report_path.read_text(encoding="utf-8"))
        if (
            isinstance(previous, dict)
            and previous.get("status") == "completed"
            and isinstance(previous.get("final_commit"), str)
            and _git(
                project,
                "cat-file",
                "-e",
                f"{previous['final_commit']}^{{commit}}",
                check=False,
            ).returncode
            == 0
        ):
            return previous

    manifest_by_id = {item["id"]: item for item in manifest["tasks"]}
    ordered = topological_sort(plan.tasks)
    candidates: list[tuple[str, tuple[str, ...]]] = []
    for task in ordered:
        item = manifest_by_id[task.id]
        result = validate_result(
            json.loads(Path(item["result_file"]).read_text(encoding="utf-8")),
            task.id,
        )
        if result["status"] != "completed":
            raise ValueError(f"task {task.id} is not completed")
        candidate = result["candidate_commit"]
        launch_base = state.tasks[task.id].launch_base or state.base_commit
        changed = _changed_files(project, launch_base, candidate)
        if task.write_paths and any(
            not _within(path, task.write_paths) for path in changed
        ):
            outside = next(path for path in changed if not _within(path, task.write_paths))
            raise ValueError(f"task {task.id} changed path outside its write set: {outside}")
        candidates.append(
            (task.id, _candidate_commits(project, launch_base, candidate))
        )

    safe_run = re.sub(r"[^A-Za-z0-9._-]+", "-", state.run_id).strip("-") or "run"
    branch = f"ai-factory/delivery/{safe_run}"
    delivery_root = project.parent / ".ai-code-factory-deliveries" / project.name
    worktree = delivery_root / safe_run
    delivery_root.mkdir(parents=True, exist_ok=True)
    if worktree.exists() or _git(
        project, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}", check=False
    ).returncode == 0:
        raise ValueError(f"delivery target already exists: {branch}")
    _git(project, "worktree", "add", "-b", branch, str(worktree), state.base_commit)

    applied_commits: list[str] = []
    verification: list[dict[str, Any]] = []
    try:
        for task_id, commits in candidates:
            for commit in commits:
                picked = _git(worktree, "cherry-pick", commit, check=False)
                if picked.returncode:
                    _git(worktree, "cherry-pick", "--abort", check=False)
                    report = _report(
                        run_id=state.run_id,
                        status="integration_failed",
                        branch=branch,
                        worktree=worktree,
                        applied_commits=applied_commits,
                        verification=verification,
                        message=(
                            f"task {task_id}: "
                            f"{picked.stderr.strip() or picked.stdout.strip()}"
                        ),
                    )
                    _write_json(report_path, report)
                    return report
                applied_commits.append(commit)

        for command in commands:
            from .integration import verify

            outcome = verify(worktree, (command,))[0]
            verification.append({"command": outcome[0], "exit_code": outcome[1]})
            if outcome[1] != 0:
                report = _report(
                    run_id=state.run_id,
                    status="verification_failed",
                    branch=branch,
                    worktree=worktree,
                    applied_commits=applied_commits,
                    verification=verification,
                    final_commit=_git(worktree, "rev-parse", "HEAD").stdout.strip(),
                    message=f"verification failed: {command}",
                )
                _write_json(report_path, report)
                return report

        final_commit = _git(worktree, "rev-parse", "HEAD").stdout.strip()
        applied_to_project = False
        if apply:
            if _git(project, "status", "--porcelain").stdout.strip():
                raise ValueError("project worktree must be clean before --apply")
            current = _git(project, "rev-parse", "HEAD").stdout.strip()
            if current != state.base_commit:
                raise ValueError("project HEAD moved since the run was prepared")
            _git(project, "merge", "--ff-only", branch)
            applied_to_project = True
        report = _report(
            run_id=state.run_id,
            status="completed",
            branch=branch,
            worktree=worktree,
            applied_commits=applied_commits,
            verification=verification,
            final_commit=final_commit,
            applied_to_project=applied_to_project,
            message="delivery completed",
        )
        _write_json(report_path, report)
        return report
    except Exception as error:
        report = _report(
            run_id=state.run_id,
            status="delivery_blocked",
            branch=branch,
            worktree=worktree,
            applied_commits=applied_commits,
            verification=verification,
            message=str(error),
        )
        _write_json(report_path, report)
        raise

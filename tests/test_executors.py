import json
import os
from pathlib import Path

import pytest

from ai_code_factory.executors import LocalExecutor, SSHExecutor


def _fake_executable(tmp_path: Path) -> Path:
    executable = tmp_path / "fake executable"
    executable.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "print(json.dumps({'argv': sys.argv[1:], 'cwd': os.getcwd(), "
        "'boundary': os.environ.get('AICF_TEST_BOUNDARY'), "
        "'leaked': os.environ.get('AICF_SHOULD_NOT_LEAK')}))\n",
        encoding="utf-8",
    )
    executable.chmod(0o755)
    return executable


def test_local_executor_preserves_argv_cwd_and_environment_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _fake_executable(tmp_path)
    cwd = tmp_path / "working directory"
    cwd.mkdir()
    monkeypatch.setenv("AICF_SHOULD_NOT_LEAK", "secret")
    supplied = {"AICF_TEST_BOUNDARY": "visible"}

    result = LocalExecutor(inherit_environment=False).run(
        (str(fake), "one argument", "$(not-a-shell)"),
        cwd=cwd,
        env=supplied,
        check=True,
        capture_output=True,
    )

    payload = json.loads(result.stdout)
    assert payload == {
        "argv": ["one argument", "$(not-a-shell)"],
        "cwd": str(cwd),
        "boundary": "visible",
        "leaked": None,
    }
    assert supplied == {"AICF_TEST_BOUNDARY": "visible"}
    assert os.environ["AICF_SHOULD_NOT_LEAK"] == "secret"


def test_local_executor_rejects_invalid_commands(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="empty"):
        LocalExecutor().run((), cwd=tmp_path)
    with pytest.raises(TypeError, match="string"):
        LocalExecutor().run(("echo", 3), cwd=tmp_path)  # type: ignore[arg-type]


def test_ssh_executor_uses_alias_and_quotes_remote_values() -> None:
    executor = SSHExecutor("build-box")
    assert executor.command(
        ("agent", "argument with spaces", "$(literal)"),
        cwd="/srv/work tree",
    ) == (
        "ssh",
        "build-box",
        "--",
        "cd '/srv/work tree' && exec agent 'argument with spaces' '$(literal)'",
    )


@pytest.mark.parametrize("host", ["", "-oProxyCommand=bad", "two hosts"])
def test_ssh_executor_rejects_values_that_are_not_plain_aliases(host: str) -> None:
    with pytest.raises(ValueError, match="alias"):
        SSHExecutor(host)


def test_ssh_run_invokes_fake_ssh_with_local_environment_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_ssh = _fake_executable(tmp_path)
    monkeypatch.setenv("AICF_SHOULD_NOT_LEAK", "secret")
    result = SSHExecutor(
        "configured-host",
        executable=str(fake_ssh),
        inherit_environment=False,
    ).run(
        ("worker", "--task", "/remote/TASK.md"),
        cwd="/remote/worktree",
        env={"AICF_TEST_BOUNDARY": "ssh-visible"},
        check=True,
        capture_output=True,
    )

    payload = json.loads(result.stdout)
    assert payload["argv"] == [
        "configured-host",
        "--",
        "cd /remote/worktree && exec worker --task /remote/TASK.md",
    ]
    assert payload["boundary"] == "ssh-visible"
    assert payload["leaked"] is None

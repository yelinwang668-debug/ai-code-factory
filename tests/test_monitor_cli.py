import pytest

from ai_code_factory.cli import parser


def test_monitor_parser_modes():
    args = parser().parse_args(["monitor", "--run-dir", "run", "--control", "--detach"])
    assert args.run_dir == "run"
    assert args.control is True
    assert args.detach is True
    terminal = parser().parse_args(["monitor", "--run-dir", "run", "--terminal"])
    assert terminal.terminal is True
    for operation in ("install", "uninstall", "status"):
        assert parser().parse_args(["monitor", operation]).monitor_command == operation


def test_monitor_repo_and_run_dir_are_mutually_exclusive():
    with pytest.raises(SystemExit):
        parser().parse_args(["monitor", "--repo", ".", "--run-dir", "run"])

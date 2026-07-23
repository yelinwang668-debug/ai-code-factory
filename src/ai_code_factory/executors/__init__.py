"""Local and SSH command execution without local shell interpolation."""

from .local import LocalExecutor
from .ssh import SSHExecutor

__all__ = ["LocalExecutor", "SSHExecutor"]

"""Desktop monitor process launching and single-instance support."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO


class LauncherError(RuntimeError):
    """A user-actionable monitor startup error."""


@dataclass(frozen=True)
class RuntimePaths:
    root: Path
    pid: Path
    socket: Path
    log: Path


def runtime_paths(
    environ: Mapping[str, str] | None = None, *, home: Path | None = None
) -> RuntimePaths:
    """Return the monitor's private XDG state paths."""
    env = os.environ if environ is None else environ
    base = env.get("XDG_STATE_HOME")
    state_home = Path(base).expanduser() if base else (home or Path.home()) / ".local/state"
    root = state_home / "ai-code-factory"
    return RuntimePaths(root, root / "monitor.pid", root / "monitor.sock", root / "monitor.log")


def check_environment(
    environ: Mapping[str, str] | None = None,
    *,
    tkinter_loader: Callable[[], object] | None = None,
) -> None:
    """Raise a precise diagnostic when a desktop monitor cannot be created."""
    env = os.environ if environ is None else environ
    if not (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")):
        raise LauncherError(
            "No graphical session found: DISPLAY and WAYLAND_DISPLAY are both unset."
        )
    if not env.get("DBUS_SESSION_BUS_ADDRESS"):
        raise LauncherError(
            "No desktop session bus found: DBUS_SESSION_BUS_ADDRESS is unset."
        )
    if tkinter_loader is None:
        def tkinter_loader() -> object:
            import tkinter  # Lazy: package imports must work without Tk.

            return tkinter
    try:
        tkinter_loader()
    except (ImportError, ModuleNotFoundError) as exc:
        raise LauncherError(
            "Tkinter is not installed; install the Python Tk package for your OS."
        ) from exc


def send_command(socket_path: Path, command: str = "show", *, timeout: float = 0.5) -> bool:
    """Send a command to an existing instance, returning False for stale sockets."""
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    client.settimeout(timeout)
    try:
        client.connect(str(socket_path))
        client.sendall((command + "\n").encode("ascii"))
        return client.recv(16).strip() == b"ok"
    except (FileNotFoundError, ConnectionRefusedError, socket.timeout, OSError):
        return False
    finally:
        client.close()


class SingleInstance:
    """Own the monitor PID/socket files and receive ``show``/``quit`` messages."""

    def __init__(
        self,
        paths: RuntimePaths,
        handler: Callable[[str], None],
    ) -> None:
        self.paths = paths
        self.handler = handler
        self._server: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._owns_instance = False

    def acquire(self) -> bool:
        """Acquire ownership, or notify the already-running instance."""
        self.paths.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if send_command(self.paths.socket, "show"):
            # During a service restart the old process may acknowledge while
            # already shutting down.  Give it a short hand-off window.
            deadline = time.monotonic() + 0.3
            while time.monotonic() < deadline:
                time.sleep(0.05)
                if send_command(self.paths.socket, "ping"):
                    continue
                break
            else:
                return False
        self._remove_stale_files()
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            server.bind(str(self.paths.socket))
            os.chmod(self.paths.socket, 0o600)
            server.listen(4)
            server.settimeout(0.2)
        except BaseException:
            server.close()
            raise
        self.paths.pid.write_text(f"{os.getpid()}\n", encoding="ascii")
        self._server = server
        self._owns_instance = True
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()
        return True

    def _remove_stale_files(self) -> None:
        for path in (self.paths.socket, self.paths.pid):
            try:
                path.unlink()
            except FileNotFoundError:
                pass

    def _serve(self) -> None:
        assert self._server is not None
        while not self._stop.is_set():
            try:
                connection, _ = self._server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with connection:
                try:
                    command = connection.recv(64).decode("ascii", "ignore").strip()
                except OSError:
                    continue
                if command in {"show", "quit", "ping"}:
                    if command != "ping":
                        self.handler(command)
                    try:
                        connection.sendall(b"ok\n")
                    except OSError:
                        pass

    def close(self) -> None:
        if not self._owns_instance:
            return
        self._stop.set()
        if self._server is not None:
            self._server.close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=1)
            self._thread = None
        self._remove_stale_files()
        self._owns_instance = False

    def __enter__(self) -> SingleInstance:
        if not self.acquire():
            raise LauncherError("The monitor is already running; sent it a show request.")
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def detach(
    argv: Sequence[str],
    *,
    paths: RuntimePaths | None = None,
    popen: Callable[..., subprocess.Popen[bytes]] = subprocess.Popen,
) -> subprocess.Popen[bytes]:
    """Start an independent monitor process without involving a shell."""
    target = paths or runtime_paths()
    target.root.mkdir(parents=True, exist_ok=True, mode=0o700)
    log: BinaryIO = target.log.open("ab", buffering=0)
    try:
        return popen(
            list(argv),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
            shell=False,
        )
    finally:
        log.close()


def detach_monitor(
    arguments: Sequence[str] = (),
    **kwargs: object,
) -> subprocess.Popen[bytes]:
    """Detach the installed ``aicf monitor`` entry point."""
    return detach([sys.executable, "-m", "ai_code_factory.cli", "monitor", *arguments], **kwargs)


def launch_terminal_monitor(
    run_dir: str | Path,
    *,
    executable: str | Path | None = None,
    which: Callable[[str], str | None] = shutil.which,
    popen: Callable[..., subprocess.Popen[bytes]] = subprocess.Popen,
) -> subprocess.Popen[bytes]:
    """Open a visible terminal running ``aicf watch`` without a shell."""
    run = str(Path(run_dir).expanduser().resolve())
    watch = [
        str(executable or sys.executable),
        "-m",
        "ai_code_factory.cli",
        "watch",
        "--run-dir",
        run,
    ]
    if terminal := which("ptyxis"):
        argv = [
            terminal,
            "--new-window",
            "--maximize",
            "--title",
            "AI Code Factory",
            "--",
            *watch,
        ]
    elif terminal := which("gnome-terminal"):
        argv = [terminal, "--title", "AI Code Factory", "--", *watch]
    elif terminal := which("x-terminal-emulator"):
        argv = [terminal, "-T", "AI Code Factory", "-e", *watch]
    else:
        raise LauncherError(
            "No supported desktop terminal found (ptyxis, gnome-terminal, x-terminal-emulator)."
        )
    return popen(argv, stdin=subprocess.DEVNULL, start_new_session=True, close_fds=True)


# Backwards-friendly descriptive aliases for callers.
state_paths = runtime_paths
validate_environment = check_environment
send_to_existing = send_command

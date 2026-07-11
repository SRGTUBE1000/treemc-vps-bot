"""Manage SSHX processes for per-user workspaces."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from config import AppConfig
from utils.helpers import read_json, tail_lines, utcnow_iso, write_json


URL_PATTERN = re.compile(r"https://sshx\.io/\S+")


@dataclass(slots=True)
class SSHXConnection:
    """Represents the current SSHX connection state."""

    url: str | None
    pid: int | None
    status: str
    started_at: str | None
    stopped_at: str | None
    last_exit_code: int | None


class SSHXStartupError(RuntimeError):
    """Raised when SSHX fails to produce a usable session URL."""


class SSHXManager:
    """Lifecycle controller for a single user's SSHX process."""

    def __init__(
        self,
        config: AppConfig,
        user_id: int,
        workspace_root: Path,
        home_path: Path,
        files_path: Path,
        logs_path: Path,
        metadata_path: Path,
    ) -> None:
        self.config = config
        self.user_id = user_id
        self.workspace_root = workspace_root
        self.home_path = home_path
        self.files_path = files_path
        self.logs_path = logs_path
        self.metadata_path = metadata_path
        self.command_log_path = logs_path / "commands.log"
        self.sshx_log_path = logs_path / "sshx.log"
        self.launcher_path = home_path / ".treemc-shell"
        self._process: asyncio.subprocess.Process | None = None
        self._stream_tasks: list[asyncio.Task[None]] = []
        self._monitor_task: asyncio.Task[None] | None = None
        self._startup_event = asyncio.Event()
        self._logger = logging.getLogger("treemc.sshx")

    async def create(self) -> None:
        """Ensure the workspace layout and shell launcher exist."""
        for path in (
            self.workspace_root,
            self.home_path,
            self.files_path,
            self.logs_path,
        ):
            path.mkdir(parents=True, exist_ok=True)

        launcher = (
            "#!/usr/bin/env bash\n"
            f"export TREE_MC_REAL_SHELL=\"${{TREE_MC_REAL_SHELL:-/bin/bash}}\"\n"
            f"exec \"{sys.executable}\" \"{self.config.root_path / 'restricted_shell.py'}\" "
            f"--workspace \"{self.home_path}\" --log-file \"{self.command_log_path}\" "
            f"--user-id \"{self.user_id}\" --shell \"${{TREE_MC_REAL_SHELL}}\"\n"
        )
        self.launcher_path.write_text(launcher, encoding="utf-8")
        if os.name != "nt":
            self.launcher_path.chmod(0o755)

        if not self.metadata_path.exists():
            self._write_metadata(
                {
                    "user_id": self.user_id,
                    "workspace_root": str(self.workspace_root),
                    "home_path": str(self.home_path),
                    "files_path": str(self.files_path),
                    "logs_path": str(self.logs_path),
                    "pid": None,
                    "status": "created",
                    "sshx_url": None,
                    "created_at": utcnow_iso(),
                    "started_at": None,
                    "stopped_at": None,
                    "last_exit_code": None,
                }
            )

    async def start(self) -> SSHXConnection:
        """Launch SSHX and wait until it prints a session URL."""
        if await self.is_running():
            return self.get_connection()

        await self.create()
        self._startup_event = asyncio.Event()
        metadata = self._read_metadata()
        self._append_sshx_log(
            f"{utcnow_iso()} | INFO | Launching SSHX with cwd={self.home_path}\n"
        )

        env = os.environ.copy()
        env["HOME"] = str(self.home_path)
        env["USER"] = str(self.user_id)
        env["SHELL"] = str(self.launcher_path)
        env.setdefault("TREE_MC_REAL_SHELL", "/bin/bash")
        env["TREE_MC_WORKSPACE"] = str(self.home_path)

        kwargs: dict[str, object] = {
            "cwd": str(self.home_path),
            "env": env,
            "stdout": asyncio.subprocess.PIPE,
            "stderr": asyncio.subprocess.PIPE,
            "stdin": asyncio.subprocess.DEVNULL,
        }
        if os.name == "nt":
            creationflags = 0
            if hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP"):
                creationflags |= subprocess.CREATE_NEW_PROCESS_GROUP
            kwargs["creationflags"] = creationflags
        else:
            kwargs["start_new_session"] = True

        self._process = await asyncio.create_subprocess_exec(
            self.config.sshx_binary,
            **kwargs,
        )

        now_iso = utcnow_iso()
        metadata.update(
            {
                "pid": self._process.pid,
                "status": "starting",
                "started_at": now_iso,
                "stopped_at": None,
                "last_exit_code": None,
            }
        )
        self._write_metadata(metadata)

        if self._process.stdout is not None:
            self._stream_tasks.append(
                asyncio.create_task(self._capture_stream(self._process.stdout, "stdout"))
            )
        if self._process.stderr is not None:
            self._stream_tasks.append(
                asyncio.create_task(self._capture_stream(self._process.stderr, "stderr"))
            )
        self._monitor_task = asyncio.create_task(self._monitor_process())

        try:
            await asyncio.wait_for(self._startup_event.wait(), timeout=20)
        except TimeoutError as exc:
            await self.stop()
            raise SSHXStartupError(
                "SSHX did not publish a session URL before the startup timeout."
            ) from exc

        return self.get_connection()

    async def stop(self) -> SSHXConnection:
        """Gracefully stop the SSHX process."""
        pid = self._active_pid()
        if pid is None:
            metadata = self._read_metadata()
            metadata["status"] = "stopped"
            metadata["stopped_at"] = utcnow_iso()
            self._write_metadata(metadata)
            return self.get_connection()

        self._logger.info("Stopping SSHX for user_id=%s pid=%s", self.user_id, pid)
        await self._send_sigint(pid)
        if await self._wait_for_exit(5):
            return self.get_connection()

        self._send_terminate(pid)
        if await self._wait_for_exit(5):
            return self.get_connection()

        self._send_kill(pid)
        await self._wait_for_exit(2)
        return self.get_connection()

    async def restart(self) -> SSHXConnection:
        """Restart SSHX and return the new connection details."""
        await self.stop()
        return await self.start()

    async def kill(self) -> SSHXConnection:
        """Forcefully kill the SSHX process."""
        pid = self._active_pid()
        if pid is not None:
            self._send_kill(pid)
            await self._wait_for_exit(2)
        return self.get_connection()

    async def is_running(self) -> bool:
        """Return whether SSHX is currently active."""
        if self._process is not None and self._process.returncode is None:
            return True

        pid = self._active_pid()
        if pid is None:
            return False
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    def get_connection(self) -> SSHXConnection:
        """Return the current connection details from metadata."""
        metadata = self._read_metadata()
        return SSHXConnection(
            url=metadata.get("sshx_url"),
            pid=metadata.get("pid"),
            status=str(metadata.get("status", "unknown")),
            started_at=metadata.get("started_at"),
            stopped_at=metadata.get("stopped_at"),
            last_exit_code=metadata.get("last_exit_code"),
        )

    def get_logs(self, limit: int = 100) -> str:
        """Return the most recent SSHX log lines."""
        return "\n".join(tail_lines(self.sshx_log_path, limit=limit))

    async def _capture_stream(
        self,
        stream: asyncio.StreamReader,
        label: str,
    ) -> None:
        """Capture a SSHX output stream and extract the connection URL."""
        ansi_escape = re.compile(r"\x1b\[[0-9;?]*[mK]")
        while not stream.at_eof():
            line = await stream.readline()
            if not line:
                break

            decoded = line.decode("utf-8", errors="replace").rstrip()
            # Strip ANSI escape codes before logging and URL extraction
            cleaned = ansi_escape.sub("", decoded)
            self._append_sshx_log(f"{utcnow_iso()} | {label} | {cleaned}\n")
            self._logger.info("SSHX %s user_id=%s | %s", label, self.user_id, cleaned)

            match = URL_PATTERN.search(cleaned)
            if match:
                cleaned_url = re.sub(r'\x1b\[[0-9;?]*[mK]', '', match.group(0))
                if cleaned_url:
                    metadata = self._read_metadata()
                    metadata["sshx_url"] = cleaned_url
                    metadata["status"] = "running"
                    self._write_metadata(metadata)
                    self._startup_event.set()

    async def _monitor_process(self) -> None:
        """Wait for process exit and persist runtime details."""
        if self._process is None:
            return

        exit_code = await self._process.wait()
        metadata = self._read_metadata()
        metadata["status"] = "stopped"
        metadata["stopped_at"] = utcnow_iso()
        metadata["last_exit_code"] = exit_code
        self._write_metadata(metadata)
        self._append_sshx_log(
            f"{utcnow_iso()} | INFO | Process exited with code={exit_code}\n"
        )

    async def _wait_for_exit(self, timeout: float) -> bool:
        """Wait for the process to exit within the given timeout."""
        if self._process is None:
            pid = self._active_pid()
            if pid is None:
                return True
            for _ in range(int(timeout * 10)):
                if not self._pid_exists(pid):
                    metadata = self._read_metadata()
                    metadata["status"] = "stopped"
                    metadata["stopped_at"] = utcnow_iso()
                    self._write_metadata(metadata)
                    return True
                await asyncio.sleep(0.1)
            return False

        try:
            await asyncio.wait_for(self._process.wait(), timeout=timeout)
            return True
        except TimeoutError:
            return False

    async def _send_sigint(self, pid: int) -> None:
        """Send SIGINT or the closest equivalent to the process."""
        self._append_sshx_log(
            f"{utcnow_iso()} | INFO | Sending SIGINT to pid={pid}\n"
        )
        if self._process is not None and self._process.returncode is None:
            if os.name == "nt" and hasattr(signal, "CTRL_BREAK_EVENT"):
                self._process.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                self._process.send_signal(signal.SIGINT)
            return

        if os.name != "nt":
            os.kill(pid, signal.SIGINT)

    def _send_terminate(self, pid: int) -> None:
        """Send a terminate signal to the process."""
        self._append_sshx_log(
            f"{utcnow_iso()} | INFO | Sending terminate() to pid={pid}\n"
        )
        if self._process is not None and self._process.returncode is None:
            self._process.terminate()
            return
        if os.name != "nt":
            os.kill(pid, signal.SIGTERM)

    def _send_kill(self, pid: int) -> None:
        """Kill the SSHX process."""
        self._append_sshx_log(f"{utcnow_iso()} | INFO | Sending kill() to pid={pid}\n")
        if self._process is not None and self._process.returncode is None:
            self._process.kill()
            return
        if os.name != "nt":
            os.kill(pid, signal.SIGKILL)

    def _active_pid(self) -> int | None:
        """Return the in-memory or persisted process ID if available."""
        if self._process is not None and self._process.returncode is None:
            return self._process.pid
        metadata = self._read_metadata()
        pid = metadata.get("pid")
        return int(pid) if pid else None

    def _pid_exists(self, pid: int) -> bool:
        """Return whether a process ID currently exists."""
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    def _read_metadata(self) -> dict[str, object]:
        """Load the persisted metadata for the workspace."""
        return read_json(self.metadata_path, default={})

    def _write_metadata(self, payload: dict[str, object]) -> None:
        """Persist metadata back to disk."""
        write_json(self.metadata_path, payload)

    def _append_sshx_log(self, message: str) -> None:
        """Append a line to the SSHX log file."""
        self.logs_path.mkdir(parents=True, exist_ok=True)
        with self.sshx_log_path.open("a", encoding="utf-8") as handle:
            handle.write(message)

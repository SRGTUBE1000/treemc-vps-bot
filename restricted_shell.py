"""Lightweight trusted-user shell wrapper for TreeMC workspaces."""

from __future__ import annotations

import argparse
import logging
import os
import shlex
import subprocess
import sys
from pathlib import Path


BLOCKED_COMMANDS = {
    "sudo",
    "su",
    "shutdown",
    "reboot",
    "halt",
    "poweroff",
    "systemctl",
    "service",
    "mount",
    "umount",
    "passwd",
    "useradd",
    "userdel",
    "groupadd",
    "groupdel",
    "killall",
    "pkill",
    "init",
}


def build_argument_parser() -> argparse.ArgumentParser:
    """Build the CLI parser used by the wrapper shell."""
    parser = argparse.ArgumentParser(description="TreeMC restricted shell wrapper")
    parser.add_argument("--workspace", required=True, help="Workspace directory")
    parser.add_argument("--log-file", required=True, help="Command log file")
    parser.add_argument("--user-id", required=True, help="Discord user ID")
    parser.add_argument(
        "--shell",
        default=os.environ.get("TREE_MC_REAL_SHELL", "/bin/bash"),
        help="Fallback system shell for command execution",
    )
    return parser


def configure_logger(log_file: Path) -> logging.Logger:
    """Configure a logger that appends every executed command to disk."""
    logger = logging.getLogger(f"restricted-shell.{log_file}")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    handler = logging.FileHandler(log_file, encoding="utf-8")
    handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    )
    logger.addHandler(handler)
    logger.propagate = False
    return logger


def extract_command_name(command: str) -> str:
    """Return the first executable token from a shell command."""
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        return ""

    for token in tokens:
        if "=" in token and not token.startswith(("/", "./")) and token.count("=") == 1:
            continue
        return Path(token).name.lower()
    return ""


def run_command(command: str, workspace: Path, shell_binary: str) -> int:
    """Execute a command in the workspace and stream I/O to the terminal."""
    env = os.environ.copy()
    env["PWD"] = str(workspace)
    completed = subprocess.run(  # noqa: S602
        command,
        shell=True,
        cwd=workspace,
        env=env,
        executable=shell_binary,
        check=False,
    )
    return int(completed.returncode)


def shell_loop(workspace: Path, log_file: Path, user_id: str, shell_binary: str) -> int:
    """Run the interactive shell loop."""
    workspace.mkdir(parents=True, exist_ok=True)
    log_file.parent.mkdir(parents=True, exist_ok=True)
    os.chdir(workspace)

    shell_path = Path(sys.argv[0]).resolve()
    os.environ["HOME"] = str(workspace)
    os.environ["USER"] = user_id
    os.environ["SHELL"] = str(shell_path)
    os.environ["TREE_MC_WORKSPACE"] = str(workspace)

    logger = configure_logger(log_file)
    logger.info("Started restricted shell for user_id=%s workspace=%s", user_id, workspace)

    while True:
        try:
            prompt = f"treemc:{workspace.name}$ "
            command = input(prompt).strip()
        except EOFError:
            logger.info("Received EOF for user_id=%s", user_id)
            return 0
        except KeyboardInterrupt:
            print()
            continue

        if not command:
            continue

        if command in {"exit", "logout"}:
            logger.info("Received exit command for user_id=%s", user_id)
            return 0

        if command.startswith("cd"):
            parts = shlex.split(command)
            destination = Path(parts[1]).expanduser() if len(parts) > 1 else workspace
            destination = (Path.cwd() / destination).resolve() if not destination.is_absolute() else destination.resolve()
            try:
                destination.relative_to(workspace)
            except ValueError:
                print("Access denied: cannot leave the assigned workspace.")
                logger.warning(
                    "Blocked directory escape for user_id=%s target=%s",
                    user_id,
                    destination,
                )
                continue

            if not destination.exists() or not destination.is_dir():
                print(f"Directory not found: {destination}")
                continue

            os.chdir(destination)
            workspace = destination
            os.environ["HOME"] = str(destination)
            logger.info("Changed directory for user_id=%s target=%s", user_id, destination)
            continue

        command_name = extract_command_name(command)
        logger.info("user_id=%s command=%s", user_id, command)

        if command_name in BLOCKED_COMMANDS:
            print(f"Blocked command: {command_name}")
            logger.warning("Blocked command for user_id=%s command=%s", user_id, command)
            continue

        return_code = run_command(command, Path.cwd(), shell_binary)
        logger.info(
            "Command completed for user_id=%s return_code=%s command=%s",
            user_id,
            return_code,
            command,
        )


def main() -> int:
    """Entry point for the restricted shell script."""
    parser = build_argument_parser()
    args = parser.parse_args()
    return shell_loop(
        workspace=Path(args.workspace).resolve(),
        log_file=Path(args.log_file).resolve(),
        user_id=args.user_id,
        shell_binary=args.shell,
    )


if __name__ == "__main__":
    raise SystemExit(main())

"""Logging configuration for the bot."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path


def _build_handler(path: Path, level: int) -> RotatingFileHandler:
    """Create a rotating file handler with a common format."""
    handler = RotatingFileHandler(
        path,
        maxBytes=2 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    handler.setLevel(level)
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            "%Y-%m-%d %H:%M:%S",
        )
    )
    return handler


def configure_logging(log_directory: Path) -> dict[str, logging.Logger]:
    """Configure and return the application loggers."""
    log_directory.mkdir(parents=True, exist_ok=True)

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    root_logger.handlers.clear()
    root_logger.addHandler(_build_handler(log_directory / "bot.log", logging.INFO))

    error_handler = _build_handler(log_directory / "errors.log", logging.ERROR)
    command_handler = _build_handler(log_directory / "commands.log", logging.INFO)
    deploy_handler = _build_handler(log_directory / "deploy.log", logging.INFO)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    )
    root_logger.addHandler(console_handler)
    root_logger.addHandler(error_handler)

    command_logger = logging.getLogger("treemc.commands")
    command_logger.setLevel(logging.INFO)
    command_logger.handlers.clear()
    command_logger.addHandler(command_handler)
    command_logger.propagate = True

    deploy_logger = logging.getLogger("treemc.deploy")
    deploy_logger.setLevel(logging.INFO)
    deploy_logger.handlers.clear()
    deploy_logger.addHandler(deploy_handler)
    deploy_logger.propagate = True

    sshx_logger = logging.getLogger("treemc.sshx")
    sshx_logger.setLevel(logging.INFO)
    sshx_logger.handlers.clear()
    sshx_logger.addHandler(deploy_handler)
    sshx_logger.propagate = True

    return {
        "root": root_logger,
        "commands": command_logger,
        "deploy": deploy_logger,
        "sshx": sshx_logger,
    }

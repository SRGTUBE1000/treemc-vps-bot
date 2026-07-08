"""Shared service container used by slash command modules."""

from __future__ import annotations

from dataclasses import dataclass
from logging import Logger

from config import AppConfig
from database import DatabaseManager
from session_manager import SessionManager


@dataclass(slots=True)
class BotServices:
    """References to core application services."""

    config: AppConfig
    database: DatabaseManager
    session_manager: SessionManager
    command_logger: Logger
    deploy_logger: Logger

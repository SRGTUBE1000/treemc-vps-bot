"""User model definitions."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class UserRecord:
    """Represents a Discord user known to the application."""

    discord_user_id: int
    username: str
    plan_name: str
    created_at: str

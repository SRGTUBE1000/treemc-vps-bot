"""Session model definitions."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class SessionRecord:
    """Represents the runtime state of an SSHX process."""

    discord_user_id: int
    instance_name: str
    status: str
    pid: int | None
    sshx_url: str | None
    started_at: str | None
    stopped_at: str | None
    last_exit_code: int | None
    log_path: str
    metadata_path: str
    updated_at: str

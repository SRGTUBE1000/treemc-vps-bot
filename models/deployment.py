"""Deployment model definitions."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class DeploymentRecord:
    """Represents a provisioned user workspace and its SSHX session."""

    discord_user_id: int
    instance_name: str
    username: str
    workspace_path: str
    status: str
    sshx_url: str | None
    pid: int | None
    created_at: str
    expires_at: str | None
    updated_at: str
    plan_name: str
    session_log_path: str
    metadata_path: str

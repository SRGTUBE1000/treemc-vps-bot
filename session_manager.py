"""Workspace and SSHX session lifecycle management."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from config import AppConfig
from database import DatabaseManager
from models.deployment import DeploymentRecord
from models.session import SessionRecord
from models.user import UserRecord
from sshx_manager import SSHXManager
from utils.helpers import parse_iso_datetime, remove_tree, utcnow, utcnow_iso, write_json


@dataclass(slots=True)
class WorkspacePaths:
    """Computed filesystem layout for a user workspace."""

    root: Path
    home: Path
    files: Path
    logs: Path
    metadata: Path


class SessionManager:
    """Provision, start, stop, renew, and delete user workspaces."""

    def __init__(self, config: AppConfig, database: DatabaseManager) -> None:
        self.config = config
        self.database = database
        self._managers: dict[int, SSHXManager] = {}
        self._logger = logging.getLogger("treemc.deploy")

    def _workspace_paths(self, user_id: int) -> WorkspacePaths:
        root = self.config.storage / str(user_id)
        return WorkspacePaths(
            root=root,
            home=root / "home",
            files=root / "files",
            logs=root / "logs",
            metadata=root / "metadata.json",
        )

    def _get_manager(self, user_id: int) -> SSHXManager:
        if user_id not in self._managers:
            paths = self._workspace_paths(user_id)
            self._managers[user_id] = SSHXManager(
                config=self.config,
                user_id=user_id,
                workspace_root=paths.root,
                home_path=paths.home,
                files_path=paths.files,
                logs_path=paths.logs,
                metadata_path=paths.metadata,
            )
        return self._managers[user_id]

    async def create_session(
        self, user_id: int, username: str, duration_seconds: int | None = None
    ) -> DeploymentRecord:
        """Create a workspace and launch SSHX, or return the existing deployment.
        
        Args:
            user_id: Discord user ID
            username: Discord username
            duration_seconds: Optional duration in seconds. None means no expiration.
        """
        existing = await self.database.get_deployment(user_id)
        if existing is not None:
            return existing

        plan_name = "default"
        plan = self.config.default_plan
        created_at = utcnow_iso()
        # If duration_seconds is None, don't set expiration (NO limit)
        if duration_seconds is not None:
            expires_at = (utcnow() + timedelta(seconds=duration_seconds)).isoformat()
        else:
            expires_at = None
        paths = self._workspace_paths(user_id)
        manager = self._get_manager(user_id)

        await manager.create()
        write_json(
            paths.metadata,
            {
                "user_id": user_id,
                "username": username,
                "workspace_root": str(paths.root),
                "home_path": str(paths.home),
                "files_path": str(paths.files),
                "logs_path": str(paths.logs),
                "pid": None,
                "status": "provisioning",
                "sshx_url": None,
                "created_at": created_at,
                "started_at": None,
                "stopped_at": None,
                "expires_at": expires_at,
                "last_exit_code": None,
            },
        )

        await self.database.upsert_user(
            UserRecord(
                discord_user_id=user_id,
                username=username,
                plan_name=plan_name,
                created_at=created_at,
            )
        )

        connection = await manager.start()
        await self.database.upsert_deployment(
            DeploymentRecord(
                discord_user_id=user_id,
                username=username,
                workspace_path=str(paths.home),
                status=connection.status,
                sshx_url=connection.url,
                pid=connection.pid,
                created_at=created_at,
                expires_at=expires_at,
                updated_at=utcnow_iso(),
                plan_name=plan_name,
                session_log_path=str(manager.sshx_log_path),
                metadata_path=str(paths.metadata),
            )
        )
        await self.database.upsert_session(
            SessionRecord(
                discord_user_id=user_id,
                status=connection.status,
                pid=connection.pid,
                sshx_url=connection.url,
                started_at=connection.started_at,
                stopped_at=connection.stopped_at,
                last_exit_code=connection.last_exit_code,
                log_path=str(manager.sshx_log_path),
                metadata_path=str(paths.metadata),
                updated_at=utcnow_iso(),
            )
        )
        if expires_at is not None:
            await self.database.upsert_expiration(
                discord_user_id=user_id,
                expires_at=expires_at,
                renewed_at=created_at,
                plan_name=plan_name,
            )

        deployment = await self.database.get_deployment(user_id)
        if deployment is None:
            raise RuntimeError("Deployment was not persisted correctly.")

        self._logger.info("Created deployment user_id=%s workspace=%s", user_id, paths.home)
        return deployment

    async def delete_session(self, user_id: int) -> bool:
        """Stop SSHX, delete workspace files, and remove database rows."""
        deployment = await self.database.get_deployment(user_id)
        if deployment is None:
            return False

        manager = self._get_manager(user_id)
        await manager.stop()
        remove_tree(self._workspace_paths(user_id).root)
        await self.database.delete_user_records(user_id)
        self._managers.pop(user_id, None)
        self._logger.info("Deleted deployment user_id=%s", user_id)
        return True

    async def stop_session(self, user_id: int) -> DeploymentRecord | None:
        """Stop SSHX but retain the workspace."""
        deployment = await self.database.get_deployment(user_id)
        if deployment is None:
            return None

        manager = self._get_manager(user_id)
        connection = await manager.stop()
        updated = await self._persist_runtime_state(user_id, deployment.username, connection)
        self._logger.info("Stopped deployment user_id=%s", user_id)
        return updated

    async def start_session(self, user_id: int) -> DeploymentRecord | None:
        """Start SSHX for an existing workspace."""
        deployment = await self.database.get_deployment(user_id)
        if deployment is None:
            return None

        manager = self._get_manager(user_id)
        connection = await manager.start()
        updated = await self._persist_runtime_state(user_id, deployment.username, connection)
        self._logger.info("Started deployment user_id=%s", user_id)
        return updated

    async def restart_session(self, user_id: int) -> DeploymentRecord | None:
        """Restart SSHX for an existing workspace."""
        deployment = await self.database.get_deployment(user_id)
        if deployment is None:
            return None

        manager = self._get_manager(user_id)
        connection = await manager.restart()
        updated = await self._persist_runtime_state(user_id, deployment.username, connection)
        self._logger.info("Restarted deployment user_id=%s", user_id)
        return updated

    async def renew_session(
        self,
        user_id: int,
        additional_seconds: int | None = None,
    ) -> DeploymentRecord | None:
        """Extend a deployment expiration using the default plan duration."""
        deployment = await self.database.get_deployment(user_id)
        if deployment is None:
            return None

        current_expiry = parse_iso_datetime(deployment.expires_at)
        if current_expiry is None:
            # Deployment has no expiration (NO duration), renewing converts to timed
            current_expiry = utcnow()

        extension = additional_seconds or self.config.default_plan.duration
        base_time = current_expiry if current_expiry > utcnow() else utcnow()
        new_expiry = (base_time + timedelta(seconds=extension)).isoformat()

        await self.database.upsert_deployment(
            DeploymentRecord(
                discord_user_id=deployment.discord_user_id,
                username=deployment.username,
                workspace_path=deployment.workspace_path,
                status=deployment.status,
                sshx_url=deployment.sshx_url,
                pid=deployment.pid,
                created_at=deployment.created_at,
                expires_at=new_expiry,
                updated_at=utcnow_iso(),
                plan_name=deployment.plan_name,
                session_log_path=deployment.session_log_path,
                metadata_path=deployment.metadata_path,
            )
        )
        await self.database.upsert_expiration(
            discord_user_id=user_id,
            expires_at=new_expiry,
            renewed_at=utcnow_iso(),
            plan_name=deployment.plan_name,
        )

        updated = await self.database.get_deployment(user_id)
        self._logger.info("Renewed deployment user_id=%s new_expiry=%s", user_id, new_expiry)
        return updated

    async def cleanup_expired(self) -> list[int]:
        """Delete every workspace whose expiration time has passed."""
        now_iso = utcnow_iso()
        expired = await self.database.list_expired_deployments(now_iso)
        deleted_user_ids: list[int] = []
        for deployment in expired:
            success = await self.delete_session(deployment.discord_user_id)
            if success:
                deleted_user_ids.append(deployment.discord_user_id)
                self._logger.info(
                    "Expired deployment cleaned up user_id=%s expires_at=%s",
                    deployment.discord_user_id,
                    deployment.expires_at,
                )
        return deleted_user_ids

    async def list_sessions(self) -> list[DeploymentRecord]:
        """List every deployment."""
        return await self.database.list_deployments()

    async def get_session(self, user_id: int) -> DeploymentRecord | None:
        """Get a deployment by user ID."""
        return await self.database.get_deployment(user_id)

    async def reconcile_existing(self) -> None:
        """Refresh deployment state on startup from workspace metadata."""
        deployments = await self.database.list_deployments()
        for deployment in deployments:
            manager = self._get_manager(deployment.discord_user_id)
            connection = manager.get_connection()
            if await manager.is_running():
                await self._persist_runtime_state(
                    deployment.discord_user_id,
                    deployment.username,
                    connection,
                    expires_at=deployment.expires_at,
                    created_at=deployment.created_at,
                    plan_name=deployment.plan_name,
                )
            else:
                await self.database.upsert_deployment(
                    DeploymentRecord(
                        discord_user_id=deployment.discord_user_id,
                        username=deployment.username,
                        workspace_path=deployment.workspace_path,
                        status="stopped",
                        sshx_url=deployment.sshx_url,
                        pid=connection.pid,
                        created_at=deployment.created_at,
                        expires_at=deployment.expires_at,
                        updated_at=utcnow_iso(),
                        plan_name=deployment.plan_name,
                        session_log_path=deployment.session_log_path,
                        metadata_path=deployment.metadata_path,
                    )
                )

    async def _persist_runtime_state(
        self,
        user_id: int,
        username: str,
        connection,
        *,
        expires_at: str | None = None,
        created_at: str | None = None,
        plan_name: str = "default",
    ) -> DeploymentRecord:
        deployment = await self.database.get_deployment(user_id)
        paths = self._workspace_paths(user_id)

        await self.database.upsert_deployment(
            DeploymentRecord(
                discord_user_id=user_id,
                username=username,
                workspace_path=str(paths.home),
                status=connection.status,
                sshx_url=connection.url,
                pid=connection.pid,
                created_at=created_at or (deployment.created_at if deployment else utcnow_iso()),
                expires_at=expires_at or (deployment.expires_at if deployment else utcnow_iso()),
                updated_at=utcnow_iso(),
                plan_name=plan_name if deployment is None else deployment.plan_name,
                session_log_path=str(paths.logs / "sshx.log"),
                metadata_path=str(paths.metadata),
            )
        )
        await self.database.upsert_session(
            SessionRecord(
                discord_user_id=user_id,
                status=connection.status,
                pid=connection.pid,
                sshx_url=connection.url,
                started_at=connection.started_at,
                stopped_at=connection.stopped_at,
                last_exit_code=connection.last_exit_code,
                log_path=str(paths.logs / "sshx.log"),
                metadata_path=str(paths.metadata),
                updated_at=utcnow_iso(),
            )
        )

        refreshed = await self.database.get_deployment(user_id)
        if refreshed is None:
            raise RuntimeError("Failed to persist runtime state.")
        return refreshed

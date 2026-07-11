"""Workspace and SSHX session lifecycle management."""

from __future__ import annotations

import logging
import re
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
    """Computed filesystem layout for a workspace instance."""

    root: Path
    home: Path
    files: Path
    logs: Path
    metadata: Path


class InstanceSelectionError(RuntimeError):
    """Raised when a command must target one instance but none was selected."""


class InstanceLimitError(RuntimeError):
    """Raised when a user has already reached the configured workspace limit."""


class SessionManager:
    """Provision, start, stop, renew, and delete user workspaces."""

    def __init__(self, config: AppConfig, database: DatabaseManager) -> None:
        self.config = config
        self.database = database
        self._managers: dict[tuple[int, str], SSHXManager] = {}
        self._logger = logging.getLogger("treemc.deploy")

    def _workspace_paths(self, user_id: int, instance_name: str) -> WorkspacePaths:
        root = self.config.storage / str(user_id) / instance_name
        return WorkspacePaths(
            root=root,
            home=root / "home",
            files=root / "files",
            logs=root / "logs",
            metadata=root / "metadata.json",
        )

    def _get_manager(self, user_id: int, instance_name: str) -> SSHXManager:
        key = (user_id, instance_name)
        if key not in self._managers:
            paths = self._workspace_paths(user_id, instance_name)
            self._managers[key] = SSHXManager(
                config=self.config,
                user_id=user_id,
                workspace_root=paths.root,
                home_path=paths.home,
                files_path=paths.files,
                logs_path=paths.logs,
                metadata_path=paths.metadata,
            )
        return self._managers[key]

    def _normalize_instance_name(self, instance_name: str) -> str:
        normalized = re.sub(r"[^a-z0-9]+", "-", instance_name.strip().lower()).strip("-")
        if not normalized:
            raise ValueError(
                "Instance name must contain at least one letter or number."
            )
        return normalized[:48]

    def _next_instance_name(self, deployments: list[DeploymentRecord]) -> str:
        used_names = {deployment.instance_name for deployment in deployments}
        index = 1
        while True:
            candidate = f"session-{index}"
            if candidate not in used_names:
                return candidate
            index += 1

    async def _resolve_deployment(
        self,
        user_id: int,
        instance_name: str | None = None,
    ) -> DeploymentRecord | None:
        deployments = await self.database.list_user_deployments(user_id)
        if not deployments:
            return None

        if instance_name:
            normalized = self._normalize_instance_name(instance_name)
            for deployment in deployments:
                if deployment.instance_name == normalized:
                    return deployment
            return None

        if len(deployments) == 1:
            return deployments[0]

        available = ", ".join(deployment.instance_name for deployment in deployments)
        raise InstanceSelectionError(
            f"Multiple workspaces exist for this user. Specify an instance: {available}"
        )

    async def create_session(
        self,
        user_id: int,
        username: str,
        duration_seconds: int | None = None,
        instance_name: str | None = None,
    ) -> DeploymentRecord:
        """Create a workspace and launch SSHX for a named or auto-generated instance."""
        plan_name = "default"
        plan = self.config.default_plan
        deployments = await self.database.list_user_deployments(user_id)
        instance_limit = min(self.config.max_servers_per_user, plan.max_servers)

        resolved_instance = (
            self._normalize_instance_name(instance_name)
            if instance_name
            else self._next_instance_name(deployments)
        )
        existing = await self.database.get_deployment(user_id, resolved_instance)
        if existing is not None:
            return existing

        if len(deployments) >= instance_limit:
            raise InstanceLimitError(
                f"User already has {len(deployments)} workspace(s), which matches the configured limit of {instance_limit}."
            )

        created_at = utcnow_iso()
        expires_at = (
            (utcnow() + timedelta(seconds=duration_seconds)).isoformat()
            if duration_seconds is not None
            else None
        )
        paths = self._workspace_paths(user_id, resolved_instance)
        manager = self._get_manager(user_id, resolved_instance)

        await manager.create()
        write_json(
            paths.metadata,
            {
                "user_id": user_id,
                "instance_name": resolved_instance,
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
                instance_name=resolved_instance,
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
                instance_name=resolved_instance,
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
                instance_name=resolved_instance,
                expires_at=expires_at,
                renewed_at=created_at,
                plan_name=plan_name,
            )

        deployment = await self.database.get_deployment(user_id, resolved_instance)
        if deployment is None:
            raise RuntimeError("Deployment was not persisted correctly.")

        self._logger.info(
            "Created deployment user_id=%s instance=%s workspace=%s",
            user_id,
            resolved_instance,
            paths.home,
        )
        return deployment

    async def delete_session(
        self,
        user_id: int,
        instance_name: str | None = None,
    ) -> bool:
        """Stop SSHX, delete workspace files, and remove database rows."""
        deployment = await self._resolve_deployment(user_id, instance_name)
        if deployment is None:
            return False

        manager = self._get_manager(user_id, deployment.instance_name)
        await manager.stop()
        remove_tree(self._workspace_paths(user_id, deployment.instance_name).root)
        await self.database.delete_user_records(user_id, deployment.instance_name)
        self._managers.pop((user_id, deployment.instance_name), None)

        user_root = self.config.storage / str(user_id)
        if user_root.exists() and not any(user_root.iterdir()):
            user_root.rmdir()

        self._logger.info(
            "Deleted deployment user_id=%s instance=%s",
            user_id,
            deployment.instance_name,
        )
        return True

    async def stop_session(
        self,
        user_id: int,
        instance_name: str | None = None,
    ) -> DeploymentRecord | None:
        """Stop SSHX but retain the workspace."""
        deployment = await self._resolve_deployment(user_id, instance_name)
        if deployment is None:
            return None

        manager = self._get_manager(user_id, deployment.instance_name)
        connection = await manager.stop()
        updated = await self._persist_runtime_state(
            user_id,
            deployment.instance_name,
            deployment.username,
            connection,
        )
        self._logger.info(
            "Stopped deployment user_id=%s instance=%s",
            user_id,
            deployment.instance_name,
        )
        return updated

    async def start_session(
        self,
        user_id: int,
        instance_name: str | None = None,
    ) -> DeploymentRecord | None:
        """Start SSHX for an existing workspace."""
        deployment = await self._resolve_deployment(user_id, instance_name)
        if deployment is None:
            return None

        manager = self._get_manager(user_id, deployment.instance_name)
        connection = await manager.start()
        updated = await self._persist_runtime_state(
            user_id,
            deployment.instance_name,
            deployment.username,
            connection,
        )
        self._logger.info(
            "Started deployment user_id=%s instance=%s",
            user_id,
            deployment.instance_name,
        )
        return updated

    async def restart_session(
        self,
        user_id: int,
        instance_name: str | None = None,
    ) -> DeploymentRecord | None:
        """Restart SSHX for an existing workspace."""
        deployment = await self._resolve_deployment(user_id, instance_name)
        if deployment is None:
            return None

        manager = self._get_manager(user_id, deployment.instance_name)
        connection = await manager.restart()
        updated = await self._persist_runtime_state(
            user_id,
            deployment.instance_name,
            deployment.username,
            connection,
        )
        self._logger.info(
            "Restarted deployment user_id=%s instance=%s",
            user_id,
            deployment.instance_name,
        )
        return updated

    async def renew_session(
        self,
        user_id: int,
        additional_seconds: int | None = None,
        instance_name: str | None = None,
    ) -> DeploymentRecord | None:
        """Extend a deployment expiration using the default plan duration."""
        deployment = await self._resolve_deployment(user_id, instance_name)
        if deployment is None:
            return None

        current_expiry = parse_iso_datetime(deployment.expires_at)
        if current_expiry is None:
            current_expiry = utcnow()

        extension = additional_seconds or self.config.default_plan.duration
        base_time = current_expiry if current_expiry > utcnow() else utcnow()
        new_expiry = (base_time + timedelta(seconds=extension)).isoformat()

        await self.database.upsert_deployment(
            DeploymentRecord(
                discord_user_id=deployment.discord_user_id,
                instance_name=deployment.instance_name,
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
            instance_name=deployment.instance_name,
            expires_at=new_expiry,
            renewed_at=utcnow_iso(),
            plan_name=deployment.plan_name,
        )

        updated = await self.database.get_deployment(user_id, deployment.instance_name)
        self._logger.info(
            "Renewed deployment user_id=%s instance=%s new_expiry=%s",
            user_id,
            deployment.instance_name,
            new_expiry,
        )
        return updated

    async def cleanup_expired(self) -> list[str]:
        """Delete every workspace whose expiration time has passed."""
        now_iso = utcnow_iso()
        expired = await self.database.list_expired_deployments(now_iso)
        deleted_instances: list[str] = []
        for deployment in expired:
            success = await self.delete_session(
                deployment.discord_user_id,
                deployment.instance_name,
            )
            if success:
                deleted_instances.append(
                    f"{deployment.discord_user_id}:{deployment.instance_name}"
                )
                self._logger.info(
                    "Expired deployment cleaned up user_id=%s instance=%s expires_at=%s",
                    deployment.discord_user_id,
                    deployment.instance_name,
                    deployment.expires_at,
                )
        return deleted_instances

    async def list_sessions(self) -> list[DeploymentRecord]:
        """List every deployment."""
        return await self.database.list_deployments()

    async def list_user_sessions(self, user_id: int) -> list[DeploymentRecord]:
        """List every deployment for one user."""
        return await self.database.list_user_deployments(user_id)

    async def get_session(
        self,
        user_id: int,
        instance_name: str | None = None,
    ) -> DeploymentRecord | None:
        """Get a deployment for a user, or require an instance when ambiguous."""
        return await self._resolve_deployment(user_id, instance_name)

    async def reconcile_existing(self) -> None:
        """Refresh deployment state on startup from workspace metadata."""
        deployments = await self.database.list_deployments()
        for deployment in deployments:
            manager = self._get_manager(
                deployment.discord_user_id,
                deployment.instance_name,
            )
            connection = manager.get_connection()
            if await manager.is_running():
                await self._persist_runtime_state(
                    deployment.discord_user_id,
                    deployment.instance_name,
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
                        instance_name=deployment.instance_name,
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
        instance_name: str,
        username: str,
        connection,
        *,
        expires_at: str | None = None,
        created_at: str | None = None,
        plan_name: str = "default",
    ) -> DeploymentRecord:
        deployment = await self.database.get_deployment(user_id, instance_name)
        paths = self._workspace_paths(user_id, instance_name)

        await self.database.upsert_deployment(
            DeploymentRecord(
                discord_user_id=user_id,
                instance_name=instance_name,
                username=username,
                workspace_path=str(paths.home),
                status=connection.status,
                sshx_url=connection.url,
                pid=connection.pid,
                created_at=created_at or (deployment.created_at if deployment else utcnow_iso()),
                expires_at=expires_at if expires_at is not None else (deployment.expires_at if deployment else None),
                updated_at=utcnow_iso(),
                plan_name=plan_name if deployment is None else deployment.plan_name,
                session_log_path=str(paths.logs / "sshx.log"),
                metadata_path=str(paths.metadata),
            )
        )
        await self.database.upsert_session(
            SessionRecord(
                discord_user_id=user_id,
                instance_name=instance_name,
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

        refreshed = await self.database.get_deployment(user_id, instance_name)
        if refreshed is None:
            raise RuntimeError("Failed to persist runtime state.")
        return refreshed

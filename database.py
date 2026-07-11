"""SQLite persistence layer for TreeMC Discord Workspace."""

from __future__ import annotations

import asyncio
import sqlite3
import threading
from pathlib import Path

from config import AppConfig
from models.deployment import DeploymentRecord
from models.session import SessionRecord
from models.user import UserRecord


class DatabaseManager:
    """Encapsulates SQLite schema management and CRUD helpers."""

    def __init__(self, config: AppConfig) -> None:
        self._database_path = Path(config.database_path)
        self._plans = config.plans
        self._lock = threading.Lock()

    async def initialize(self) -> None:
        """Create the database schema and seed plan records."""
        await asyncio.to_thread(self._initialize_sync)

    def _connect(self) -> sqlite3.Connection:
        """Open a SQLite connection with row access enabled."""
        connection = sqlite3.connect(self._database_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _initialize_sync(self) -> None:
        with self._lock, self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS Users (
                    discord_user_id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL,
                    plan_name TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS Plans (
                    name TEXT PRIMARY KEY,
                    duration INTEGER NOT NULL,
                    max_servers INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS Deployments (
                    discord_user_id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL,
                    workspace_path TEXT NOT NULL,
                    status TEXT NOT NULL,
                    sshx_url TEXT,
                    pid INTEGER,
                    created_at TEXT NOT NULL,
                    expires_at TEXT,
                    updated_at TEXT NOT NULL,
                    plan_name TEXT NOT NULL,
                    session_log_path TEXT NOT NULL,
                    metadata_path TEXT NOT NULL,
                    FOREIGN KEY (discord_user_id) REFERENCES Users(discord_user_id) ON DELETE CASCADE,
                    FOREIGN KEY (plan_name) REFERENCES Plans(name)
                );

                CREATE TABLE IF NOT EXISTS Sessions (
                    discord_user_id INTEGER PRIMARY KEY,
                    status TEXT NOT NULL,
                    pid INTEGER,
                    sshx_url TEXT,
                    started_at TEXT,
                    stopped_at TEXT,
                    last_exit_code INTEGER,
                    log_path TEXT NOT NULL,
                    metadata_path TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (discord_user_id) REFERENCES Users(discord_user_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS Expiration (
                    discord_user_id INTEGER PRIMARY KEY,
                    expires_at TEXT NOT NULL,
                    renewed_at TEXT NOT NULL,
                    plan_name TEXT NOT NULL,
                    FOREIGN KEY (discord_user_id) REFERENCES Users(discord_user_id) ON DELETE CASCADE,
                    FOREIGN KEY (plan_name) REFERENCES Plans(name)
                );
                """
            )

            from utils.helpers import utcnow_iso

            created_at = utcnow_iso()
            for plan_name, plan in self._plans.items():
                connection.execute(
                    """
                    INSERT INTO Plans (name, duration, max_servers, created_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(name) DO UPDATE SET
                        duration=excluded.duration,
                        max_servers=excluded.max_servers
                    """,
                    (plan_name, plan.duration, plan.max_servers, created_at),
                )
            connection.commit()

    async def upsert_user(self, record: UserRecord) -> None:
        """Insert or update a known Discord user."""
        await asyncio.to_thread(self._upsert_user_sync, record)

    def _upsert_user_sync(self, record: UserRecord) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO Users (discord_user_id, username, plan_name, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(discord_user_id) DO UPDATE SET
                    username=excluded.username,
                    plan_name=excluded.plan_name
                """,
                (
                    record.discord_user_id,
                    record.username,
                    record.plan_name,
                    record.created_at,
                ),
            )
            connection.commit()

    async def upsert_deployment(self, record: DeploymentRecord) -> None:
        """Insert or update a deployment row."""
        await asyncio.to_thread(self._upsert_deployment_sync, record)

    def _upsert_deployment_sync(self, record: DeploymentRecord) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO Deployments (
                    discord_user_id,
                    username,
                    workspace_path,
                    status,
                    sshx_url,
                    pid,
                    created_at,
                    expires_at,
                    updated_at,
                    plan_name,
                    session_log_path,
                    metadata_path
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(discord_user_id) DO UPDATE SET
                    username=excluded.username,
                    workspace_path=excluded.workspace_path,
                    status=excluded.status,
                    sshx_url=excluded.sshx_url,
                    pid=excluded.pid,
                    expires_at=excluded.expires_at,
                    updated_at=excluded.updated_at,
                    plan_name=excluded.plan_name,
                    session_log_path=excluded.session_log_path,
                    metadata_path=excluded.metadata_path
                """,
                (
                    record.discord_user_id,
                    record.username,
                    record.workspace_path,
                    record.status,
                    record.sshx_url,
                    record.pid,
                    record.created_at,
                    record.expires_at,
                    record.updated_at,
                    record.plan_name,
                    record.session_log_path,
                    record.metadata_path,
                ),
            )
            connection.commit()

    async def upsert_session(self, record: SessionRecord) -> None:
        """Insert or update a session row."""
        await asyncio.to_thread(self._upsert_session_sync, record)

    def _upsert_session_sync(self, record: SessionRecord) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO Sessions (
                    discord_user_id,
                    status,
                    pid,
                    sshx_url,
                    started_at,
                    stopped_at,
                    last_exit_code,
                    log_path,
                    metadata_path,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(discord_user_id) DO UPDATE SET
                    status=excluded.status,
                    pid=excluded.pid,
                    sshx_url=excluded.sshx_url,
                    started_at=excluded.started_at,
                    stopped_at=excluded.stopped_at,
                    last_exit_code=excluded.last_exit_code,
                    log_path=excluded.log_path,
                    metadata_path=excluded.metadata_path,
                    updated_at=excluded.updated_at
                """,
                (
                    record.discord_user_id,
                    record.status,
                    record.pid,
                    record.sshx_url,
                    record.started_at,
                    record.stopped_at,
                    record.last_exit_code,
                    record.log_path,
                    record.metadata_path,
                    record.updated_at,
                ),
            )
            connection.commit()

    async def upsert_expiration(
        self,
        discord_user_id: int,
        expires_at: str,
        renewed_at: str,
        plan_name: str,
    ) -> None:
        """Insert or update a user's expiration row."""
        await asyncio.to_thread(
            self._upsert_expiration_sync,
            discord_user_id,
            expires_at,
            renewed_at,
            plan_name,
        )

    def _upsert_expiration_sync(
        self,
        discord_user_id: int,
        expires_at: str,
        renewed_at: str,
        plan_name: str,
    ) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO Expiration (discord_user_id, expires_at, renewed_at, plan_name)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(discord_user_id) DO UPDATE SET
                    expires_at=excluded.expires_at,
                    renewed_at=excluded.renewed_at,
                    plan_name=excluded.plan_name
                """,
                (discord_user_id, expires_at, renewed_at, plan_name),
            )
            connection.commit()

    async def get_deployment(self, discord_user_id: int) -> DeploymentRecord | None:
        """Fetch a deployment by Discord user ID."""
        return await asyncio.to_thread(self._get_deployment_sync, discord_user_id)

    def _get_deployment_sync(self, discord_user_id: int) -> DeploymentRecord | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM Deployments WHERE discord_user_id = ?",
                (discord_user_id,),
            ).fetchone()
        return self._deployment_from_row(row) if row else None

    async def get_session(self, discord_user_id: int) -> SessionRecord | None:
        """Fetch a session row by Discord user ID."""
        return await asyncio.to_thread(self._get_session_sync, discord_user_id)

    def _get_session_sync(self, discord_user_id: int) -> SessionRecord | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM Sessions WHERE discord_user_id = ?",
                (discord_user_id,),
            ).fetchone()
        return self._session_from_row(row) if row else None

    async def list_deployments(self) -> list[DeploymentRecord]:
        """Return every deployment in the database."""
        return await asyncio.to_thread(self._list_deployments_sync)

    def _list_deployments_sync(self) -> list[DeploymentRecord]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM Deployments ORDER BY created_at ASC"
            ).fetchall()
        return [self._deployment_from_row(row) for row in rows]

    async def list_expired_deployments(self, now_iso: str) -> list[DeploymentRecord]:
        """Return deployments whose expiration has passed."""
        return await asyncio.to_thread(self._list_expired_deployments_sync, now_iso)

    def _list_expired_deployments_sync(self, now_iso: str) -> list[DeploymentRecord]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                """
                SELECT d.*
                FROM Deployments d
                INNER JOIN Expiration e ON e.discord_user_id = d.discord_user_id
                WHERE e.expires_at <= ?
                ORDER BY e.expires_at ASC
                """,
                (now_iso,),
            ).fetchall()
        return [self._deployment_from_row(row) for row in rows]

    async def delete_user_records(self, discord_user_id: int) -> None:
        """Delete all database rows associated with a user."""
        await asyncio.to_thread(self._delete_user_records_sync, discord_user_id)

    def _delete_user_records_sync(self, discord_user_id: int) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                "DELETE FROM Expiration WHERE discord_user_id = ?",
                (discord_user_id,),
            )
            connection.execute(
                "DELETE FROM Sessions WHERE discord_user_id = ?",
                (discord_user_id,),
            )
            connection.execute(
                "DELETE FROM Deployments WHERE discord_user_id = ?",
                (discord_user_id,),
            )
            connection.execute(
                "DELETE FROM Users WHERE discord_user_id = ?",
                (discord_user_id,),
            )
            connection.commit()

    @staticmethod
    def _deployment_from_row(row: sqlite3.Row) -> DeploymentRecord:
        expires_at_val = row["expires_at"]
        return DeploymentRecord(
            discord_user_id=int(row["discord_user_id"]),
            username=str(row["username"]),
            workspace_path=str(row["workspace_path"]),
            status=str(row["status"]),
            sshx_url=row["sshx_url"],
            pid=row["pid"],
            created_at=str(row["created_at"]),
            expires_at=str(expires_at_val) if expires_at_val is not None else None,
            updated_at=str(row["updated_at"]),
            plan_name=str(row["plan_name"]),
            session_log_path=str(row["session_log_path"]),
            metadata_path=str(row["metadata_path"]),
        )

    @staticmethod
    def _session_from_row(row: sqlite3.Row) -> SessionRecord:
        return SessionRecord(
            discord_user_id=int(row["discord_user_id"]),
            status=str(row["status"]),
            pid=row["pid"],
            sshx_url=row["sshx_url"],
            started_at=row["started_at"],
            stopped_at=row["stopped_at"],
            last_exit_code=row["last_exit_code"],
            log_path=str(row["log_path"]),
            metadata_path=str(row["metadata_path"]),
            updated_at=str(row["updated_at"]),
        )

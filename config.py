"""Application configuration loading and validation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class PlanSettings:
    """Plan-level workspace limits."""

    duration: int
    max_servers: int


@dataclass(slots=True)
class AppConfig:
    """Top-level application configuration."""

    token: str
    owner_ids: set[int]
    storage: Path
    cleanup_interval: int
    session_timeout: int
    max_servers_per_user: int
    sshx_binary: str
    plans: dict[str, PlanSettings]
    root_path: Path
    database_path: Path
    log_path: Path

    @property
    def default_plan(self) -> PlanSettings:
        """Return the default plan definition."""
        return self.plans["default"]


def _validate_positive_int(name: str, value: int) -> int:
    """Validate that a numeric configuration value is positive."""
    if value <= 0:
        raise ValueError(f"Configuration value '{name}' must be greater than zero.")
    return value


def _load_dotenv_value(root_path: Path, key: str) -> str:
    """Load a single value from a local .env file."""
    env_path = root_path / ".env"
    if not env_path.exists():
        return ""

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        current_key, value = line.split("=", 1)
        if current_key.strip() != key:
            continue

        cleaned = value.strip()
        if (
            len(cleaned) >= 2
            and cleaned[0] == cleaned[-1]
            and cleaned[0] in {"'", '"'}
        ):
            cleaned = cleaned[1:-1]
        return cleaned

    return ""


def load_config(config_path: str | Path = "config.json") -> AppConfig:
    """Load and validate the application configuration."""
    resolved = Path(config_path).resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"Missing configuration file: {resolved}")

    payload = json.loads(resolved.read_text(encoding="utf-8"))
    root_path = resolved.parent
    token = _load_dotenv_value(root_path, "DISCORD_TOKEN")
    owner_ids = {int(item) for item in payload.get("owner_ids", [])}
    storage_name = str(payload.get("storage", "sessions"))
    storage_path = (root_path / storage_name).resolve()
    plans_payload = payload.get("plans", {})

    if "default" not in plans_payload:
        raise ValueError("Configuration must include a 'default' plan.")
    if not owner_ids:
        raise ValueError("Configuration must include at least one owner ID.")

    plans: dict[str, PlanSettings] = {}
    for plan_name, plan_value in plans_payload.items():
        plans[plan_name] = PlanSettings(
            duration=_validate_positive_int(
                f"plans.{plan_name}.duration",
                int(plan_value.get("duration", 3600)),
            ),
            max_servers=_validate_positive_int(
                f"plans.{plan_name}.max_servers",
                int(plan_value.get("max_servers", 1)),
            ),
        )

    return AppConfig(
        token=token,
        owner_ids=owner_ids,
        storage=storage_path,
        cleanup_interval=_validate_positive_int(
            "cleanup_interval",
            int(payload.get("cleanup_interval", 60)),
        ),
        session_timeout=_validate_positive_int(
            "session_timeout",
            int(payload.get("session_timeout", 3600)),
        ),
        max_servers_per_user=_validate_positive_int(
            "max_servers_per_user",
            int(payload.get("max_servers_per_user", 1)),
        ),
        sshx_binary=str(payload.get("sshx_binary", "sshx")),
        plans=plans,
        root_path=root_path,
        database_path=(root_path / "database.db").resolve(),
        log_path=(root_path / "logs").resolve(),
    )

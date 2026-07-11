"""General helper functions shared across the application."""

from __future__ import annotations

import json
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def utcnow() -> datetime:
    """Return the current timezone-aware UTC datetime."""
    return datetime.now(tz=UTC)


def utcnow_iso() -> str:
    """Return the current UTC datetime as an ISO-8601 string."""
    return utcnow().isoformat()


def ensure_directory(path: Path) -> Path:
    """Create a directory if it does not already exist."""
    path.mkdir(parents=True, exist_ok=True)
    return path


def parse_iso_datetime(value: str | None) -> datetime | None:
    """Parse an ISO-8601 string into a datetime if provided."""
    if not value:
        return None
    return datetime.fromisoformat(value)


def write_json(path: Path, payload: dict[str, Any]) -> None:
    """Write JSON to disk with consistent formatting."""
    ensure_directory(path.parent)
    path.write_text(json.dumps(payload, indent=4, sort_keys=True), encoding="utf-8")


def read_json(path: Path, default: dict[str, Any] | None = None) -> dict[str, Any]:
    """Read JSON from disk, returning a default value if the file is missing."""
    if not path.exists():
        return dict(default or {})
    return json.loads(path.read_text(encoding="utf-8"))


def remove_tree(path: Path) -> None:
    """Remove a directory tree if it exists."""
    if path.exists():
        shutil.rmtree(path)


def format_expiration(expires_at: str) -> str:
    """Format an ISO-8601 expiration timestamp for Discord messages."""
    expires = parse_iso_datetime(expires_at)
    if expires is None:
        return "unknown"
    return expires.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def tail_lines(path: Path, limit: int = 100) -> list[str]:
    """Return the last N lines from a file."""
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return lines[-limit:]


def parse_duration(duration: str | None) -> int | None:
    """Parse a duration string used in deployment commands.
    
    Args:
        duration: A string such as '30m' (minutes), '2h' (hours), '1d' (days) or 'NO' for no time limit.
    
    Returns:
        The amount of seconds as int or None if no time limit was specified.
    
    Raises:
        ValueError: if the string does not match the expected format.
    """
    if duration is None:
        return None
    dur = duration.strip().lower()
    if dur == "no" or dur == "none" or dur == "never" or dur == "inf" or dur == "infinite":
        return None
    m = re.match(r"^([0-9]+)\s*([mhd])$", dur)
    if not m:
        raise ValueError("Invalid duration format. Expected e.g. 30m, 2h, 1d, or NO")
    amount = int(m.group(1))
    unit = m.group(2)
    if unit == "m":
        return amount * 60
    if unit == "h":
        return amount * 60 * 60
    if unit == "d":
        return amount * 24 * 60 * 60
    raise ValueError("Unsupported time unit in duration")
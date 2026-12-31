"""Utility helpers for date/time and path handling."""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Optional, TypeVar

from dateutil.parser import isoparse


T = TypeVar("T")


def safe_ask(prompt: Any, fallback: T | None = None) -> Any:
    """Safely call .ask() on a questionary prompt, handling paste-related errors.

    Wraps prompt_toolkit errors that can occur when pasting content
    (e.g. 'NoneType' object has no attribute 'split'). Returns *fallback*
    on error or Ctrl+C.
    """
    try:
        result = prompt.ask()
        if result is None:
            return fallback
        return result
    except KeyboardInterrupt:
        return fallback
    except AttributeError as exc:
        if "'NoneType' object has no attribute" in str(exc):
            print("\n[Input error - this can happen when pasting. Please type directly.]")
            return fallback
        raise
    except Exception:
        return fallback


def parse_gitlab_datetime(value: str) -> datetime:
    """Parse a GitLab ISO 8601 datetime string into a timezone-aware datetime.

    GitLab returns dates like '2024-01-15T10:30:00.000+08:00'.
    """
    dt = isoparse(value)
    # Ensure timezone-aware
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def format_datetime(dt: datetime, fmt: str = "%Y-%m-%d %H:%M:%S") -> str:
    """Format a datetime to string, converting to local timezone."""
    local = dt.astimezone()
    return local.strftime(fmt)


def format_date_short(dt: datetime) -> str:
    """Format as YYYY-MM-DD in local timezone."""
    return dt.astimezone().strftime("%Y-%m-%d")


def get_utc_now() -> datetime:
    """Return the current UTC time as a timezone-aware datetime."""
    return datetime.now(timezone.utc)


def validate_date_range(since: datetime, until: datetime) -> Optional[str]:
    """Validate a date range. Returns an error message or None."""
    if since >= until:
        return "Start date must be before end date."
    if until > get_utc_now():
        return "End date cannot be in the future."
    return None


def compute_date_range(choice: str) -> tuple[datetime, datetime]:
    """Compute (since, until) for a preset time range name.

    Supported presets: 'today', 'this_week', 'last_week', 'this_month', 'last_month'.
    """
    now = get_utc_now()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    presets: dict[str, tuple[datetime, datetime]] = {
        "today": (today_start, now),
        "this_week": (
            today_start - timedelta(days=today_start.weekday()),
            now,
        ),
        "last_week": (
            today_start - timedelta(days=today_start.weekday() + 7),
            today_start
            - timedelta(days=today_start.weekday() + 1)
            + timedelta(hours=23, minutes=59, seconds=59),
        ),
        "this_month": (
            today_start.replace(day=1),
            now,
        ),
        "last_month": (
            (today_start.replace(day=1) - timedelta(days=1)).replace(day=1),
            today_start.replace(day=1) - timedelta(seconds=1),
        ),
    }

    key = choice.lower().replace(" ", "_")
    if key not in presets:
        raise ValueError(f"Unknown preset: {choice}. Options: {list(presets.keys())}")

    return presets[key]


def ensure_output_dir(path: str | Path) -> Path:
    """Create output directory if it doesn't exist and return the Path."""
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def build_output_path(output_dir: str, since: datetime, until: datetime) -> Path:
    """Build a file path for the report output."""
    dir_path = ensure_output_dir(output_dir)
    since_str = since.astimezone().strftime("%Y-%m-%d")
    until_str = until.astimezone().strftime("%Y-%m-%d")
    # Avoid double-extension if tilde separator looks like one
    return dir_path / f"work_summary_{since_str}~{until_str}.md"

"""Pure scheduling policy for optional background R2 update checks.

The core's existing owner loop drives this policy; there is no extra polling
thread and nothing here downloads or installs an executable.
"""
from __future__ import annotations

from datetime import datetime

STARTUP_DELAY_SECONDS = 90
CHECK_INTERVAL_SECONDS = 12 * 60 * 60
FAILURE_RETRY_SECONDS = 60 * 60
MAX_JITTER_SECONDS = 15 * 60


def initial_delay(last_check_at: str | None, *, available: bool = False,
                  failed: bool = False, now: datetime | None = None) -> float:
    """Avoid duplicate CDN requests on every short-lived tray restart."""
    if available or not last_check_at:
        return float(STARTUP_DELAY_SECONDS)
    now = now or datetime.now()
    try:
        elapsed = (now - datetime.strptime(last_check_at, '%Y-%m-%d %H:%M:%S')).total_seconds()
    except (ValueError, TypeError):
        return float(STARTUP_DELAY_SECONDS)
    if elapsed < 0:  # clock changed or timestamp from future
        return float(STARTUP_DELAY_SECONDS)
    interval = FAILURE_RETRY_SECONDS if failed else CHECK_INTERVAL_SECONDS
    return float(max(STARTUP_DELAY_SECONDS, interval - elapsed))


def next_delay(*, failed: bool, jitter_seconds: float) -> float:
    jitter = max(0, min(float(jitter_seconds), MAX_JITTER_SECONDS))
    return (FAILURE_RETRY_SECONDS if failed else CHECK_INTERVAL_SECONDS) + jitter

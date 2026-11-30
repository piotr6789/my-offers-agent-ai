"""Quiet hours (23:00–08:30 Warsaw time) and the sound rule for notifications."""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

WARSAW = ZoneInfo("Europe/Warsaw")
QUIET_START = time(23, 0)
QUIET_END = time(8, 30)
SOUND_THRESHOLD = 80


def is_quiet(now: datetime | None = None) -> bool:
    local = (now or datetime.now(UTC)).astimezone(WARSAW).time()
    return local >= QUIET_START or local < QUIET_END


def should_ring(score: int | None, now: datetime | None = None) -> bool:
    """Sound only for 80+ offers and never during quiet hours."""
    return score is not None and score >= SOUND_THRESHOLD and not is_quiet(now)


def last_quiet_window(now: datetime | None = None) -> tuple[datetime, datetime]:
    """UTC bounds of the most recent quiet window that has already ended."""
    local = (now or datetime.now(UTC)).astimezone(WARSAW)
    end_day = local.date() if local.time() >= QUIET_END else local.date() - timedelta(days=1)
    end = datetime.combine(end_day, QUIET_END, tzinfo=WARSAW)
    start = datetime.combine(end_day - timedelta(days=1), QUIET_START, tzinfo=WARSAW)
    return start.astimezone(UTC), end.astimezone(UTC)

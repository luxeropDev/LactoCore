"""Farm-local calendar date.

Event dates, "not in the future" validation and milk-restriction expiry are calendar decisions made
at the farm (North Kazakhstan, UTC+5), not in the server's timezone (UTC inside Docker). Using the
server date would reject entries made after local midnight and shift restriction boundaries.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone, tzinfo
from functools import lru_cache

from app.core.config import get_settings


@lru_cache
def farm_tz() -> tzinfo:
    name = get_settings().farm_timezone
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception:  # no tz database in the image: Kazakhstan uses a single UTC+5 zone since 2024
        return timezone(timedelta(hours=5), "UTC+05")


def farm_today() -> date:
    return datetime.now(farm_tz()).date()

"""Business-calendar helpers. All report dates use the configured timezone."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo


def as_zone(moment: datetime, timezone_name: str) -> datetime:
    zone = ZoneInfo(timezone_name)
    if moment.tzinfo is None:
        return moment.replace(tzinfo=zone)
    return moment.astimezone(zone)


def business_today(timezone_name: str, now: datetime | None = None) -> date:
    moment = now or datetime.now(ZoneInfo(timezone_name))
    return as_zone(moment, timezone_name).date()


def retention_start(today: date, retention_days: int) -> date:
    """First calendar date kept in Cosmos: today and the previous N-1 days."""
    return today - timedelta(days=max(retention_days, 1) - 1)


def retention_cutoff(today: date, retention_days: int) -> date:
    """Dates strictly older than this cutoff are removed."""
    return retention_start(today, retention_days)


def format_business_date(value: date | None) -> str:
    if value is None:
        return ""
    return value.strftime("%d/%m/%Y")


def parse_hhmm(value: str, default: tuple[int, int]) -> tuple[int, int]:
    piece = (value or "").strip()
    if ":" not in piece:
        return default
    hour_text, minute_text = piece.split(":", 1)
    try:
        hour = int(hour_text)
        minute = int(minute_text)
    except ValueError:
        return default
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return hour, minute
    return default


def scheduled_report_date(now: datetime, timezone_name: str) -> date:
    """Daily jobs report on yesterday in the business timezone."""
    return business_today(timezone_name, now) - timedelta(days=1)


def iter_dates(start: date, end: date):
    current = start
    while current <= end:
        yield current
        current += timedelta(days=1)

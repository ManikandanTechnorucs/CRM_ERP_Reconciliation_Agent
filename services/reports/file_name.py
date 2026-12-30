"""The name a person sees when a report is downloaded."""

from __future__ import annotations

import re
from datetime import date, datetime

from services.reporting.figures import long_date, period_label

_DAILY = re.compile(r"/reconciliation-summary-(\d{8})-\d{8}-\d{6}\.xlsx$")
_PERIOD = re.compile(r"/custom-\d{8}-\d{6}-(\d{8})-(\d{8})\.xlsx$")


def _day(text: str) -> date:
    return datetime.strptime(text, "%Y%m%d").date()


def _report_period(path: str) -> tuple[date, date] | None:
    """The dates in a stored path. A filtered report saved before the dates were added has none."""
    match = _DAILY.search(path) or _PERIOD.search(path)
    try:
        return (_day(match[1]), _day(match[match.lastindex])) if match else None
    except ValueError:
        return None


def download_name(path: str, now: datetime) -> str:
    """CRM-ERP-Reconciliation-26 Dec 2026-29 Dec 2026 11.39 PM.xlsx. Windows does not allow ":" in a file name."""
    period = _report_period(path)
    clock = f"{now.hour % 12 or 12}.{now.minute:02d} {'AM' if now.hour < 12 else 'PM'}"
    parts = ["CRM-ERP-Reconciliation", *([period_label(*period)] if period else []), f"{long_date(now.date())} {clock}"]
    return "-".join(parts) + ".xlsx"

"""Rolling 7-calendar-day retention. This never deletes Data Lake files."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date

from services.calendar_utils import retention_cutoff

logger = logging.getLogger(__name__)


@dataclass
class RetentionResult:
    status: str
    deleted: int
    cutoff: str
    message: str


def run_retention(store, *, today: date, retention_days: int, acquire_lock: bool = True) -> RetentionResult:
    """Delete cached transactions older than the rolling window."""
    cutoff = retention_cutoff(today, retention_days)
    if acquire_lock and not store.try_acquire_lock("retention", 900):
        logger.info("Retention skipped because another run holds the lease")
        return RetentionResult("skipped", 0, cutoff.isoformat(), "Retention already running")
    try:
        deleted = store.delete_before(cutoff)
        message = f"Removed {deleted} cached transaction(s) with business date before {cutoff.isoformat()}"
        logger.info(message)
        return RetentionResult("ok", deleted, cutoff.isoformat(), message)
    finally:
        if acquire_lock:
            store.release_lock("retention")

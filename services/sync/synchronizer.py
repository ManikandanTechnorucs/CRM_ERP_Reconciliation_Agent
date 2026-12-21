"""Hourly synchronization from the Data Lake into the 7-day cache."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import date, timedelta

from services.calendar_utils import retention_start
from services.exceptions import DataSourceError

logger = logging.getLogger(__name__)


@dataclass
class SyncResult:
    status: str
    crm_written: int = 0
    erp_written: int = 0
    removed: int = 0
    failures: int = 0
    elapsed_seconds: float = 0.0
    message: str = ""


def sync_bounds(today: date, *, retention_days: int, future_days: int) -> tuple[date, date]:
    """Load the retention window plus future-dated ERP rows needed for cross-date matching."""
    return retention_start(today, retention_days), today + timedelta(days=future_days)


def run_sync(
    reader,
    store,
    config,
    *,
    today: date,
    bounds: tuple[date, date] | None = None,
    acquire_lock: bool = True,
) -> SyncResult:
    """Read the lake and upsert the requested window. Lake files are not changed."""
    if acquire_lock and not store.try_acquire_lock("sync", 3500):
        logger.info("Sync skipped because another run holds the lease")
        return SyncResult(status="skipped", message="Sync already running")
    started = time.perf_counter()
    start, end = bounds or sync_bounds(
        today,
        retention_days=config.retention_days,
        future_days=config.cross_date_future_days,
    )
    written = {"crm": 0, "erp": 0}
    removed = 0
    failures = 0
    try:
        for source in ("crm", "erp"):
            try:
                records = reader.read_source(source, start, end)
            except DataSourceError:
                logger.exception("Sync could not read %s records", source.upper())
                failures += 1
                continue
            dateless = sum(1 for record in records if record.business_date is None)
            if dateless:
                logger.warning("Skipped %s %s rows with no business date", dateless, source.upper())
                failures += dateless
            usable = [record for record in records if record.business_date is not None]
            upserts, deleted = store.replace_window(
                source,
                start,
                end,
                usable,
                layout=config.lake_file_layout,
            )
            written[source] = upserts
            removed += deleted
        elapsed = time.perf_counter() - started
        message = (
            f"Sync {start.isoformat()} to {end.isoformat()}: "
            f"CRM written {written['crm']}, ERP written {written['erp']}, "
            f"removed {removed}, failures {failures}, {elapsed:.2f}s"
        )
        logger.info(message)
        return SyncResult(
            status="ok" if failures == 0 else "partial",
            crm_written=written["crm"],
            erp_written=written["erp"],
            removed=removed,
            failures=failures,
            elapsed_seconds=round(elapsed, 3),
            message=message,
        )
    finally:
        if acquire_lock:
            store.release_lock("sync")

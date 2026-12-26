"""Choose Cosmos DB or the Data Lake from the requested dates."""

from __future__ import annotations

import logging
from datetime import date, timedelta

from services.calendar_utils import retention_start
from services.reconciliation.models import SourceRecord

logger = logging.getLogger(__name__)


def choose_data_source(start: date, end: date, today: date, retention_days: int) -> str:
    """Use Cosmos when the whole requested range is inside the rolling window."""
    window_start = retention_start(today, retention_days)
    if start >= window_start and end <= today:
        return "cosmos"
    return "datalake"


def merge_records(primary: list[SourceRecord], extra: list[SourceRecord]) -> list[SourceRecord]:
    seen = {record.record_id for record in primary}
    merged = list(primary)
    for record in extra:
        if record.record_id not in seen:
            merged.append(record)
            seen.add(record.record_id)
    return merged


def load_records(reader, store, config, start: date, end: date, today: date) -> tuple[list[SourceRecord], list[SourceRecord], str]:
    """Load CRM and ERP rows, including the cross-date padding around the range."""
    source = choose_data_source(start, end, today, config.retention_days)
    past_days = config.cross_date_past_days
    future_days = config.cross_date_future_days
    crm_start = start - timedelta(days=future_days)
    crm_end = end + timedelta(days=past_days)
    erp_start = start - timedelta(days=past_days)
    erp_end = end + timedelta(days=future_days)
    if source == "datalake":
        return (
            reader.read_source("crm", crm_start, crm_end),
            reader.read_source("erp", erp_start, erp_end),
            "datalake",
        )

    try:
        crm = store.query("crm", crm_start, crm_end)
        erp = store.query("erp", erp_start, erp_end)
    except Exception:
        logger.exception("Cosmos read failed; reading the Data Lake instead")
        return (
            reader.read_source("crm", crm_start, crm_end),
            reader.read_source("erp", erp_start, erp_end),
            "datalake",
        )
    window_start = retention_start(today, config.retention_days)
    overall_start = min(crm_start, erp_start)
    if overall_start < window_start:
        extra_end = window_start - timedelta(days=1)
        crm = merge_records(crm, _read_padding(reader, "crm", overall_start, extra_end))
        erp = merge_records(erp, _read_padding(reader, "erp", overall_start, extra_end))
    overall_end = max(crm_end, erp_end)
    if overall_end > today:
        crm = merge_records(crm, _read_padding(reader, "crm", today + timedelta(days=1), overall_end))
        erp = merge_records(erp, _read_padding(reader, "erp", today + timedelta(days=1), overall_end))
    return crm, erp, "cosmos"


def _read_padding(reader, source: str, start: date, end: date) -> list[SourceRecord]:
    """Read extra dates around a Cosmos window. A failed padding read keeps the cached rows."""
    try:
        return reader.read_source(source, start, end)
    except Exception:
        logger.exception("Data Lake padding read failed for %s %s to %s", source.upper(), start, end)
        return []


def load_available_records(reader, store, config, today: date) -> tuple[list[SourceRecord], list[SourceRecord], str]:
    """Load the Cosmos window and every lake file the reader can already open."""
    window_start = retention_start(today, config.retention_days)
    try:
        crm = store.query_all("crm") if hasattr(store, "query_all") else store.query("crm", window_start, today)
        erp = store.query_all("erp") if hasattr(store, "query_all") else store.query("erp", window_start, today)
    except Exception:
        logger.exception("Cosmos read failed; reading the Data Lake instead")
        crm, erp = [], []
    if hasattr(reader, "read_all"):
        crm = merge_records(crm, reader.read_all("crm"))
        erp = merge_records(erp, reader.read_all("erp"))
    else:
        crm = merge_records(crm, reader.read_source("crm", window_start, today))
        erp = merge_records(erp, reader.read_source("erp", window_start, today))
    source = "cosmos" if crm or erp else "datalake"
    return crm, erp, source

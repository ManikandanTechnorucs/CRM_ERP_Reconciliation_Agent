"""Prepare source records for a question. The matcher itself is not changed.

Four business rules are applied around the existing engine:
- ERP lines whose status is not Successful are left out and reported separately.
- A blank ERP channel is taken from the CRM record with the same invoice number.
- CRM records without an invoice number are kept, because the normalizer skips them.
- Amounts are reported excluding VAT.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from services.reconciliation.engine import reconcile_range
from services.reconciliation.fields import aliases_for, header_key
from services.reconciliation.models import Contribution, SourceRecord
from services.reconciliation.normalizer import cell_to_str, collapse_text, comparison_text, normalize_row
from services.reporting.source import load_available_records, load_records

logger = logging.getLogger(__name__)

NO_INVOICE = "no_invoice"
_SUCCESS = frozenset({"successful", "success", "succeeded", "posted", "completed", "ok"})
_PLACEHOLDER = "no-invoice-number"


@dataclass
class Period:
    """Everything loaded for one question."""

    start: date | None
    end: date | None
    crm: list[SourceRecord]
    erp: list[SourceRecord]
    source: str
    excluded: list[SourceRecord] = field(default_factory=list)
    blank_channel: list[SourceRecord] = field(default_factory=list)
    no_invoice: list[SourceRecord] = field(default_factory=list)
    no_invoice_checked: bool = True

    def in_range(self, record: SourceRecord) -> bool:
        if record.business_date is None:
            return False
        if self.start is not None and record.business_date < self.start:
            return False
        return self.end is None or record.business_date <= self.end

    @property
    def has_data(self) -> bool:
        return bool(self.no_invoice or self.excluded) or any(self.in_range(row) for row in [*self.crm, *self.erp])


def erp_status(record: SourceRecord) -> str:
    """The ERP line status as shown in the source. The extract may name the column only 'Status'."""
    shown = record.display.get("transaction_status") or record.normalized.get("transaction_status") or ""
    if shown:
        return shown
    for name, value in record.raw.items():
        if header_key(name) == "status":
            text = collapse_text(value)
            return "" if text.casefold() in {"none", "null"} else text
    return ""


def is_unsuccessful(record: SourceRecord) -> bool:
    status = comparison_text(erp_status(record))
    return bool(status) and status not in _SUCCESS


def status_counts(records: list[SourceRecord]) -> list[tuple[str, int]]:
    return Counter(erp_status(record).capitalize() for record in records).most_common()


def _has_channel(record: SourceRecord) -> bool:
    return bool(record.normalized.get("channel") or record.normalized.get("channel_name"))


def fill_blank_erp_channel(crm: list[SourceRecord], erp: list[SourceRecord]) -> list[SourceRecord]:
    known = {
        record.invoice_number: (record.normalized["channel"], record.display.get("channel") or record.normalized["channel"])
        for record in crm
        if record.invoice_number and record.normalized.get("channel")
    }
    filled: list[SourceRecord] = []
    for record in erp:
        if _has_channel(record) or record.invoice_number not in known:
            filled.append(record)
            continue
        key, shown = known[record.invoice_number]
        filled.append(
            replace(
                record,
                normalized={**record.normalized, "channel": key},
                display={**record.display, "channel": shown},
            )
        )
    return filled


def crm_without_invoice(reader, config, start: date | None, end: date | None) -> list[SourceRecord] | None:
    """CRM rows with a blank invoice number, or None when the source cannot be checked."""
    read_raw = getattr(reader, "read_raw_rows", None)
    if read_raw is None:
        return None
    try:
        rows = read_raw("crm", start, end)
    except Exception:
        logger.exception("CRM rows without an invoice number could not be read")
        return None
    aliases = aliases_for("crm")
    found: list[SourceRecord] = []
    for row in rows:
        headers = [name for name in row if aliases.get(header_key(str(name))) == "invoice_number"]
        if not headers or any(collapse_text(cell_to_str(row[name])) for name in headers):
            continue
        # The normalizer skips a blank invoice, so a placeholder lets it read the other fields.
        record = normalize_row(
            "crm",
            {**row, headers[0]: _PLACEHOLDER},
            timezone_name=config.business_timezone,
            day_first=config.date_day_first,
            superapp_erp_field=config.superapp_erp_field,
        )
        if record is None or record.business_date is None:
            continue
        if (start and record.business_date < start) or (end and record.business_date > end):
            continue
        found.append(
            replace(
                record,
                invoice_number="",
                invoice_display="",
                normalized={**record.normalized, "invoice_number": ""},
                display={**record.display, "invoice_number": ""},
            )
        )
    return found


def _prepared(period: Period) -> Period:
    successful = [record for record in period.erp if not is_unsuccessful(record)]
    period.excluded = [record for record in period.erp if is_unsuccessful(record) and period.in_range(record)]
    period.blank_channel = [record for record in successful if not _has_channel(record) and period.in_range(record)]
    period.erp = fill_blank_erp_channel(period.crm, successful)
    return period


def load_period(reader, store, config, start: date, end: date, today: date) -> Period:
    crm, erp, source = load_records(reader, store, config, start, end, today)
    period = _prepared(Period(start, end, crm, erp, source))
    missing = crm_without_invoice(reader, config, start, end)
    period.no_invoice_checked = missing is not None
    period.no_invoice = missing or []
    return period


def load_everything(reader, store, config, today: date) -> Period:
    """Undated lookups only: one invoice, one application, or a named field value."""
    crm, erp, source = load_available_records(reader, store, config, today)
    return _prepared(Period(None, None, crm, erp, source))


def available_period(reader) -> tuple[date, date] | None:
    read = getattr(reader, "available_period", None)
    if read is None:
        return None
    try:
        return read()
    except Exception:
        logger.exception("The available period could not be read")
        return None


def amount_excluding_vat(record: SourceRecord, *, use_total: bool = False) -> Decimal:
    if not use_total and record.normalized.get("unit_price"):
        return record.amount("unit_price")
    return record.amount("total_price")


def _excluding_vat(line: Contribution, crm: SourceRecord | None, erp: SourceRecord | None) -> Contribution:
    """Report a matched line excluding VAT. Both sides always use the same basis."""
    present = [record for record in (crm, erp) if record is not None]
    use_total = any(not record.normalized.get("unit_price") for record in present)
    return replace(
        line,
        crm_amount=amount_excluding_vat(crm, use_total=use_total) if crm and line.crm_count else line.crm_amount,
        erp_amount=amount_excluding_vat(erp, use_total=use_total) if erp and line.erp_count else line.erp_amount,
    )


def _no_invoice_line(record: SourceRecord) -> Contribution:
    assert record.business_date is not None
    return Contribution(
        status=NO_INVOICE,
        invoice_number="",
        group_date=record.business_date,
        description_key=record.normalized.get("report_type") or "unspecified",
        description=record.display.get("report_type") or "Unspecified",
        channel_key=record.normalized.get("channel") or "unspecified",
        channel=record.display.get("channel") or "Unspecified",
        crm_count=1,
        crm_amount=amount_excluding_vat(record),
        erp_count=0,
        erp_amount=Decimal("0.00"),
        remark="No invoice number",
        crm_date=record.business_date,
        crm_record_id=record.record_id,
        location_key=record.normalized.get("location") or "unspecified",
        location=record.display.get("location") or "Unspecified",
    )


def match_period(period: Period, config, start: date, end: date) -> list[Contribution]:
    """Run the existing engine, then add the records it cannot see."""
    lines = reconcile_range(
        period.crm,
        period.erp,
        start,
        end,
        past_days=config.cross_date_past_days,
        future_days=config.cross_date_future_days,
        tolerance=config.tolerance,
    )
    crm_index = {record.record_id: record for record in period.crm}
    erp_index = {record.record_id: record for record in period.erp}
    shown = [
        _excluding_vat(line, crm_index.get(line.crm_record_id or ""), erp_index.get(line.erp_record_id or ""))
        for line in lines
    ]
    return [*shown, *(_no_invoice_line(record) for record in period.no_invoice)]

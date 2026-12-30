"""Invoice matching, cross-date tolerance, and duplicate handling."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from services.reconciliation.compare import compare_pair, duplicate_remark, pair_remark
from services.reconciliation.models import Contribution, ReconciliationResult, SourceRecord


def _group_label(record: SourceRecord, key: str) -> tuple[str, str]:
    raw = record.normalized.get(key, "")
    shown = record.display.get(key) or "Unspecified"
    if not raw:
        return "unspecified", "Unspecified"
    return raw, shown


def _pair_status(
    crm: SourceRecord,
    erp: SourceRecord,
    tolerance: Decimal,
) -> tuple[str, int, tuple[str, ...], str]:
    assert crm.business_date is not None and erp.business_date is not None
    day_delta = (erp.business_date - crm.business_date).days
    differences = tuple(compare_pair(crm, erp, tolerance))
    if differences:
        return "field_mismatch", day_delta, differences, pair_remark(differences, day_delta)
    if day_delta != 0:
        return "cross_date_match", day_delta, (), pair_remark((), day_delta)
    return "same_day_match", day_delta, (), ""


def _crm_atom(
    crm: SourceRecord,
    *,
    status: str,
    remark: str,
    erp: SourceRecord | None = None,
    day_delta: int | None = None,
    differences: tuple[str, ...] = (),
    include_erp: bool = False,
) -> Contribution:
    description_key, description = _group_label(crm, "report_type")
    channel_key, channel = _group_label(crm, "channel")
    location_key, location = _group_label(crm, "location")
    assert crm.business_date is not None
    return Contribution(
        status=status,
        invoice_number=crm.invoice_number,
        group_date=crm.business_date,
        description_key=description_key,
        description=description,
        channel_key=channel_key,
        channel=channel,
        crm_count=1,
        crm_amount=crm.amount("total_price"),
        erp_count=1 if include_erp and erp is not None else 0,
        erp_amount=erp.amount("total_price") if include_erp and erp is not None else Decimal("0.00"),
        remark=remark,
        crm_date=crm.business_date,
        erp_date=erp.business_date if erp is not None else None,
        day_delta=day_delta,
        differences=differences,
        crm_record_id=crm.record_id,
        erp_record_id=erp.record_id if include_erp and erp is not None else None,
        location_key=location_key,
        location=location,
    )


def _erp_atom(erp: SourceRecord, *, status: str, remark: str) -> Contribution:
    description_key, description = _group_label(erp, "report_type")
    channel_key, channel = _group_label(erp, "channel")
    location_key, location = _group_label(erp, "location")
    assert erp.business_date is not None
    return Contribution(
        status=status,
        invoice_number=erp.invoice_number,
        group_date=erp.business_date,
        description_key=description_key,
        description=description,
        channel_key=channel_key,
        channel=channel,
        crm_count=0,
        crm_amount=Decimal("0.00"),
        erp_count=1,
        erp_amount=erp.amount("total_price"),
        remark=remark,
        erp_date=erp.business_date,
        erp_record_id=erp.record_id,
        location_key=location_key,
        location=location,
    )


def reconcile_date(
    crm_records: list[SourceRecord],
    erp_records: list[SourceRecord],
    report_date: date,
    *,
    past_days: int,
    future_days: int,
    tolerance: Decimal,
) -> ReconciliationResult:
    """Reconcile CRM date `report_date` against ERP rows inside the tolerance window.

    Invoice number is the only match key. A shared amount does not pair records.
    One ERP row is paired with at most one CRM row. Duplicate invoice numbers are
    reported and left unmatched.
    """
    crm_start = report_date - timedelta(days=future_days)
    crm_end = report_date + timedelta(days=past_days)
    erp_start = report_date - timedelta(days=past_days)
    erp_end = report_date + timedelta(days=future_days)

    crm_context = [
        row
        for row in crm_records
        if row.source == "crm"
        and row.business_date is not None
        and row.invoice_number
        and crm_start <= row.business_date <= crm_end
    ]
    erp_context = [
        row
        for row in erp_records
        if row.source == "erp"
        and row.business_date is not None
        and row.invoice_number
        and erp_start <= row.business_date <= erp_end
    ]
    crm_by_invoice: dict[str, list[SourceRecord]] = defaultdict(list)
    erp_by_invoice: dict[str, list[SourceRecord]] = defaultdict(list)
    for row in crm_context:
        crm_by_invoice[row.invoice_number].append(row)
    for row in erp_context:
        erp_by_invoice[row.invoice_number].append(row)

    lines: list[Contribution] = []
    for invoice in sorted(set(crm_by_invoice) | set(erp_by_invoice)):
        crm_rows = crm_by_invoice.get(invoice, [])
        erp_rows = erp_by_invoice.get(invoice, [])
        crm_on_day = [row for row in crm_rows if row.business_date == report_date]
        erp_on_day = [row for row in erp_rows if row.business_date == report_date]
        unique_pair = len(crm_rows) == 1 and len(erp_rows) == 1

        if crm_on_day and unique_pair:
            crm = crm_rows[0]
            erp = erp_rows[0]
            status, day_delta, differences, remark = _pair_status(crm, erp, tolerance)
            lines.append(
                _crm_atom(
                    crm,
                    status=status,
                    remark=remark,
                    erp=erp,
                    day_delta=day_delta,
                    differences=differences,
                    include_erp=True,
                )
            )
        elif crm_on_day:
            ambiguous = len(crm_rows) > 1 or len(erp_rows) > 1
            for crm in crm_on_day:
                if ambiguous:
                    lines.append(
                        _crm_atom(
                            crm,
                            status="duplicate",
                            remark=duplicate_remark(len(crm_rows), len(erp_rows)),
                        )
                    )
                else:
                    lines.append(
                        _crm_atom(
                            crm,
                            status="missing_in_erp",
                            remark="Missing in ERP",
                        )
                    )

        explained_elsewhere = unique_pair and crm_rows[0].business_date != report_date
        if erp_on_day and not (unique_pair and crm_rows and crm_rows[0].business_date == report_date) and not explained_elsewhere:
            ambiguous = len(crm_rows) > 1 or len(erp_rows) > 1
            for erp in erp_on_day:
                if ambiguous:
                    lines.append(_erp_atom(erp, status="duplicate", remark=duplicate_remark(len(crm_rows), len(erp_rows))))
                elif not crm_rows:
                    lines.append(_erp_atom(erp, status="missing_in_crm", remark="Missing in CRM"))

    return ReconciliationResult(report_date=report_date, lines=lines)


def reconcile_range(
    crm_records: list[SourceRecord],
    erp_records: list[SourceRecord],
    start: date,
    end: date,
    *,
    past_days: int,
    future_days: int,
    tolerance: Decimal,
) -> list[Contribution]:
    """Run the daily engine for each date in the inclusive range."""
    if end < start:
        return []
    lines: list[Contribution] = []
    current = start
    while current <= end:
        lines.extend(
            reconcile_date(
                crm_records,
                erp_records,
                current,
                past_days=past_days,
                future_days=future_days,
                tolerance=tolerance,
            ).lines
        )
        current += timedelta(days=1)
    return lines

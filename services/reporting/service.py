"""Date reports and field comparisons built only from source records."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

from services.calendar_utils import format_business_date
from services.i18n import normalize_lang, t
from services.reconciliation.engine import reconcile_range
from services.reconciliation.fields import label_for
from services.reconciliation.models import Contribution, SourceRecord
from services.reconciliation.normalizer import comparison_text, parse_money
from services.reports.excel_report import build_workbook, workbook_subtitle
from services.reports.summary import SUMMARY_HEADERS, SummaryReport, build_summary, format_count, format_money
from services.reporting.source import load_records

MAX_RANGE_DAYS = 62

_CLEAR_REMARKS = frozenset(
    {
        "matched",
        "no issues",
        "successfully reconciled",
        "subtotal",
        "grand total",
    }
)

LINE_COLUMNS = [
    "Invoice",
    "Status",
    "CRM Date",
    "ERP Date",
    "Description",
    "Channel",
    "CRM Amount",
    "ERP Amount",
    "Difference",
    "Remark",
]


def default_recent_range(today: date, retention_days: int) -> tuple[date, date]:
    return today - timedelta(days=retention_days - 1), today


def range_is_too_long(start: date, end: date) -> bool:
    return (end - start).days > MAX_RANGE_DAYS


def totals_from_lines(lines: list[Contribution]) -> dict[str, str]:
    crm_count = sum(line.crm_count for line in lines)
    erp_count = sum(line.erp_count for line in lines)
    crm_amount = sum((line.crm_amount for line in lines), start=line_zero())
    erp_amount = sum((line.erp_amount for line in lines), start=line_zero())
    return {
        "crm_enquiries": format_count(crm_count),
        "crm_amount": format_money(crm_amount),
        "erp_enquiries": format_count(erp_count),
        "erp_amount": format_money(erp_amount),
        "enquiry_variance": format_count(crm_count - erp_count),
        "amount_variance": format_money(crm_amount - erp_amount),
    }


def _record_matches(record: SourceRecord, filters: tuple[tuple[str, str], ...]) -> bool:
    for field_name, value in filters:
        actual = record.normalized.get(field_name, "")
        if field_name in {"total_price", "unit_price", "vat", "amount"}:
            if actual != parse_money(value):
                return False
        elif comparison_text(value) not in actual:
            return False
    return True


def _restrict(
    crm: list[SourceRecord],
    erp: list[SourceRecord],
    invoices: tuple[str, ...],
    filters: tuple[tuple[str, str], ...],
) -> tuple[list[SourceRecord], list[SourceRecord]]:
    requested = {comparison_text(invoice) for invoice in invoices} or None
    matched = {record.invoice_number for record in [*crm, *erp] if _record_matches(record, filters)} if filters else None
    if requested is not None and matched is not None:
        wanted = requested & matched
    else:
        wanted = requested if requested is not None else matched
    if wanted is None:
        return crm, erp
    return (
        [record for record in crm if record.invoice_number in wanted],
        [record for record in erp if record.invoice_number in wanted],
    )


def line_zero():
    from decimal import Decimal

    return Decimal("0.00")


def display_remark(remark: str) -> str:
    """Hide success and total labels in the on-screen table. Workbook text is unchanged."""
    if remark.strip().casefold() in _CLEAR_REMARKS:
        return ""
    return remark


_AMOUNT_LABELS = frozenset({"Unit Price", "Total Price", "Amount", "VAT"})
_PAYMENT_METHOD_LABELS = frozenset({"Method of Payment", "Payment method", "Payment Method"})


def _difference_labels(differences: tuple[str, ...]) -> set[str]:
    return {item.split(" differs", 1)[0].strip() for item in differences if " differs" in item}


def issue_totals(lines: list[Contribution]) -> dict[str, str]:
    """Status and field-difference counts for the on-screen period summary."""
    channel = amount = customer = report_type = payment_method = other = 0
    for line in lines:
        labels = _difference_labels(line.differences)
        if not labels:
            continue
        known = False
        if "Channel" in labels:
            channel += 1
            known = True
        if labels & _AMOUNT_LABELS:
            amount += 1
            known = True
        if "Customer" in labels:
            customer += 1
            known = True
        if "Report Type" in labels:
            report_type += 1
            known = True
        if labels & _PAYMENT_METHOD_LABELS:
            payment_method += 1
            known = True
        leftover = labels - {"Channel", "Customer", "Report Type"} - _AMOUNT_LABELS - _PAYMENT_METHOD_LABELS
        if leftover or not known:
            other += 1
    mismatch_invoices = {line.invoice_number for line in lines if line.status == "field_mismatch"}
    return {
        "matched": format_count(sum(1 for line in lines if line.status == "same_day_match")),
        "crm_only": format_count(sum(line.crm_count for line in lines if line.status == "missing_in_erp")),
        "erp_only": format_count(sum(line.erp_count for line in lines if line.status == "missing_in_crm")),
        "mismatched": format_count(sum(1 for line in lines if line.status == "field_mismatch")),
        "mismatch_invoices": format_count(len(mismatch_invoices)),
        "cross_date": format_count(sum(1 for line in lines if line.status == "cross_date_match")),
        "duplicate": format_count(sum(1 for line in lines if line.status == "duplicate")),
        "channel_differs": format_count(channel),
        "amount_differs": format_count(amount),
        "customer_differs": format_count(customer),
        "report_type_differs": format_count(report_type),
        "payment_method_differs": format_count(payment_method),
        "other_differs": format_count(other),
    }


def summary_preview(summary: SummaryReport, lines: list[Contribution] | None = None) -> dict:
    rows = []
    for line in summary.lines:
        row = line.as_row()
        row[-1] = display_remark(row[-1])
        rows.append(row)
    grand = summary.grand
    totals = {
        "crm_enquiries": format_count(grand.crm_count) if grand else "0",
        "crm_amount": format_money(grand.crm_amount) if grand else "0.00",
        "erp_enquiries": format_count(grand.erp_count) if grand else "0",
        "erp_amount": format_money(grand.erp_amount) if grand else "0.00",
        "enquiry_variance": format_count(grand.enquiry_variance) if grand else "0",
        "amount_variance": format_money(grand.amount_variance) if grand else "0.00",
    }
    if lines is not None:
        totals.update(issue_totals(lines))
    return {
        "title": summary.title,
        "columns": list(SUMMARY_HEADERS),
        "rows": rows,
        "totals": totals,
        "truncated": False,
    }


def line_preview(lines: list[Contribution], title: str) -> dict:
    rows = [
        [
            line.invoice_number,
            line.status.replace("_", " "),
            format_business_date(line.crm_date),
            format_business_date(line.erp_date),
            line.description,
            line.channel,
            format_money(line.crm_amount),
            format_money(line.erp_amount),
            format_money(line.amount_variance),
            display_remark(line.remark),
        ]
        for line in lines
    ]
    return {
        "title": title,
        "columns": LINE_COLUMNS,
        "rows": rows,
        "totals": totals_from_lines(lines),
        "truncated": False,
    }


def date_label(start: date, end: date) -> str:
    if start == end:
        return format_business_date(start)
    return f"{format_business_date(start)} to {format_business_date(end)}"


def narrate(lines: list[Contribution], label: str, source_name: str, language: str = "en") -> str:
    del source_name
    lang = normalize_lang(language)
    totals = totals_from_lines(lines)
    if totals["crm_enquiries"] == "0" and totals["erp_enquiries"] == "0":
        return t("no_records_for", lang, label=label)
    cross = sum(1 for line in lines if line.status == "cross_date_match")
    missing_erp = sum(line.crm_count for line in lines if line.status == "missing_in_erp")
    missing_crm = sum(line.erp_count for line in lines if line.status == "missing_in_crm")
    mismatches = sum(1 for line in lines if line.status == "field_mismatch")
    duplicates = sum(1 for line in lines if line.status == "duplicate")
    text = t(
        "recon_for",
        lang,
        label=label,
        crm_enquiries=totals["crm_enquiries"],
        crm_amount=totals["crm_amount"],
        erp_enquiries=totals["erp_enquiries"],
        erp_amount=totals["erp_amount"],
        enquiry_variance=totals["enquiry_variance"],
        amount_variance=totals["amount_variance"],
    )
    notes = []
    if cross:
        notes.append(t("note_cross", lang, n=cross))
    if missing_erp:
        notes.append(t("note_missing_erp", lang, n=missing_erp))
    if missing_crm:
        notes.append(t("note_missing_crm", lang, n=missing_crm))
    if mismatches:
        notes.append(t("note_mismatch", lang, n=mismatches))
    if duplicates:
        notes.append(t("note_duplicate", lang, n=duplicates))
    if notes:
        text += " " + ", ".join(notes) + "."
    return text


def render_report(
    reader,
    store,
    reports,
    config,
    *,
    start: date,
    end: date,
    today: date,
    generated_at: datetime,
    scheduled: bool,
    invoices: tuple[str, ...] = (),
    filters: tuple[tuple[str, str], ...] = (),
    status: str | None = None,
    difference_field: str | None = None,
    preview_mode: str = "summary",
    title: str = "Reconciliation Summary – CRM vs ERP",
    language: str = "en",
) -> dict:
    """Compare the range and store an Excel workbook. Numbers come only from the loaded records."""
    lang = normalize_lang(language)
    crm, erp, source_name = load_records(reader, store, config, start, end, today)
    crm, erp = _restrict(crm, erp, invoices, filters)
    lines = reconcile_range(
        crm,
        erp,
        start,
        end,
        past_days=config.cross_date_past_days,
        future_days=config.cross_date_future_days,
        tolerance=config.tolerance,
    )
    if difference_field:
        label = label_for(difference_field)
        lines = [line for line in lines if any(label in item for item in line.differences)]
    elif status:
        lines = [line for line in lines if line.status == status]
    summary = build_summary(lines)
    label = date_label(start, end)
    answer = narrate(lines, label, source_name, language=lang)
    preview = summary_preview(summary, lines) if preview_mode == "summary" else line_preview(lines, title)
    subtitle = workbook_subtitle(
        source=source_name,
        timezone_name=config.business_timezone,
        generated_at=generated_at,
        date_label=label,
    )
    content = build_workbook(
        summary,
        lines,
        subtitle=subtitle,
        run_info=[
            ("Report dates", label),
            ("Data source", source_name),
            ("Business timezone", config.business_timezone),
            ("Cross-date past days", str(config.cross_date_past_days)),
            ("Cross-date future days", str(config.cross_date_future_days)),
            ("Amount tolerance", str(config.tolerance)),
            ("Generated at", generated_at.isoformat()),
            ("CRM rows loaded", str(len(crm))),
            ("ERP rows loaded", str(len(erp))),
            ("Result rows", str(len(lines))),
        ],
    )
    single_date = start if start == end else None
    stored = reports.save(
        content,
        report_date=single_date,
        generated_at=generated_at,
        answer=answer,
        source=source_name,
        preview=preview,
        scheduled=scheduled,
    )
    run_id = uuid.uuid4().hex[:12]
    audit = []
    for index, line in enumerate(lines):
        audit.append(
            {
                "id": f"{run_id}_{index:05d}",
                "reportDate": line.group_date.isoformat(),
                "runId": run_id,
                "invoiceNumber": line.invoice_number,
                "status": line.status,
                "crmDate": line.crm_date.isoformat() if line.crm_date else "",
                "erpDate": line.erp_date.isoformat() if line.erp_date else "",
                "dayDelta": line.day_delta,
                "remark": line.remark,
                "differences": list(line.differences),
                "crmRecordId": line.crm_record_id or "",
                "erpRecordId": line.erp_record_id or "",
            }
        )
    try:
        store.write_audit(audit)
    except Exception:
        import logging

        logging.getLogger(__name__).exception("Match audit could not be saved")
    return {
        "answer": answer,
        "preview": preview,
        "source": source_name,
        "report_id": stored.report_id,
        "lines": lines,
    }

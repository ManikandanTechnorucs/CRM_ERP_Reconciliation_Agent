"""Question-shaped CRM and ERP analysis on top of the existing matcher."""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from services.ai.intent import QueryIntent
from services.calendar_utils import format_business_date
from services.i18n import normalize_lang, t
from services.reconciliation.engine import reconcile_range
from services.reconciliation.fields import COMPARE_FIELDS, MONEY_FIELDS, QUESTION_COMPARE_FIELDS, label_for, values_for
from services.reconciliation.models import Contribution, SourceRecord
from services.reconciliation.normalizer import comparison_text, parse_money
from services.reporting.service import date_label, display_remark, totals_from_lines
from services.reporting.source import load_available_records, load_records
from services.reports.excel_report import build_workbook, workbook_subtitle
from services.reports.summary import build_summary, format_count, format_money

logger = logging.getLogger(__name__)

_FAILED_STATUS = frozenset({"unsuccessful", "failed", "failure", "rejected", "declined", "error", "unsuccess"})
_STATUS_LABEL = {
    "same_day_match": "Matched",
    "field_mismatch": "Difference",
    "missing_in_erp": "Missing in ERP",
    "missing_in_crm": "Missing in CRM",
    "duplicate": "Duplicate",
    "cross_date_match": "Cross-date",
}
_OP_WORD = {
    "equals": "is",
    "contains": "is",
    "gt": "greater than",
    "gte": "at least",
    "lt": "less than",
    "lte": "at most",
}
_OFFICIAL_FIELDS = {key for key, _label, _kind in COMPARE_FIELDS}
_LIST_OPTIONAL = (
    ("payment_source", "Payment Source"),
    ("method_of_payment", "Payment Method"),
    ("location", "Location"),
    ("unit_price", "Unit Price"),
    ("vat", "VAT"),
    ("total_price", "Total Price"),
    ("application_id", "Application Id"),
    ("payment_id", "Payment Id"),
    ("superapp_payment_number", "SuperApp Payment Number"),
)


@dataclass
class LineView:
    line: Contribution
    crm: SourceRecord | None
    erp: SourceRecord | None


def _money_matches(actual: str, operator: str, expected: str) -> bool:
    if actual == "":
        return False
    parsed = parse_money(expected)
    if parsed == "":
        return False
    left = Decimal(actual)
    right = Decimal(parsed)
    if operator == "gt":
        return left > right
    if operator == "gte":
        return left >= right
    if operator == "lt":
        return left < right
    if operator == "lte":
        return left <= right
    return left == right


def _text_matches(candidates: list[str], operator: str, expected: str) -> bool:
    needle = comparison_text(expected)
    if not needle:
        return False
    if operator == "contains":
        return any(needle in item for item in candidates)
    return any(item == needle for item in candidates)


def _record_matches(record: SourceRecord, filters: tuple) -> bool:
    for item in filters:
        candidates = values_for(record.normalized, item.field)
        numeric = item.field in MONEY_FIELDS or item.operator in {"gt", "gte", "lt", "lte"}
        if numeric:
            if not any(_money_matches(value, item.operator, item.value) for value in candidates):
                return False
        elif not _text_matches(candidates, item.operator, item.value):
            return False
    return True


def _restrict(
    crm: list[SourceRecord],
    erp: list[SourceRecord],
    invoices: tuple[str, ...],
    filters: tuple,
) -> tuple[list[SourceRecord], list[SourceRecord]]:
    requested = {comparison_text(invoice) for invoice in invoices} or None
    if requested is None and not filters:
        return crm, erp
    crm_by: dict[str, list[SourceRecord]] = defaultdict(list)
    erp_by: dict[str, list[SourceRecord]] = defaultdict(list)
    for record in crm:
        crm_by[record.invoice_number].append(record)
    for record in erp:
        erp_by[record.invoice_number].append(record)
    wanted: set[str] = set()
    for invoice in set(crm_by) | set(erp_by):
        if requested is not None and invoice not in requested:
            continue
        crm_rows = crm_by.get(invoice, [])
        erp_rows = erp_by.get(invoice, [])
        if filters:
            crm_ok = any(_record_matches(row, filters) for row in crm_rows)
            erp_ok = any(_record_matches(row, filters) for row in erp_rows)
            if not crm_ok and not erp_ok:
                continue
        wanted.add(invoice)
    return (
        [record for record in crm if record.invoice_number in wanted],
        [record for record in erp if record.invoice_number in wanted],
    )


def _failed_business_status(record: SourceRecord) -> bool:
    return record.normalized.get("transaction_status", "") in _FAILED_STATUS


def _field_differs(crm: SourceRecord | None, erp: SourceRecord | None, field_name: str, tolerance: Decimal) -> bool:
    if crm is None or erp is None:
        return False
    left = (values_for(crm.normalized, field_name) or [""])[0]
    right = (values_for(erp.normalized, field_name) or [""])[0]
    if field_name not in _OFFICIAL_FIELDS and (left == "" or right == ""):
        return False
    if field_name in MONEY_FIELDS:
        if left == "" and right == "":
            return False
        if left == "" or right == "":
            return True
        return abs(Decimal(left) - Decimal(right)) > tolerance
    return left != right


def _mentions(line: Contribution, field_name: str) -> bool:
    label = label_for(field_name)
    prefix = f"{label} differs"
    return any(item.startswith(prefix) for item in line.differences)


def _requested_diff(view: LineView, fields: tuple[str, ...], tolerance: Decimal) -> bool:
    return any(_mentions(view.line, field_name) or _field_differs(view.crm, view.erp, field_name, tolerance) for field_name in fields)


def _amount_differs(view: LineView, tolerance: Decimal) -> bool:
    if view.crm is None or view.erp is None:
        return False
    return abs(view.line.amount_variance) > tolerance


def _keep(view: LineView, intent: QueryIntent, tolerance: Decimal) -> bool:
    status = intent.status
    if status == "issues":
        if view.line.status == "same_day_match":
            return False
    elif status == "unsuccessful":
        if view.line.status in {"same_day_match", "missing_in_erp"}:
            return False
        if view.erp is None and view.line.erp_count == 0:
            return False
    elif status == "field_mismatch":
        if view.line.status != "field_mismatch":
            return False
    elif status and view.line.status != status:
        return False
    fields = intent.difference_fields
    if "amount" in fields:
        if not _amount_differs(view, tolerance):
            return False
        fields = tuple(field_name for field_name in fields if field_name not in {"amount", "total_price"})
    if fields and not _requested_diff(view, fields, tolerance):
        return False
    return True


def _lang(intent: QueryIntent) -> str:
    return normalize_lang(getattr(intent, "language", "en"))


def _scope(intent: QueryIntent) -> str:
    lang = _lang(intent)
    parts: list[str] = []
    for item in intent.filters:
        if item.field == "subject":
            parts.append(item.value)
        else:
            parts.append(
                t(
                    "scope_op",
                    lang,
                    label=label_for(item.field),
                    op=_OP_WORD.get(item.operator, "is"),
                    value=item.value,
                )
            )
    if intent.invoices and len(intent.invoices) <= 3:
        parts.append(t("invoice_prefix", lang, invoices=", ".join(intent.invoices)))
    elif intent.invoices:
        parts.append(t("these_invoices", lang))
    if intent.date_from and intent.date_to:
        parts.append(date_label(intent.date_from, intent.date_to))
    return ", ".join(parts) if parts else t("selected_period", lang)


def _empty_answer(intent: QueryIntent, had_rows: bool) -> str:
    lang = _lang(intent)
    scope = _scope(intent)
    if not had_rows:
        return t("no_tx_for", lang, scope=scope)
    if intent.status == "missing_in_erp":
        return t("no_missing_erp", lang, scope=scope)
    if intent.status == "missing_in_crm":
        return t("no_missing_crm", lang, scope=scope)
    if intent.status == "duplicate":
        return t("no_duplicates", lang, scope=scope)
    if intent.status == "unsuccessful":
        return t("no_unsuccessful", lang, scope=scope)
    if intent.category == "amount_variance" or "amount" in intent.difference_fields:
        return t("no_amount_variance", lang, scope=scope)
    if intent.status in {"issues", "field_mismatch"} or intent.difference_fields:
        return t("no_differences", lang, scope=scope)
    return t("no_tx_for", lang, scope=scope)


def _status_text(status: str) -> str:
    return _STATUS_LABEL.get(status, status.replace("_", " ").title())


def _invoice_text(view: LineView) -> str:
    if view.crm and view.crm.invoice_display:
        return view.crm.invoice_display
    if view.erp and view.erp.invoice_display:
        return view.erp.invoice_display
    return view.line.invoice_number


def _shown(view: LineView, field_name: str) -> str:
    for record in (view.crm, view.erp):
        if record is None:
            continue
        values = values_for(record.display, field_name)
        if values:
            return values[0]
    return ""


def _side_text(record: SourceRecord | None, field_name: str) -> str:
    if record is None:
        return ""
    values = values_for(record.display, field_name)
    return values[0] if values else ""


def _issue_counts(lines: list[Contribution], language: str = "en") -> list[str]:
    lang = normalize_lang(language)
    notes: list[str] = []
    missing_erp = sum(line.crm_count for line in lines if line.status == "missing_in_erp")
    missing_crm = sum(line.erp_count for line in lines if line.status == "missing_in_crm")
    mismatches = sum(1 for line in lines if line.status == "field_mismatch")
    duplicates = sum(1 for line in lines if line.status == "duplicate")
    cross = sum(1 for line in lines if line.status == "cross_date_match")
    if mismatches:
        notes.append(t("note_differ", lang, n=mismatches))
    if missing_erp:
        notes.append(t("note_missing_erp", lang, n=missing_erp))
    if missing_crm:
        notes.append(t("note_missing_crm", lang, n=missing_crm))
    if duplicates:
        notes.append(t("note_duplicate", lang, n=duplicates))
    if cross:
        notes.append(t("note_cross_short", lang, n=cross))
    return notes


_CATEGORY_TITLES = {
    "amount_variance": "Amount variance transactions",
    "crm_only": "CRM-only transactions",
    "erp_only": "ERP-only transactions",
    "duplicate": "Duplicate transactions",
    "channel_difference": "Channel differences",
    "customer_difference": "Customer differences",
    "payment_method_difference": "Payment method differences",
    "report_type_difference": "Report type differences",
    "payment_source_difference": "Payment source differences",
    "vat_difference": "VAT differences",
    "issues": "Differences",
}


def _preview_title(intent: QueryIntent, fallback: str) -> str:
    return _CATEGORY_TITLES.get(intent.category, fallback)


def _invoice_samples(views: list[LineView], limit: int = 8) -> str:
    invoices = list(dict.fromkeys(_invoice_text(view) for view in views))
    shown = invoices[:limit]
    extra = len(invoices) - len(shown)
    text = ", ".join(shown)
    if extra > 0:
        text += f", and {extra} more"
    return text


def _category_answer(views: list[LineView], intent: QueryIntent) -> str | None:
    category = intent.category
    if not category or category == "overall":
        return None
    lang = _lang(intent)
    scope = _scope(intent)
    totals = totals_from_lines([view.line for view in views])
    n = len(views)
    if category == "amount_variance":
        text = t(
            "amount_variance_answer",
            lang,
            scope=scope,
            n=n,
            crm_amount=totals["crm_amount"],
            erp_amount=totals["erp_amount"],
            amount_variance=totals["amount_variance"],
        )
    elif category == "crm_only":
        text = t("crm_only_answer", lang, scope=scope, n=n, crm_amount=totals["crm_amount"])
    elif category == "erp_only":
        text = t("erp_only_answer", lang, scope=scope, n=n, erp_amount=totals["erp_amount"])
    elif category == "duplicate":
        text = t(
            "duplicate_answer",
            lang,
            scope=scope,
            n=n,
            crm_amount=totals["crm_amount"],
            erp_amount=totals["erp_amount"],
        )
    elif category.endswith("_difference") or category == "issues":
        names = ", ".join(label_for(field_name) for field_name in intent.difference_fields)
        if not names:
            names = "reconciliation fields" if lang == "en" else "حقول المطابقة"
        text = t(
            "field_difference_answer",
            lang,
            scope=scope,
            n=n,
            names=names,
            crm_amount=totals["crm_amount"],
            erp_amount=totals["erp_amount"],
            amount_variance=totals["amount_variance"],
        )
    else:
        return None
    if intent.wants_details:
        text += t("invoice_samples", lang, invoices=_invoice_samples(views))
    return text


def _list_answer(views: list[LineView], intent: QueryIntent) -> str:
    lang = _lang(intent)
    lines = [view.line for view in views]
    totals = totals_from_lines(lines)
    scope = _scope(intent)
    text = t(
        "list_totals",
        lang,
        scope=scope,
        crm_enquiries=totals["crm_enquiries"],
        crm_amount=totals["crm_amount"],
        erp_enquiries=totals["erp_enquiries"],
        erp_amount=totals["erp_amount"],
    )
    notes = _issue_counts(lines, lang)
    if notes:
        text += " " + ", ".join(notes) + "."
    customer_filters = [item for item in intent.filters if item.field in {"customer", "subject"}]
    if customer_filters:
        invoices = len({view.line.invoice_number for view in views})
        channels = sorted({view.line.channel for view in views if view.line.channel and view.line.channel != "Unspecified"})
        text += t("invoices_count", lang, n=invoices)
        if channels:
            text += t("channels_list", lang, channels=", ".join(channels))
    return text


def _compare_answer(views: list[LineView], intent: QueryIntent, tolerance: Decimal) -> str:
    lang = _lang(intent)
    scope = _scope(intent)
    if len(views) == 1:
        return _one_invoice_answer(views[0], tolerance, lang)
    lines = [view.line for view in views]
    totals = totals_from_lines(lines)
    text = t(
        "compare_totals",
        lang,
        scope=scope,
        crm_enquiries=totals["crm_enquiries"],
        crm_amount=totals["crm_amount"],
        erp_enquiries=totals["erp_enquiries"],
        erp_amount=totals["erp_amount"],
        amount_variance=totals["amount_variance"],
    )
    notes = _issue_counts(lines, lang)
    if intent.difference_fields:
        differed = sum(1 for view in views if _requested_diff(view, intent.difference_fields, tolerance))
        names = ", ".join(label_for(field_name) for field_name in intent.difference_fields)
        text += t("differ_on_fields", lang, differed=differed, total=len(views), names=names)
    elif notes:
        text += " " + ", ".join(notes) + "."
    else:
        text += t("fields_agree", lang)
    return text


def _one_invoice_answer(view: LineView, tolerance: Decimal, language: str = "en") -> str:
    lang = normalize_lang(language)
    invoice = _invoice_text(view)
    blank = t("blank", lang)
    if view.crm and not view.erp:
        amount = format_money(view.line.crm_amount)
        return t("invoice_missing_erp", lang, invoice=invoice, amount=amount)
    if view.erp and not view.crm:
        amount = format_money(view.line.erp_amount)
        return t("invoice_missing_crm", lang, invoice=invoice, amount=amount)
    official: list[str] = []
    extra: list[str] = []
    for field_name, label, _kind in QUESTION_COMPARE_FIELDS:
        if not _field_differs(view.crm, view.erp, field_name, tolerance) and not _mentions(view.line, field_name):
            continue
        left = _side_text(view.crm, field_name) or blank
        right = _side_text(view.erp, field_name) or blank
        sentence = t("field_side", lang, label=label, left=left, right=right)
        if field_name in _OFFICIAL_FIELDS:
            official.append(sentence)
        else:
            extra.append(sentence)
    if view.line.day_delta not in (None, 0):
        official.append(
            t(
                "dates_differ",
                lang,
                crm_date=format_business_date(view.line.crm_date),
                erp_date=format_business_date(view.line.erp_date),
            )
        )
    if view.line.status == "duplicate" and not official:
        return t("invoice_duplicated", lang, invoice=invoice, remark=view.line.remark)
    if not official and view.line.status == "same_day_match":
        total = _side_text(view.crm, "total_price") or format_money(view.line.crm_amount)
        customer = _side_text(view.crm, "customer") or _side_text(view.erp, "customer")
        text = t("invoice_matches", lang, invoice=invoice, total=total)
        if customer:
            text += t("customer_suffix", lang, customer=customer)
        if extra:
            text += " " + "; ".join(extra) + "."
        return text
    detail = "; ".join([*official, *extra])
    return t("invoice_differs", lang, invoice=invoice, detail=detail)


def _explain_answer(views: list[LineView], intent: QueryIntent, tolerance: Decimal) -> str:
    lang = _lang(intent)
    if len(views) == 1 and (intent.invoices or intent.use_context):
        return _one_invoice_answer(views[0], tolerance, lang)
    scope = _scope(intent)
    notes = _issue_counts([view.line for view in views], lang)
    lead = t("explain_lead", lang, scope=scope, n=len(views))
    if notes:
        lead += " " + ", ".join(notes) + "."
    samples: list[str] = []
    seen: set[str] = set()
    for view in views:
        invoice = _invoice_text(view)
        if invoice in seen:
            continue
        seen.add(invoice)
        if len(samples) >= 5:
            break
        if view.line.differences:
            samples.append(f"{invoice}: {'; '.join(view.line.differences)}")
        elif view.line.remark:
            samples.append(f"{invoice}: {view.line.remark}")
        else:
            samples.append(f"{invoice}: {_status_text(view.line.status)}")
    if samples:
        lead += " " + " ".join(samples)
        if len(views) > 5:
            lead += t("another_listed", lang, n=len(views) - 5)
    return lead


def _rank_answer(rows: list[list[str]], intent: QueryIntent) -> str:
    lang = _lang(intent)
    scope = _scope(intent)
    if not rows:
        return t("no_tx_for", lang, scope=scope)
    top = rows[0]
    labels = {
        "channel": ("group_channel", "group_channels"),
        "date": ("group_date", "group_dates"),
        "customer": ("group_customer", "group_customers"),
        "report_type": ("group_report_type", "group_report_types"),
        "payment_source": ("group_payment_source", "group_payment_sources"),
    }
    singular_key, plural_key = labels.get(intent.group_by or "channel", labels["channel"])
    singular, plural = t(singular_key, lang), t(plural_key, lang)
    if intent.metric == "amount":
        headline = t(
            "rank_amount",
            lang,
            top=top[0],
            scope=scope,
            crm_amount=top[3],
            erp_amount=top[4],
        )
    elif intent.metric == "difference_count":
        headline = t("rank_diff", lang, top=top[0], scope=scope, n=top[5])
    else:
        headline = t(
            "rank_count",
            lang,
            top=top[0],
            scope=scope,
            crm_count=top[1],
            erp_count=top[2],
        )
    if len(rows) > 1:
        noun = singular if len(rows) == 1 else plural
        headline += t("rank_listed", lang, n=len(rows), noun=noun)
    return headline


def _friendly_totals(lines: list[Contribution]) -> dict[str, str]:
    totals = totals_from_lines(lines)
    return {
        "CRM transactions": totals["crm_enquiries"],
        "CRM amount": totals["crm_amount"],
        "ERP transactions": totals["erp_enquiries"],
        "ERP amount": totals["erp_amount"],
        "Count difference": totals["enquiry_variance"],
        "Amount difference": totals["amount_variance"],
    }


def _list_table(views: list[LineView], intent: QueryIntent) -> dict:
    asked = {item.field for item in intent.filters} | set(intent.difference_fields)
    optional = [(field_name, heading) for field_name, heading in _LIST_OPTIONAL if field_name in asked]
    columns = ["Invoice", "Date", "Customer", "Channel", "Report Type", *[heading for _field, heading in optional], "CRM Amount", "ERP Amount", "Difference", "Status", "Remark"]
    rows = []
    for view in views:
        row = [
            _invoice_text(view),
            format_business_date(view.line.crm_date or view.line.erp_date),
            _shown(view, "customer"),
            view.line.channel,
            view.line.description,
            *[_shown(view, field_name) for field_name, _heading in optional],
            format_money(view.line.crm_amount),
            format_money(view.line.erp_amount),
            format_money(view.line.amount_variance),
            _status_text(view.line.status),
            display_remark(view.line.remark),
        ]
        rows.append(row)
    return {
        "title": _preview_title(intent, "Transactions"),
        "columns": columns,
        "rows": rows,
        "totals": _friendly_totals([view.line for view in views]),
        "truncated": False,
    }


def _compare_table(views: list[LineView], intent: QueryIntent, tolerance: Decimal) -> dict:
    if len(views) == 1 and not intent.difference_fields:
        view = views[0]
        columns = ["Field", "CRM", "ERP", "Result"]
        rows = []
        for field_name, label, _kind in QUESTION_COMPARE_FIELDS:
            left = _side_text(view.crm, field_name)
            right = _side_text(view.erp, field_name)
            differs = _field_differs(view.crm, view.erp, field_name, tolerance) or _mentions(view.line, field_name)
            if not left and not right:
                continue
            if left and not right:
                result = "Only in CRM"
            elif right and not left:
                result = "Only in ERP"
            else:
                result = "Differs" if differs else "Matches"
            rows.append([label, left or "-", right or "-", result])
        if view.line.crm_date or view.line.erp_date:
            crm_date = format_business_date(view.line.crm_date)
            erp_date = format_business_date(view.line.erp_date)
            if crm_date and not erp_date:
                date_result = "Only in CRM"
            elif erp_date and not crm_date:
                date_result = "Only in ERP"
            else:
                date_result = "Matches" if view.line.day_delta in (None, 0) else "Differs"
            rows.insert(
                1,
                [
                    "Date",
                    crm_date or "-",
                    erp_date or "-",
                    date_result,
                ],
            )
        return {
            "title": f"Invoice {_invoice_text(view)}",
            "columns": columns,
            "rows": rows,
            "totals": _friendly_totals([view.line]),
            "truncated": False,
        }
    extra = []
    if "vat" in intent.difference_fields:
        extra = ["CRM VAT", "ERP VAT"]
    columns = ["Invoice", "Customer", "Status", *extra, "CRM Amount", "ERP Amount", "Difference", "Remark"]
    rows = []
    for view in views:
        middle = []
        if extra:
            middle = [_side_text(view.crm, "vat"), _side_text(view.erp, "vat")]
        rows.append(
            [
                _invoice_text(view),
                _shown(view, "customer"),
                _status_text(view.line.status),
                *middle,
                format_money(view.line.crm_amount),
                format_money(view.line.erp_amount),
                format_money(view.line.amount_variance),
                display_remark(view.line.remark) or "; ".join(view.line.differences),
            ]
        )
    return {
        "title": "CRM and ERP comparison",
        "columns": columns,
        "rows": rows,
        "totals": _friendly_totals([view.line for view in views]),
        "truncated": False,
    }


def _explain_table(views: list[LineView], tolerance: Decimal, intent: QueryIntent | None = None) -> dict:
    if len(views) == 1 and views[0].crm is not None and views[0].erp is not None:
        view = views[0]
        columns = ["Field", "CRM", "ERP"]
        rows = []
        for field_name, label, _kind in QUESTION_COMPARE_FIELDS:
            if not (_field_differs(view.crm, view.erp, field_name, tolerance) or _mentions(view.line, field_name)):
                continue
            rows.append([label, _side_text(view.crm, field_name) or "-", _side_text(view.erp, field_name) or "-"])
        if not rows:
            rows.append(["Status", _status_text(view.line.status), view.line.remark or _status_text(view.line.status)])
        return {
            "title": f"Invoice {_invoice_text(view)}",
            "columns": columns,
            "rows": rows,
            "totals": _friendly_totals([view.line]),
            "truncated": False,
        }
    columns = ["Invoice", "Status", "CRM Amount", "ERP Amount", "Difference", "Details"]
    rows = [
        [
            _invoice_text(view),
            _status_text(view.line.status),
            format_money(view.line.crm_amount),
            format_money(view.line.erp_amount),
            format_money(view.line.amount_variance),
            "; ".join(view.line.differences) or view.line.remark,
        ]
        for view in views
    ]
    return {
        "title": _preview_title(intent, "Differences") if intent else "Differences",
        "columns": columns,
        "rows": rows,
        "totals": _friendly_totals([view.line for view in views]),
        "truncated": False,
    }


_RANK_HEADINGS = {
    "date": "Date",
    "customer": "Customer",
    "channel": "Channel",
    "report_type": "Report Type",
    "payment_source": "Payment Source",
}
_RANK_TITLES = {
    ("date", "amount"): "Date revenue",
    ("date", "count"): "Transactions by date",
    ("date", "difference_count"): "Differences by date",
    ("customer", "amount"): "Customer revenue",
    ("customer", "count"): "Transactions by customer",
    ("customer", "difference_count"): "Differences by customer",
    ("channel", "amount"): "Channel revenue",
    ("channel", "count"): "Channels",
    ("channel", "difference_count"): "Differences by channel",
    ("report_type", "amount"): "Report type revenue",
    ("report_type", "count"): "Transactions by report type",
    ("report_type", "difference_count"): "Differences by report type",
    ("payment_source", "amount"): "Payment source revenue",
    ("payment_source", "count"): "Transactions by payment source",
    ("payment_source", "difference_count"): "Differences by payment source",
}


def _rank_key(view: LineView, group: str) -> str:
    if group == "date":
        return format_business_date(view.line.group_date)
    if group == "customer":
        return _shown(view, "customer") or "Unspecified"
    if group == "report_type":
        return view.line.description or _shown(view, "report_type") or "Unspecified"
    if group == "payment_source":
        return _shown(view, "payment_source") or "Unspecified"
    return view.line.channel or "Unspecified"


def _rank_table(views: list[LineView], intent: QueryIntent) -> tuple[dict, list[list[str]]]:
    group = intent.group_by if intent.group_by in _RANK_HEADINGS else "channel"
    buckets: dict[str, dict] = {}
    for view in views:
        key = _rank_key(view, group)
        bucket = buckets.setdefault(
            key,
            {"crm_count": 0, "erp_count": 0, "crm_amount": Decimal("0.00"), "erp_amount": Decimal("0.00"), "differences": 0},
        )
        bucket["crm_count"] += view.line.crm_count
        bucket["erp_count"] += view.line.erp_count
        bucket["crm_amount"] += view.line.crm_amount
        bucket["erp_amount"] += view.line.erp_amount
        if view.line.status != "same_day_match":
            bucket["differences"] += 1
    metric = intent.metric or "count"

    def sort_value(item: tuple[str, dict]) -> Decimal:
        data = item[1]
        if metric == "amount":
            return Decimal(data["crm_amount"])
        if metric == "difference_count":
            return Decimal(data["differences"])
        return Decimal(data["crm_count"] + data["erp_count"])

    ordered = sorted(buckets.items(), key=sort_value, reverse=True)
    heading = _RANK_HEADINGS[group]
    columns = [heading, "CRM transactions", "ERP transactions", "CRM amount", "ERP amount", "Differences"]
    rows = [
        [
            name,
            format_count(data["crm_count"]),
            format_count(data["erp_count"]),
            format_money(data["crm_amount"]),
            format_money(data["erp_amount"]),
            format_count(data["differences"]),
        ]
        for name, data in ordered
        if data["crm_count"] or data["erp_count"] or data["differences"]
    ]
    title = _RANK_TITLES.get((group, metric), _RANK_TITLES.get((group, "count"), "Channels"))
    preview = {
        "title": title,
        "columns": columns,
        "rows": rows,
        "totals": _friendly_totals([view.line for view in views]),
        "truncated": False,
    }
    return preview, rows


def _answer_for(operation: str, views: list[LineView], intent: QueryIntent, tolerance: Decimal, rank_rows: list[list[str]]) -> str:
    if operation == "rank":
        return _rank_answer(rank_rows, intent)
    category_answer = _category_answer(views, intent)
    if category_answer and not (len(views) == 1 and intent.invoices):
        return category_answer
    if operation == "compare":
        return _compare_answer(views, intent, tolerance)
    if operation == "explain":
        return _explain_answer(views, intent, tolerance)
    return _list_answer(views, intent)


def _preview_for(operation: str, views: list[LineView], intent: QueryIntent, tolerance: Decimal) -> tuple[dict, list[list[str]]]:
    if operation == "rank":
        preview, rows = _rank_table(views, intent)
        return _with_preview_meta(preview, intent), rows
    if len(views) == 1 and intent.invoices and operation in {"compare", "explain"}:
        preview = _compare_table(views, intent, tolerance) if operation == "compare" else _explain_table(views, tolerance, intent)
        return _with_preview_meta(preview, intent), []
    if intent.wants_details or intent.category:
        return _with_preview_meta(_list_table(views, intent), intent), []
    if operation == "compare":
        return _with_preview_meta(_compare_table(views, intent, tolerance), intent), []
    if operation == "explain":
        return _with_preview_meta(_explain_table(views, tolerance, intent), intent), []
    return _with_preview_meta(_list_table(views, intent), intent), []


def _with_preview_meta(preview: dict, intent: QueryIntent) -> dict:
    preview["focus"] = intent.category or None
    preview["show_details"] = bool(intent.wants_details)
    return preview


def _persist(reports, store, config, lines: list[Contribution], *, intent: QueryIntent, answer: str, preview: dict, source_name: str, generated_at: datetime, crm_count: int, erp_count: int) -> str:
    summary = build_summary(lines)
    if intent.date_from and intent.date_to:
        label = date_label(intent.date_from, intent.date_to)
    elif lines:
        dates = [line.group_date for line in lines]
        label = date_label(min(dates), max(dates))
    else:
        label = "Selected transactions"
    ranking = None
    if intent.operation == "rank" and preview.get("columns") and preview.get("rows"):
        ranking = {
            "title": preview.get("title") or "Ranking",
            "columns": list(preview["columns"]),
            "rows": [list(row) for row in preview["rows"]],
        }
    content = build_workbook(
        summary,
        lines,
        subtitle=workbook_subtitle(source=source_name, timezone_name=config.business_timezone, generated_at=generated_at, date_label=label),
        run_info=[
            ("Report dates", label),
            ("Data source", source_name),
            ("Business timezone", config.business_timezone),
            ("Question", intent.operation),
            ("CRM rows loaded", str(crm_count)),
            ("ERP rows loaded", str(erp_count)),
            ("Result rows", str(len(lines))),
        ],
        ranking=ranking,
    )
    single_date = intent.date_from if intent.date_from and intent.date_from == intent.date_to else None
    stored = reports.save(
        content,
        report_date=single_date,
        generated_at=generated_at,
        answer=answer,
        source=source_name,
        preview=preview,
        scheduled=False,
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
        logger.exception("Match audit could not be saved")
    return stored.report_id


def execute_query(reader, store, reports, config, *, intent: QueryIntent, today: date, generated_at: datetime) -> dict:
    """Load, match, and shape a reply for one planned question."""
    dated = intent.date_from is not None and intent.date_to is not None
    if dated:
        crm, erp, source_name = load_records(reader, store, config, intent.date_from, intent.date_to, today)
    else:
        crm, erp, source_name = load_available_records(reader, store, config, today)
    business_failure = intent.status == "unsuccessful" and any(_failed_business_status(record) for record in [*crm, *erp])
    if business_failure:
        failed = {record.invoice_number for record in [*crm, *erp] if _failed_business_status(record)}
        crm = [record for record in crm if record.invoice_number in failed]
        erp = [record for record in erp if record.invoice_number in failed]
    crm, erp = _restrict(crm, erp, intent.invoices, intent.filters)
    if not crm and not erp:
        return {
            "answer": _empty_answer(intent, False),
            "preview": None,
            "source": source_name,
            "report_id": None,
            "invoice_numbers": [],
        }
    start = intent.date_from
    end = intent.date_to
    if start is None or end is None:
        dates = [record.business_date for record in [*crm, *erp] if record.business_date is not None]
        if not dates:
            return {
                "answer": _empty_answer(intent, False),
                "preview": None,
                "source": source_name,
                "report_id": None,
                "invoice_numbers": [],
            }
        start = min(dates)
        end = max(dates)
    lines = reconcile_range(
        crm,
        erp,
        start,
        end,
        past_days=config.cross_date_past_days,
        future_days=config.cross_date_future_days,
        tolerance=config.tolerance,
    )
    crm_index = {record.record_id: record for record in crm}
    erp_index = {record.record_id: record for record in erp}
    views = [
        LineView(line, crm_index.get(line.crm_record_id or ""), erp_index.get(line.erp_record_id or ""))
        for line in lines
    ]
    had_rows = bool(views)
    if not business_failure:
        views = [view for view in views if _keep(view, intent, config.tolerance)]
    if not views:
        return {
            "answer": _empty_answer(intent, had_rows),
            "preview": None,
            "source": source_name,
            "report_id": None,
            "invoice_numbers": [],
        }
    operation = intent.operation if intent.operation in {"list", "compare", "rank", "explain"} else "list"
    preview, rank_rows = _preview_for(operation, views, intent, config.tolerance)
    answer = _answer_for(operation, views, intent, config.tolerance, rank_rows)
    if not preview["rows"]:
        return {
            "answer": _empty_answer(intent, had_rows),
            "preview": None,
            "source": source_name,
            "report_id": None,
            "invoice_numbers": [],
        }
    shown_lines = [view.line for view in views]
    report_id = _persist(
        reports,
        store,
        config,
        shown_lines,
        intent=intent,
        answer=answer,
        preview=preview,
        source_name=source_name,
        generated_at=generated_at,
        crm_count=len(crm),
        erp_count=len(erp),
    )
    invoice_numbers = list(dict.fromkeys(_invoice_text(view) for view in views))
    return {
        "answer": answer,
        "preview": preview,
        "source": source_name,
        "report_id": report_id,
        "invoice_numbers": invoice_numbers,
    }

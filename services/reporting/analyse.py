"""Question-shaped CRM and ERP answers on top of the existing matcher."""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal

from services.ai.intent import SUMMARY_KINDS, FieldFilter, QueryIntent
from services.calendar_utils import format_business_date
from services.i18n import normalize_lang, t
from services.reconciliation.fields import COMPARE_FIELDS, MONEY_FIELDS, QUESTION_COMPARE_FIELDS, SUBJECT_FIELDS, label_for, values_for
from services.reconciliation.models import Contribution, SourceRecord
from services.reconciliation.normalizer import comparison_text, parse_money
from services.reporting import figures as fig
from services.reporting.figures import LineView, aed, counted, difference_text, long_date, period_label
from services.reporting.prep import (
    NO_INVOICE,
    Period,
    amount_excluding_vat,
    crm_without_invoice,
    erp_status,
    load_everything,
    load_period,
    match_period,
)
from services.reporting.service import date_label, display_remark, no_data_text, people_by_record, summary_preview
from services.reports.excel_report import build_workbook, workbook_subtitle
from services.reports.summary import build_summary, format_count, format_money

logger = logging.getLogger(__name__)

# The full result is always in the Excel file.
MAX_SCREEN_ROWS = 200
_NAMED_LIMIT = 3
_OFFICIAL_FIELDS = {key for key, _label, _kind in COMPARE_FIELDS}
_OP_WORD = {"equals": "is", "contains": "is", "gt": "greater than", "gte": "at least", "lt": "less than", "lte": "at most"}
_STATUS_LABEL = {
    "same_day_match": "Matched",
    "field_mismatch": "Difference",
    "missing_in_erp": "Missing in ERP",
    "missing_in_crm": "Missing in CRM",
    "duplicate": "Duplicate",
    "cross_date_match": "Cross-date",
    NO_INVOICE: "No invoice number",
}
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
_KIND_CATEGORY = {"no_invoice": "no_invoice", "excluded": "excluded", "blank_channel": "blank_channel", "lookup": "lookup"}
_CATEGORY_TITLES = {
    "amount_variance": "Amount differences",
    "crm_only": "Invoices missing in ERP",
    "erp_only": "ERP entries not in CRM",
    "duplicate": "Invoices posted more than once",
    "channel_difference": "Channel differences",
    "customer_difference": "Customer differences",
    "payment_method_difference": "Payment method differences",
    "report_type_difference": "Report type differences",
    "payment_source_difference": "Payment source differences",
    "vat_difference": "VAT differences",
    "issues": "Differences",
    "no_invoice": "CRM records without an invoice number",
}
_GROUP_HEADING = {
    "date": "Date",
    "customer": "Customer",
    "channel": "Channel",
    "report_type": "Report Type",
    "payment_source": "Payment Source",
}
_RANK_TITLES = {
    ("date", "amount"): "Date revenue",
    ("date", "count"): "Transactions by date",
    ("customer", "amount"): "Customer revenue",
    ("customer", "count"): "Transactions by customer",
    ("channel", "amount"): "Channel revenue",
    ("channel", "count"): "Channels",
    ("report_type", "amount"): "Report type revenue",
    ("report_type", "count"): "Transactions by report type",
    ("payment_source", "amount"): "Payment source revenue",
    ("payment_source", "count"): "Transactions by payment source",
}
_EMPTY_KEYS = {
    "missing_erp": "no_missing_erp",
    "missing_crm": "no_missing_crm",
    "duplicate": "no_duplicates",
    "no_invoice": "none_no_invoice",
    "excluded": "none_excluded",
    "blank_channel": "none_blank_channel",
    "amount_difference": "no_amount_variance",
    "field_difference": "no_differences",
    "differences": "no_differences",
}


@dataclass
class _Result:
    """One shaped answer before it is stored."""

    answer: str
    preview: dict | None = None
    brief: str = ""
    views: list[LineView] = field(default_factory=list)
    # Workbook content. `table` is the first sheet when the question needs its own.
    table: dict | None = None
    with_summary: bool = False
    with_variance: bool = True


@dataclass
class _Ask:
    """Everything one answer needs."""

    intent: QueryIntent
    period: Period
    config: object
    lang: str
    scope: str
    views: list[LineView]

    @property
    def kind(self) -> str:
        return self.intent.question_kind

    @property
    def cause(self) -> str:
        return t("cause_unknown", self.lang) if self.intent.extras.get("cause") else ""


# --- Filters ---------------------------------------------------------------------------------------------------------


def _money_matches(actual: str, operator: str, expected: str) -> bool:
    parsed = parse_money(expected)
    if actual == "" or parsed == "":
        return False
    left, right = Decimal(actual), Decimal(parsed)
    return {"gt": left > right, "gte": left >= right, "lt": left < right, "lte": left <= right}.get(operator, left == right)


def _text_matches(candidates: list[str], operator: str, expected: str) -> bool:
    needle = comparison_text(expected)
    if not needle:
        return False
    return any(needle in item if operator == "contains" else item == needle for item in candidates)


def _record_matches(record: SourceRecord, filters: tuple[FieldFilter, ...]) -> bool:
    """Every field must match. Several named values of one field are alternatives."""
    text_fields: dict[str, bool] = {}
    for item in filters:
        candidates = values_for(record.normalized, item.field)
        if item.field in MONEY_FIELDS or item.operator in {"gt", "gte", "lt", "lte"}:
            if not any(_money_matches(value, item.operator, item.value) for value in candidates):
                return False
            continue
        text_fields[item.field] = text_fields.get(item.field, False) or _text_matches(candidates, item.operator, item.value)
    return all(text_fields.values())


def _resolve_filters(filters: tuple[FieldFilter, ...], period: Period) -> tuple[FieldFilter, ...]:
    """Prefer an exact value in the data, so 'BG' is Customer BG and not every name containing those letters."""
    records = [*period.crm, *period.erp, *period.no_invoice]
    resolved = []
    for item in filters:
        if item.field in MONEY_FIELDS or item.operator not in {"equals", "contains"}:
            resolved.append(item)
            continue
        needle = comparison_text(item.value)
        keys = ("channel", *(key for key in SUBJECT_FIELDS if key != "channel")) if item.field == "subject" else (item.field,)
        chosen = item
        for key in keys:
            known = {value for record in records for value in values_for(record.normalized, key)}
            exact = next((value for value in (needle, f"customer {needle}") if value in known), None)
            if exact:
                name = key if item.field == "subject" and key in {"channel", "customer", "payment_source"} else item.field
                shown = next(
                    (text for record in records for text in values_for(record.display, key) if comparison_text(text) == exact), item.value
                )
                chosen = FieldFilter(name, "equals", shown)
                if item.field == "subject":
                    # "Only the Branch ones" after "only the Web ones" replaces the channel.
                    resolved = [earlier for earlier in resolved if earlier.field != name]
                break
        else:
            if item.operator == "equals" and item.field in {"channel", "payment_source", "method_of_payment"}:
                chosen = replace(item, operator="contains")
        resolved.append(chosen)
    return tuple(resolved)


def _narrow(period: Period, intent: QueryIntent) -> None:
    """Keep the invoices the question is about, on both sides."""
    requested = {comparison_text(invoice) for invoice in intent.invoices}
    if not requested and not intent.filters:
        return
    rows: dict[str, list[SourceRecord]] = defaultdict(list)
    for record in [*period.crm, *period.erp]:
        rows[record.invoice_number].append(record)
    wanted = {
        invoice
        for invoice, records in rows.items()
        if (not requested or invoice in requested)
        and (not intent.filters or any(_record_matches(record, intent.filters) for record in records))
    }
    period.crm = [record for record in period.crm if record.invoice_number in wanted]
    period.erp = [record for record in period.erp if record.invoice_number in wanted]
    period.no_invoice = [] if requested else [row for row in period.no_invoice if _record_matches(row, intent.filters)]
    for name in ("excluded", "blank_channel"):
        kept = [
            row
            for row in getattr(period, name)
            if (not requested or row.invoice_number in requested)
            and (not intent.filters or row.invoice_number in wanted or _record_matches(row, intent.filters))
        ]
        setattr(period, name, kept)


# --- Fields and text -------------------------------------------------------------------------------------------------


def _side(record: SourceRecord | None, field_name: str) -> str:
    values = values_for(record.display, field_name) if record else []
    return values[0] if values else ""


def _shown(view: LineView, field_name: str) -> str:
    return _side(view.crm, field_name) or _side(view.erp, field_name)


def _invoice(view: LineView) -> str:
    for record in (view.crm, view.erp):
        if record and record.invoice_display:
            return record.invoice_display
    return view.line.invoice_number


def _name(view: LineView) -> str:
    """The invoice number, or the application when there is no invoice."""
    return _invoice(view) or _shown(view, "application_id") or "-"


def _field_differs(view: LineView, field_name: str, tolerance: Decimal) -> bool:
    label = label_for(field_name)
    if any(item.startswith(f"{label} differs") for item in view.line.differences):
        return True
    if view.crm is None or view.erp is None:
        return False
    pairs = [(crm, erp) for crm in view.crm_rows or [view.crm] for erp in view.erp_rows or [view.erp]]
    return any(_records_differ(crm, erp, field_name, tolerance) for crm, erp in pairs)


def _records_differ(crm: SourceRecord, erp: SourceRecord, field_name: str, tolerance: Decimal) -> bool:
    left = (values_for(crm.normalized, field_name) or [""])[0]
    right = (values_for(erp.normalized, field_name) or [""])[0]
    if field_name not in _OFFICIAL_FIELDS and (left == "" or right == ""):
        return False
    if field_name in MONEY_FIELDS and left != "" and right != "":
        return abs(Decimal(left) - Decimal(right)) > tolerance
    return left != right


def _keep(view: LineView, intent: QueryIntent, tolerance: Decimal) -> bool:
    status = intent.status
    if status == "issues" and view.kind == fig.MATCHED:
        return False
    if status == "missing_any" and view.kind not in {fig.MISSING_ERP, fig.MISSING_CRM}:
        return False
    if status == "duplicate":
        side = intent.extras.get("side")
        wanted = {"erp": {fig.DUPLICATE_ERP}, "crm": {fig.DUPLICATE_CRM}}.get(side, {fig.DUPLICATE_ERP, fig.DUPLICATE_CRM})
        if view.kind not in wanted:
            return False
    elif status and status not in {"issues", "missing_any"} and view.line.status != status:
        return False
    names = set(intent.difference_fields)
    if "amount" in names:
        if view.kind != fig.AMOUNT:
            return False
        names -= {"amount", "total_price"}
    return not names or any(_field_differs(view, name, tolerance) for name in names)


def _scope(intent: QueryIntent, lang: str) -> str:
    parts = []
    for item in intent.filters:
        if item.field in {"subject", "channel", "report_type", "customer"}:
            named = item.value
            if item.field == "customer" and not comparison_text(named).startswith("customer "):
                named = f"{t('group_customer', lang)} {named}"
            parts.append(named)
        else:
            parts.append(t("scope_op", lang, label=label_for(item.field), op=_OP_WORD.get(item.operator, "is"), value=item.value))
    if intent.invoices and len(intent.invoices) <= 3:
        parts.append(t("invoice_prefix", lang, invoices=", ".join(intent.invoices)))
    elif intent.invoices:
        parts.append(t("these_invoices", lang))
    if intent.date_from and intent.date_to:
        parts.append(period_label(intent.date_from, intent.date_to))
    return ", ".join(parts) if parts else t("selected_period", lang)


def _describe(view: LineView) -> str:
    """Customer, report type, and channel."""
    parts = [_shown(view, "customer"), view.line.description, view.line.channel]
    return ", ".join(part for part in parts if part and part != "Unspecified")


def _amounts(view: LineView) -> str:
    line = view.line
    parts = []
    if line.crm_count:
        parts.append(f"CRM {aed(line.crm_amount)}")
    if line.erp_count:
        parts.append(f"ERP {aed(line.erp_amount)}")
    return ", ".join(parts)


def _named(views: list[LineView], ask: _Ask) -> str:
    """Name a few invoices in the answer. Longer lists are in the table."""
    key = "named_applications" if ask.kind == "no_invoice" else "named_items"
    if ask.intent.wants_details:
        names = [_name(view) for view in views[:8]]
        more = t("listed_below", ask.lang) if len(views) > 8 else ""
        return t(key, ask.lang, items=", ".join(names)) + more
    if len(views) > _NAMED_LIMIT:
        return t("listed_below", ask.lang)
    items = "; ".join(f"{_name(view)} ({', '.join(part for part in (_describe(view), _amounts(view)) if part)})" for view in views)
    return t(key, ask.lang, items=items)


def _in_order(items: list, ask: _Ask, size) -> list:
    """Highest or lowest first when the question asked for it. Equal amounts keep their usual order."""
    if not ask.intent.extras.get("top"):
        return items
    return sorted(items, key=size, reverse=not ask.intent.extras.get("ascending"))


def _top_note(ask: _Ask, sizes: list[tuple[str, Decimal]], noun: str, *, difference: bool = False) -> str:
    """Name the first row of a sorted list, or every row that shares its amount."""
    amount = sizes[0][1]
    names = [name for name, value in sizes if value == amount]
    word = t("top_lowest" if ask.intent.extras.get("ascending") else "top_highest", ask.lang)
    what = t("top_difference" if difference else "top_amount", ask.lang)
    if len(names) == 1:
        return t("top_one_difference" if difference else "top_one", ask.lang, word=word, name=names[0], amount=aed(amount))
    listed = f" ({', '.join(names)})" if len(names) <= _NAMED_LIMIT else ""
    return t("top_shared", ask.lang, word=word, what=what, amount=aed(amount), items=counted(len(names), noun, ask.lang) + listed)


def _span_note(ask: _Ask) -> str:
    """An undated search says which dates its rows cover."""
    if ask.intent.date_from or not ask.views:
        return ""
    dates = [view.line.group_date for view in ask.views]
    return t("undated_span", ask.lang, span=period_label(min(dates), max(dates)))


# --- Tables ----------------------------------------------------------------------------------------------------------


def _money_or_dash(amount: Decimal, count: int) -> str:
    return format_money(amount) if count else "-"


def _list_table(views: list[LineView], ask: _Ask, title: str) -> dict:
    intent = ask.intent
    asked = {item.field for item in intent.filters}
    if any(view.kind == fig.NO_INVOICE for view in views):
        asked.add("application_id")
    compared = [name for name in intent.difference_fields if name not in {"amount", "total_price"}]
    optional = [(name, heading) for name, heading in _LIST_OPTIONAL if name in asked and name not in compared]
    columns = ["Invoice", "Date", "Customer", "Report Type", "Channel", *(heading for _name_, heading in optional)]
    for name in compared:
        columns += [f"CRM {label_for(name)}", f"ERP {label_for(name)}"]
    columns += ["CRM Amount", "ERP Amount", "Difference", "Status", "Remark"]
    rows = []
    for view in views:
        line = view.line
        row = [
            _invoice(view) or "-",
            format_business_date(line.crm_date or line.erp_date),
            _shown(view, "customer"),
            line.description,
            line.channel,
            *(_shown(view, name) for name, _heading in optional),
        ]
        for name in compared:
            row += [_side(view.crm, name) or "-", _side(view.erp, name) or "-"]
        row += [
            _money_or_dash(line.crm_amount, line.crm_count),
            _money_or_dash(line.erp_amount, line.erp_count),
            format_money(line.amount_variance),
            _STATUS_LABEL.get(line.status, line.status.replace("_", " ").title()),
            _remark(view, ask.lang),
        ]
        rows.append(row)
    return {"title": title, "columns": columns, "rows": rows}


def _remark(view: LineView, lang: str) -> str:
    if view.kind in {fig.DUPLICATE_ERP, fig.DUPLICATE_CRM}:
        side = "erp" if view.kind == fig.DUPLICATE_ERP else "crm"
        details = fig.posting_details(view)
        return f"{fig.type_label(view.kind, lang)} ({fig.posted_times(view.line, side)})" + (f". {details}" if details else "")
    text = display_remark(view.line.remark)
    status = _STATUS_LABEL.get(view.line.status, "")
    return "" if text.casefold() == status.casefold() else text


def _record_columns(name: str, records: list[SourceRecord]) -> list[str]:
    return [name] if len(records) < 2 else [f"{name} record {number}" for number in range(1, len(records) + 1)]


def _posting_table(view: LineView, tolerance: Decimal) -> dict:
    """Every record of a duplicated invoice in its own column, with the total that is counted."""
    crm_rows, erp_rows = view.crm_rows, view.erp_rows
    rows = []

    def add(label: str, left: list[str], right: list[str], differs: bool) -> None:
        if not any(left) and not any(right):
            return
        result = "Only in CRM" if not any(right) else "Only in ERP" if not any(left) else "Differs" if differs else "Matches"
        rows.append([label, *(value or "-" for value in left or [""]), *(value or "-" for value in right or [""]), result])

    for field_name, label, _kind in QUESTION_COMPARE_FIELDS:
        left, right = [_side(row, field_name) for row in crm_rows], [_side(row, field_name) for row in erp_rows]
        gaps = any(left) and any(right) and not all([*left, *right])
        add(label, left, right, gaps or _field_differs(view, field_name, tolerance))
        if field_name == "customer":
            dates = [[format_business_date(row.business_date) for row in side] for side in (crm_rows, erp_rows)]
            add("Date", *dates, len({value for side in dates for value in side}) > 1)
    # These tell the postings of one side apart. The other side has no such field.
    for label, read in (
        ("Payment Gateway Transactions ID", lambda row: _side(row, "payment_gateway_transactions_id")),
        ("Created", fig.created_at),
    ):
        left, right = [read(row) for row in crm_rows], [read(row) for row in erp_rows]
        values = [value for value in [*left, *right] if value]
        if values:
            result = "Different postings" if len(set(values)) > 1 else "Same value"
            rows.append([label, *(value or "-" for value in left or [""]), *(value or "-" for value in right or [""]), result])
    amounts = [[format_money(amount_excluding_vat(row)) for row in side] for side in (crm_rows, erp_rows)]
    line = view.line
    counted_total = f"CRM {format_money(line.crm_amount)}, ERP {format_money(line.erp_amount)}, difference {format_money(line.amount_variance)}"
    rows.append(["Amount counted (excl. VAT)", *(amounts[0] or ["-"]), *(amounts[1] or ["-"]), counted_total])
    columns = ["Field", *_record_columns("CRM", crm_rows), *_record_columns("ERP", erp_rows), "Result"]
    return {"title": f"Invoice {_invoice(view)}", "columns": columns, "rows": rows}


def _comparison_table(view: LineView, tolerance: Decimal) -> dict:
    if len(view.crm_rows) > 1 or len(view.erp_rows) > 1:
        return _posting_table(view, tolerance)
    rows = []

    def add(label: str, left: str, right: str, differs: bool) -> None:
        if not left and not right:
            return
        result = "Only in CRM" if not right else "Only in ERP" if not left else "Differs" if differs else "Matches"
        rows.append([label, left or "-", right or "-", result])

    for field_name, label, _kind in QUESTION_COMPARE_FIELDS:
        add(label, _side(view.crm, field_name), _side(view.erp, field_name), _field_differs(view, field_name, tolerance))
        if field_name == "customer":
            crm_date, erp_date = format_business_date(view.line.crm_date), format_business_date(view.line.erp_date)
            add("Date", crm_date, erp_date, view.line.day_delta not in (None, 0))
    name = _invoice(view)
    title = f"Invoice {name}" if name else f"Application {_shown(view, 'application_id')}"
    return {"title": title, "columns": ["Field", "CRM", "ERP", "Result"], "rows": rows}


def _totals(views: list[LineView]) -> dict[str, str]:
    total = fig.tally(views)
    return {
        "CRM transactions": format_count(total.crm_count),
        "CRM amount": format_money(total.crm_amount),
        "ERP transactions": format_count(total.erp_count),
        "ERP amount": format_money(total.erp_amount),
        "Count difference": format_count(total.crm_count - total.erp_count),
        "Amount difference": format_money(total.difference),
    }


def _preview(table: dict, ask: _Ask, views: list[LineView], *, facts: list[list[str]] | None = None, show_rows: bool = True) -> dict:
    rows = table["rows"]
    return {
        "title": table["title"],
        "columns": table["columns"],
        "rows": rows[:MAX_SCREEN_ROWS],
        "totals": _totals(views),
        "truncated": len(rows) > MAX_SCREEN_ROWS,
        "focus": ask.intent.category or _KIND_CATEGORY.get(ask.kind),
        "show_details": bool(ask.intent.wants_details),
        "question_kind": ask.kind,
        "fact_columns": fig.fact_columns(ask.lang),
        "facts": facts or [],
        "show_rows": show_rows,
        "language": ask.lang,
    }


def _type_facts(views: list[LineView], lang: str) -> list[list[str]]:
    """Only the difference types that occur, with a total when there are several."""
    types = fig.tally_by_type(views)
    present = [kind for kind in (*fig.MAIN_TYPES, *fig.EXTRA_TYPES) if types[kind].count]
    rows = [fig.type_fact(kind, types[kind], lang) for kind in present]
    if len(present) > 1:
        rows.append(fig.type_fact("total", fig.tally(views), lang))
    return rows


# --- Answers ---------------------------------------------------------------------------------------------------------


def _nothing(ask: _Ask) -> _Result:
    """No row fits. When the records exist and all match, say so with their totals."""
    if not ask.views:
        return _Result(t("no_tx_for", ask.lang, scope=ask.scope))
    text = t(_EMPTY_KEYS.get(ask.kind, "no_tx_for"), ask.lang, scope=ask.scope)
    if ask.kind == "differences" and all(view.kind == fig.MATCHED for view in ask.views):
        total = fig.tally(ask.views)
        text += t(
            "all_match", ask.lang, n=format_count(total.crm_count), crm=aed(total.crm_amount), erp=aed(total.erp_amount)
        )
    claimed = ask.intent.extras.get("claimed")
    return _Result(fig.corrected(text, 0, claimed, ask.lang), brief=text)


def _difference_list(ask: _Ask) -> _Result:
    """Missing invoices, amount differences, duplicates, or every difference."""
    lang, scope, intent = ask.lang, ask.scope, ask.intent
    chosen = [view for view in ask.views if _keep(view, intent, ask.config.tolerance)]
    if not chosen:
        return _nothing(ask)
    order = {kind: index for index, kind in enumerate((*fig.MAIN_TYPES, *fig.EXTRA_TYPES))}
    chosen.sort(key=lambda view: (order.get(view.kind, 99), view.line.group_date, _name(view)))
    # Without any amount difference, such as for channel differences, the transaction amount decides.
    by_difference = any(view.line.amount_variance for view in chosen)

    def size(view: LineView) -> Decimal:
        return abs(view.line.amount_variance) if by_difference else max(view.line.crm_amount, view.line.erp_amount)

    chosen = _in_order(chosen, ask, size)
    total = fig.tally(chosen)
    amounts = {"crm": aed(total.crm_amount), "erp": aed(total.erp_amount), "difference": difference_text(total.difference, lang)}
    keys = {
        "missing_erp": ("answer_missing_erp", "invoice"),
        "missing_crm": ("answer_missing_crm", "erp_entry"),
        "amount_difference": ("answer_amount_difference", "invoice"),
        "duplicate": ("answer_duplicate", "invoice"),
        "no_invoice": ("answer_no_invoice", "crm_record"),
    }
    if ask.kind in keys:
        key, noun = keys[ask.kind]
        form = "one" if len(chosen) == 1 else "many"
        verbs = {verb: t(f"verb_{verb}_{form}", lang) for verb in ("be", "was", "have")}
        lead = t(key, lang, items=counted(len(chosen), noun, lang), scope=scope, **amounts, **verbs)
    elif ask.kind == "field_difference":
        names = ", ".join(label_for(name) for name in intent.difference_fields)
        lead = t(
            "field_difference_answer", lang, scope=scope, n=len(chosen), names=names, crm_amount=amounts["crm"],
            erp_amount=amounts["erp"], amount_variance=aed(total.difference),
        )
    else:
        types = fig.tally_by_type(chosen)
        present = [kind for kind in (*fig.MAIN_TYPES, *fig.EXTRA_TYPES) if types[kind].count]
        lead = t(
            "answer_differences", lang, items=counted(len(chosen), "difference", lang), scope=scope,
            types=fig.type_list(types, present, lang), difference=amounts["difference"],
        )
    if intent.extras.get("top") and len(chosen) > 1:
        one_sided = all(view.kind in {fig.MISSING_ERP, fig.MISSING_CRM, fig.NO_INVOICE} for view in chosen)
        noun = keys.get(ask.kind, ("", "invoice"))[1]
        named = _top_note(ask, [(_name(view), size(view)) for view in chosen], noun, difference=by_difference and not one_sided)
    else:
        named = _named(chosen, ask)
    answer = fig.corrected(lead, len(chosen), intent.extras.get("claimed"), lang) + named + ask.cause
    if ask.kind in {"differences", "no_invoice"}:
        answer += fig.unchecked_note(ask.period, lang)
    table = _list_table(chosen, ask, _CATEGORY_TITLES.get(intent.category or _KIND_CATEGORY.get(ask.kind, ""), "Differences"))
    preview = _preview(table, ask, chosen, facts=_type_facts(chosen, lang))
    sheet = {**table, "sheet": "No invoice number"} if ask.kind == "no_invoice" else None
    return _Result(answer, preview, lead, chosen, table=sheet, with_variance=sheet is None)


def _transactions(ask: _Ask) -> _Result:
    chosen = [view for view in ask.views if _keep(view, ask.intent, ask.config.tolerance)]
    if not chosen:
        return _nothing(ask)
    lang = ask.lang

    def size(view: LineView) -> Decimal:
        return max(view.line.crm_amount, view.line.erp_amount)

    chosen = _in_order(chosen, ask, size)
    top = ask.intent.extras.get("top") and len(chosen) > 1
    total = fig.tally(chosen)
    lead = t(
        "list_totals", lang, scope=ask.scope, crm_enquiries=format_count(total.crm_count), crm_amount=aed(total.crm_amount),
        erp_enquiries=format_count(total.erp_count), erp_amount=aed(total.erp_amount),
    )
    types = fig.tally_by_type(chosen)
    present = [kind for kind in (fig.MATCHED, *fig.MAIN_TYPES, *fig.EXTRA_TYPES) if types[kind].count]
    answer = f"{lead} {fig.type_list(types, present, lang)}." + _span_note(ask)
    if top:
        answer += _top_note(ask, [(_name(view), size(view)) for view in chosen], "transaction")
    table = _list_table(chosen, ask, "Transactions")
    facts = [fig.count_fact(total, lang), fig.amount_fact(total, lang), *(fig.type_fact(kind, types[kind], lang) for kind in present)]
    return _Result(answer, _preview(table, ask, chosen, facts=facts), lead, chosen, table={**table, "sheet": "Transactions"})


def _lookup_text(view: LineView, ask: _Ask) -> str:
    lang, line = ask.lang, view.line
    when = line.crm_date or line.erp_date or line.group_date
    values = {
        "invoice": _name(view),
        "date": long_date(when),
        "crm": aed(line.crm_amount),
        "erp": aed(line.erp_amount),
        "difference": difference_text(line.amount_variance, lang),
    }
    if view.kind == fig.NO_INVOICE:
        application = _shown(view, "application_id") or "-"
        return t("application_no_invoice", lang, application=application, details=_describe(view), **values)
    if view.kind in {fig.DUPLICATE_ERP, fig.DUPLICATE_CRM}:
        values["times"] = str(fig.posted_times(line, "erp" if view.kind == fig.DUPLICATE_ERP else "crm"))
    elif view.kind == fig.CROSS_DATE:
        values["crm_date"] = long_date(line.crm_date or when)
        values["erp_date"] = long_date(line.erp_date or when)
    elif view.kind == fig.FIELD:
        blank = t("blank", lang)
        values["detail"] = "; ".join(
            t("field_side", lang, label=label, left=_side(view.crm, name) or blank, right=_side(view.erp, name) or blank)
            for name, label, _kind in QUESTION_COMPARE_FIELDS
            if _field_differs(view, name, ask.config.tolerance)
        ) or line.remark
    text = t(f"lookup_{view.kind}", lang, **values)
    details = _describe(view)
    return text + (t("lookup_details", lang, details=details) if details else "")


def _excluded_for_lookup(ask: _Ask) -> str:
    if not ask.period.excluded:
        return ""
    items = counted(len(ask.period.excluded), "erp_line", ask.lang)
    return t("lookup_excluded", ask.lang, items=items, reasons=fig.excluded_reasons(ask.period))


def _lookup(ask: _Ask) -> _Result:
    """One invoice or application: its status first, then both sides."""
    lang, intent = ask.lang, ask.intent
    if not ask.views:
        if intent.invoices and not intent.date_from:
            text = t("lookup_unknown", lang, invoice=", ".join(intent.invoices[:3]))
        else:
            text = t("no_tx_for", lang, scope=ask.scope)
        text += _excluded_for_lookup(ask)
        return _Result(text, brief=text)
    if len(ask.views) > 1:
        return _difference_list(ask) if intent.status or intent.difference_fields else _transactions(ask)
    view = ask.views[0]
    text = _lookup_text(view, ask) + _excluded_for_lookup(ask)
    asked = intent.status or intent.difference_fields
    if asked and not _keep(view, intent, ask.config.tolerance):
        kind = {"missing_in_erp": "missing_erp", "missing_in_crm": "missing_crm", "duplicate": "duplicate"}.get(intent.status or "", "differences")
        return _Result(f"{t(_EMPTY_KEYS[kind], lang, scope=ask.scope)} {text}", brief=text)
    table = _comparison_table(view, ask.config.tolerance)
    preview = _preview(table, ask, [view], show_rows=False)
    preview["focus"] = intent.category or "lookup"
    if len(table["columns"]) > 4:
        # The page draws these as one table with a column for each record.
        preview["facts"] = table["rows"]
        preview["fact_columns"] = [t("fact_metric", lang), *table["columns"][1:-1], t("fact_result", lang)]
    return _Result(text + ask.cause, preview, text, [view], table={**table, "sheet": "Comparison"}, with_variance=view.kind != fig.MATCHED)


def _identify(ask: _Ask) -> _Result:
    if len(ask.views) != 1:
        return _lookup(ask)
    view, lang = ask.views[0], ask.lang
    line = view.line
    values = []
    for name in ask.intent.extras.get("identify") or ["customer"]:
        if name == "amount":
            values.append(_amounts(view))
        elif name == "date":
            values.append(long_date(line.crm_date or line.erp_date or line.group_date))
        elif name == "channel":
            values.append(line.channel)
        elif name == "report_type":
            values.append(line.description)
        else:
            values.append(_shown(view, name) or t("blank", lang))
    status = ", ".join(part for part in (line.description, _amounts(view), fig.type_label(view.kind, lang)) if part)
    text = t("identify", lang, values=", ".join(values), invoice=_name(view), status=status)
    found = _lookup(replace(ask, intent=replace(ask.intent, status=None, difference_fields=(), difference_field=None)))
    return replace(found, answer=text, brief=text)


def _excluded(ask: _Ask) -> _Result:
    rows, lang = _in_order(ask.period.excluded, ask, amount_excluding_vat), ask.lang
    if not rows:
        return _Result(t("none_excluded", lang, scope=ask.scope))
    lead = t("answer_excluded", lang, items=counted(len(rows), "erp_line", lang), scope=ask.scope, reasons=fig.excluded_reasons(ask.period))
    table = {
        "title": "ERP lines left out",
        "columns": ["Invoice", "Date", "Customer", "Report Type", "Channel", "ERP Amount", "Status"],
        "rows": [[*_erp_cells(row), erp_status(row)] for row in rows],
    }
    preview = _preview(table, ask, [])
    return _Result(lead + _top_rows(ask, rows), preview, lead, table={**table, "sheet": "Excluded ERP lines"}, with_variance=False)


def _top_rows(ask: _Ask, rows: list[SourceRecord]) -> str:
    if not ask.intent.extras.get("top") or len(rows) < 2:
        return ""
    return _top_note(ask, [(row.invoice_display or row.invoice_number, amount_excluding_vat(row)) for row in rows], "erp_line")


def _erp_cells(row: SourceRecord) -> list[str]:
    return [
        row.invoice_display or row.invoice_number,
        format_business_date(row.business_date),
        _side(row, "customer"),
        _side(row, "report_type"),
        _side(row, "channel") or "-",
        format_money(amount_excluding_vat(row)),
    ]


def _blank_channel(ask: _Ask) -> _Result:
    rows, lang = _in_order(ask.period.blank_channel, ask, amount_excluding_vat), ask.lang
    if not rows:
        return _Result(t("none_blank_channel", lang, scope=ask.scope))
    institutions = {str(value).strip() for row in rows for name, value in row.raw.items() if "institution" in str(name).lower() and str(value or "").strip()}
    named = t("institution", lang, value=", ".join(sorted(institutions))) if 0 < len(institutions) <= 3 else ""
    lead = t("answer_blank_channel", lang, items=counted(len(rows), "erp_line", lang), scope=ask.scope, institution=named)
    used = {row.record_id: _side(row, "channel") for row in ask.period.erp}
    table = {
        "title": "ERP lines without a channel",
        "columns": ["Invoice", "Date", "Customer", "Report Type", "Channel taken from CRM", "ERP Amount"],
        "rows": [[*_erp_cells(row)[:4], used.get(row.record_id) or "-", _erp_cells(row)[5]] for row in rows],
    }
    return _Result(lead + _top_rows(ask, rows), _preview(table, ask, []), lead, table={**table, "sheet": "Blank channel lines"}, with_variance=False)


# --- Groups and rankings ---------------------------------------------------------------------------------------------


def _group_key(view: LineView, group: str) -> str:
    if group == "date":
        return format_business_date(view.line.group_date)
    if group == "report_type":
        return view.line.description or "Unspecified"
    if group == "channel":
        return view.line.channel or "Unspecified"
    return _shown(view, group) or "Unspecified"


def _group_rows(views: list[LineView], group: str) -> dict[str, list[LineView]]:
    buckets: dict[str, list[LineView]] = {}
    names: dict[str, str] = {}
    for view in views:
        name = _group_key(view, group)
        buckets.setdefault(names.setdefault(comparison_text(name), name), []).append(view)
    return buckets


def _grouped(ask: _Ask) -> _Result:
    """A comparison by group, or a ranking of the groups."""
    intent, lang = ask.intent, ask.lang
    group = intent.group_by if intent.group_by in _GROUP_HEADING else "channel"
    metric = intent.metric or "count"
    limited = bool(intent.status or intent.difference_fields)

    def differences(rows: list[LineView]) -> int:
        if limited:
            return sum(1 for view in rows if _keep(view, intent, ask.config.tolerance))
        return fig.difference_count(rows)

    buckets = _group_rows(ask.views, group)
    if not buckets:
        return _nothing(ask)
    facts = {name: (fig.tally(rows), differences(rows)) for name, rows in buckets.items()}

    def measure(name: str) -> Decimal:
        total, number = facts[name]
        if metric == "difference_amount":
            return abs(total.difference)
        if metric == "difference_count":
            return Decimal(number)
        return total.crm_amount if metric == "amount" else Decimal(total.crm_count + total.erp_count)

    first_date = {name: min(view.line.group_date for view in rows) for name, rows in buckets.items()}
    ascending = bool(intent.extras.get("ascending"))
    if ask.kind == "group" and group == "date":
        ordered = sorted(buckets, key=lambda name: first_date[name])
    else:
        ordered = sorted(buckets, key=lambda name: (measure(name) if ascending else -measure(name), first_date[name] if group == "date" else 0, name))

    def spoken(name: str) -> str:
        return long_date(first_date[name]) if group == "date" else name

    def figures_row(name: str, rows: list[LineView]) -> list[str]:
        total = fig.tally(rows)
        return [
            name, format_count(total.crm_count), format_count(total.erp_count), format_money(total.crm_amount),
            format_money(total.erp_amount), format_money(total.difference), format_count(differences(rows)),
        ]

    what = {"missing_in_erp": "missing_erp", "missing_in_crm": "missing_crm", "duplicate": "duplicate"}.get(intent.status or "", "differences")
    last = "Differences" if what == "differences" else fig.type_label("duplicate_erp" if what == "duplicate" else what, "en")
    columns = [_GROUP_HEADING[group], "CRM transactions", "ERP transactions", "CRM amount", "ERP amount", "Amount difference", last]
    title = _RANK_TITLES.get((group, metric)) if ask.kind == "rank" or metric == "amount" else None
    if title is None:
        title = f"{'Differences' if metric.startswith('difference') else 'Summary'} by {_GROUP_HEADING[group].lower()}"
    table = {"title": title, "columns": columns, "rows": [figures_row(name, buckets[name]) for name in ordered]}

    singular = t(f"group_{group}", lang)
    plural = t(f"group_{group}s", lang)
    if ask.kind == "group":
        total = fig.tally(ask.views)
        lead = t(
            "answer_group", lang, n=len(ordered), noun=singular if len(ordered) == 1 else plural, scope=ask.scope,
            crm=aed(total.crm_amount), erp=aed(total.erp_amount), difference=difference_text(total.difference, lang),
        )
        answer = lead
        widest = max(ordered, key=lambda name: abs(facts[name][0].difference))
        if facts[widest][0].difference:
            answer += t("group_gap", lang, top=spoken(widest), difference=difference_text(facts[widest][0].difference, lang))
        answer += fig.unchecked_note(ask.period, lang)
    else:
        lead, answer = _rank_text(ask, ordered, facts, measure, spoken, metric, what, singular)
    preview = _preview(table, ask, ask.views)
    preview["focus"] = "rank"
    children = "report_type" if group != "report_type" else "channel"
    sheet = {
        **table,
        "sheet": "Ranking" if ask.kind == "rank" else f"By {_GROUP_HEADING[group]}",
        "children": [
            [figures_row(f"   {name}", rows) for name, rows in sorted(_group_rows(buckets[parent], children).items())] for parent in ordered
        ],
    }
    if ask.kind == "rank" and metric.startswith("difference") and not any(measure(name) for name in ordered):
        return _Result(answer, brief=lead)
    return _Result(answer, preview, lead, ask.views, table=sheet, with_summary=ask.kind == "rank")


def _rank_text(ask: _Ask, ordered, facts, measure, spoken, metric: str, what: str, singular: str) -> tuple[str, str]:
    lang, scope = ask.lang, ask.scope
    top = ordered[0]
    total, number = facts[top]
    if metric.startswith("difference") and not any(measure(name) for name in ordered):
        text = t("rank_no_differences", lang, scope=scope, noun=singular)
        return text, text
    if metric == "difference_amount":
        lead = t(
            "rank_top_difference", lang, top=spoken(top), scope=scope, crm=aed(total.crm_amount), erp=aed(total.erp_amount),
            difference=difference_text(total.difference, lang),
        )
    elif metric == "difference_count":
        word = t("rank_fewest" if ask.intent.extras.get("ascending") else "rank_most", lang)
        lead = t("rank_top_count", lang, top=spoken(top), word=word, what=t(f"rank_what_{what}", lang), scope=scope, n=format_count(number))
    elif metric == "amount":
        lead = t("rank_amount", lang, top=spoken(top), scope=scope, crm_amount=aed(total.crm_amount), erp_amount=aed(total.erp_amount))
    else:
        lead = t("rank_count", lang, top=spoken(top), scope=scope, crm_count=format_count(total.crm_count), erp_count=format_count(total.erp_count))
    answer = lead
    tied = [name for name in ordered[1:] if measure(name) == measure(top)]
    if tied:
        answer += t("rank_tied", lang, names=", ".join(spoken(name) for name in tied[:5]))
    following = [name for name in ordered[1 + len(tied) :] if measure(name)][:3]
    if following and metric.startswith("difference"):
        shown = [
            f"{spoken(name)} {aed(facts[name][0].difference) if metric == 'difference_amount' else format_count(facts[name][1])}" for name in following
        ]
        answer += t("rank_next", lang, items=", ".join(shown))
    if metric == "difference_amount" and len(ordered) > 1 and not ask.intent.extras.get("ascending"):
        leader = max(ordered, key=lambda name: facts[name][1])
        answer += t("rank_also_count", lang, top=spoken(leader), n=format_count(facts[leader][1]))
    return lead, answer


# --- Period totals and two days --------------------------------------------------------------------------------------


def _totals_answer(ask: _Ask) -> _Result:
    """Counts, amounts, or a summary for part of the data, such as one channel."""
    if not ask.views:
        return _nothing(ask)
    lang, kind = ask.lang, ask.kind
    answer = fig.summary_answer(ask.views, ask.period, ask.scope, kind, lang, ask.intent.extras.get("claimed"), ask.intent.extras.get("quoted"))
    summary = summary_preview(build_summary([view.line for view in ask.views]), [view.line for view in ask.views])
    preview = _preview(summary, ask, ask.views, facts=fig.summary_facts(ask.views, ask.period, kind, lang), show_rows=False)
    preview["totals"] = summary["totals"]
    return _Result(answer + ask.cause, preview, fig.summary_brief(ask.views, ask.scope, lang), ask.views, with_summary=True)


def _signed(text: str, value: int | Decimal) -> str:
    """A change with its direction: +5 is a rise, -5 is a fall."""
    return f"+{text}" if value > 0 else text


def _compare_days(first: _Ask, second: _Ask) -> _Result:
    """`first` is the earlier day. Change is the later day minus the earlier day."""
    lang = first.lang
    days = (first, second)
    empty = [ask for ask in days if not ask.views]
    if empty:
        return _Result(" ".join(t("no_tx_for", lang, scope=ask.scope) for ask in empty))
    totals = [fig.tally(ask.views) for ask in days]
    types = [fig.tally_by_type(ask.views) for ask in days]
    numbers = [fig.difference_count(ask.views) for ask in days]
    labels = [long_date(ask.intent.date_from) for ask in days]
    kinds = [kind for kind in (*fig.MAIN_TYPES, *fig.EXTRA_TYPES) if kind in fig.MAIN_TYPES or any(part[kind].count for part in types)]
    parts = [
        t("versus", lang, label=fig.type_label(kind, lang), first=format_count(types[0][kind].count), second=format_count(types[1][kind].count))
        for kind in kinds
    ]
    answer = t(
        "answer_compare_days", lang, first=labels[0], first_n=counted(numbers[0], "difference", lang), first_amount=aed(totals[0].difference),
        second=labels[1], second_n=counted(numbers[1], "difference", lang), second_amount=aed(totals[1].difference), types="; ".join(parts),
    )

    def count_row(label: str, values: list[int]) -> list[str]:
        change = values[1] - values[0]
        return [label, format_count(values[0]), format_count(values[1]), _signed(format_count(change), change)]

    def money_row(label: str, values: list[Decimal]) -> list[str]:
        change = values[1] - values[0]
        return [label, format_money(values[0]), format_money(values[1]), _signed(format_money(change), change)]

    count_label, amount_label = t("fact_transactions", lang), t("fact_amount", lang)
    rows = [
        count_row(t("fact_differences", lang), numbers),
        money_row(t("fact_difference", lang), [total.difference for total in totals]),
        *(count_row(fig.type_label(kind, lang), [part[kind].count for part in types]) for kind in kinds),
        count_row(fig.type_label(fig.MATCHED, lang), [part[fig.MATCHED].count for part in types]),
        count_row(f"CRM {count_label}", [total.crm_count for total in totals]),
        count_row(f"ERP {count_label}", [total.erp_count for total in totals]),
        money_row(f"CRM {amount_label}", [total.crm_amount for total in totals]),
        money_row(f"ERP {amount_label}", [total.erp_amount for total in totals]),
    ]
    columns = [t("fact_metric", lang), *labels, t("fact_change", lang)]
    table = {"title": f"{labels[0]} / {labels[1]}", "columns": columns, "rows": rows}
    views = [*first.views, *second.views]
    preview = _preview(table, first, views, facts=rows, show_rows=False)
    preview["fact_columns"] = columns
    return _Result(answer, preview, answer.split("\n")[0], views, table={**table, "sheet": "Day comparison"})


# --- Entry point -----------------------------------------------------------------------------------------------------


def _listed(result: _Result) -> list[str]:
    """The invoice, or the application without one, on each row in the order shown."""
    table = (result.preview and result.table) or result.preview or {}
    if not table.get("columns") or table["columns"][0] != "Invoice":
        return []
    names = [str(row[0]) for row in table["rows"]]
    if len(names) == len(result.views):
        names = [f"application:{_name(view)}" if name == "-" else name for name, view in zip(names, result.views)]
    return names


def _infer_kind(intent: QueryIntent) -> str:
    """For a plan stored or built without a kind."""
    if intent.question_kind:
        return intent.question_kind
    if intent.operation == "rank":
        return "rank"
    if intent.invoices:
        return "lookup"
    return "differences" if intent.status or intent.difference_fields else "list"


def _prepare(intent: QueryIntent, period: Period, config, lang: str) -> _Ask:
    intent.filters = _resolve_filters(intent.filters, period)
    _narrow(period, intent)
    dates = [row.business_date for row in [*period.crm, *period.erp, *period.no_invoice] if row.business_date]
    start = intent.date_from or (min(dates) if dates else None)
    end = intent.date_to or (max(dates) if dates else None)
    lines = match_period(period, config, start, end) if start and end else []
    return _Ask(intent, period, config, lang, _scope(intent, lang), fig.build_views(period, lines, config.tolerance))


def _shape(ask: _Ask) -> _Result:
    if ask.kind == "excluded":
        return _excluded(ask)
    if ask.kind == "blank_channel":
        return _blank_channel(ask)
    if ask.kind == "identify":
        return _identify(ask)
    if ask.kind in {"lookup", "application"}:
        return _lookup(ask)
    if ask.kind in {"rank", "group"}:
        return _grouped(ask)
    if ask.kind in SUMMARY_KINDS:
        return _totals_answer(ask)
    if ask.intent.status not in {None, "same_day_match"} or ask.intent.difference_fields:
        return _difference_list(ask)
    return _transactions(ask)


def execute_query(
    reader, store, reports, config, *, intent: QueryIntent, today: date, generated_at: datetime, persist: bool = True
) -> dict:
    """Load, match, and shape a reply for one planned question."""
    lang = normalize_lang(intent.language)
    intent.question_kind = _infer_kind(intent)

    def reply(result: _Result, source: str, report_id: str | None = None) -> dict:
        return {
            "answer": result.answer,
            "brief": result.brief or (result.answer if result.preview else ""),
            "preview": result.preview,
            "source": source,
            "report_id": report_id,
            "listed": _listed(result),
            **fig.turn_amounts(result.views, intent.question_kind),
            "invoice_numbers": list(dict.fromkeys(_invoice(view) for view in result.views if _invoice(view))),
        }

    if intent.compare_from and intent.compare_to:
        asks = []
        for day in sorted((intent.compare_from, intent.compare_to)):
            period = load_period(reader, store, config, day, day, today)
            if not period.has_data:
                return reply(_Result(no_data_text(reader, long_date(day), lang)), period.source)
            asks.append(_prepare(replace(intent, date_from=day, date_to=day), period, config, lang))
        result = _compare_days(*asks)
        ask = asks[0]
        ask.period.crm, ask.period.erp = [[*getattr(asks[0].period, side), *getattr(asks[1].period, side)] for side in ("crm", "erp")]
    else:
        if intent.date_from and intent.date_to:
            period = load_period(reader, store, config, intent.date_from, intent.date_to, today)
            if not period.has_data:
                label = period_label(intent.date_from, intent.date_to)
                return reply(_Result(no_data_text(reader, label, lang)), period.source)
        else:
            period = load_everything(reader, store, config, today)
            if intent.question_kind == "application":
                period.no_invoice = crm_without_invoice(reader, config, None, None) or []
        ask = _prepare(intent, period, config, lang)
        result = _shape(ask)
    if result.preview is None or not persist:
        return reply(result, ask.period.source)
    report_id = _persist(reports, store, config, ask, result, generated_at)
    return reply(result, ask.period.source, report_id)


def _persist(reports, store, config, ask: _Ask, result: _Result, generated_at: datetime) -> str:
    intent, period = ask.intent, ask.period
    lines = [view.line for view in result.views]
    dates = [intent.date_from, intent.date_to] if intent.date_from and intent.date_to else [line.group_date for line in lines]
    covered = (min(dates), max(dates)) if dates else None
    label = date_label(*covered) if covered else "Selected transactions"
    content = build_workbook(
        build_summary(lines),
        lines,
        subtitle=workbook_subtitle(source=period.source, timezone_name=config.business_timezone, generated_at=generated_at, date_label=label),
        run_info=[("Report dates", label)],
        table=result.table,
        include_summary=result.with_summary,
        include_variance=result.with_variance,
        expand=not result.with_summary,
        people=people_by_record([*period.crm, *period.erp, *period.no_invoice]),
        postings=fig.postings_by_record(result.views),
    )
    # Only the plain daily report is stored under its date, so a filtered answer can never replace it.
    stored = reports.save(
        content, report_date=None, generated_at=generated_at, answer=result.answer, source=period.source, preview=result.preview, scheduled=False,
        period=covered,
    )
    try:
        store.write_audit(_audit_rows(lines))
    except Exception:
        logger.exception("Match audit could not be saved")
    return stored.report_id


def _audit_rows(lines: list[Contribution]) -> list[dict]:
    run_id = uuid.uuid4().hex[:12]
    return [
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
        for index, line in enumerate(line for line in lines if line.status != NO_INVOICE)
    ]

"""Question planning. Azure OpenAI extracts meaning; Python applies the business rules."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from services.ai.prompts import INTENT_SYSTEM_PROMPT
from services.ai.scope import greeting_reply, is_prompt_injection, looks_like_finance, looks_like_greeting, out_of_scope_reply
from services.i18n import normalize_lang, t
from services.reconciliation.fields import FIELD_PHRASES
from services.reconciliation.normalizer import comparison_text

logger = logging.getLogger(__name__)

WELCOME_YESTERDAY = t("suggestion_yesterday_query", "en")
WELCOME_DATE = t("suggestion_date_query", "en")
WELCOME_COMPARE = t("suggestion_compare_query", "en")
WELCOME_YESTERDAY_AR = t("suggestion_yesterday_query", "ar")
WELCOME_DATE_AR = t("suggestion_date_query", "ar")
WELCOME_COMPARE_AR = t("suggestion_compare_query", "ar")
_WELCOME_ALL = {
    WELCOME_YESTERDAY,
    WELCOME_DATE,
    WELCOME_COMPARE,
    WELCOME_YESTERDAY_AR,
    WELCOME_DATE_AR,
    WELCOME_COMPARE_AR,
}

_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}
_MONTH_PATTERN = "|".join(sorted(_MONTHS, key=len, reverse=True))
_PHRASES = tuple(sorted(FIELD_PHRASES, key=lambda item: len(item[0]), reverse=True))
_CONTAINS_FIELDS = frozenset({"customer", "report_type", "location", "subject"})
_BAD_VALUES = frozenset(
    {
        "values",
        "value",
        "differences",
        "difference",
        "amounts",
        "amount",
        "transactions",
        "transaction",
        "records",
        "record",
        "details",
        "detail",
        "invoices",
        "invoice",
        "the",
        "this",
        "these",
        "those",
        "all",
        "any",
        "a",
        "an",
        "had",
        "has",
        "have",
        "with",
        "highest",
        "most",
        "please",
        "between",
        "crm",
        "erp",
        "and",
        "for",
        "from",
        "mismatches",
        "mismatch",
        "mismatched",
        "missing",
        "duplicate",
        "duplicates",
        "duplicated",
        "unsuccessful",
        "failed",
        "failure",
        "available",
        "present",
        "report",
        "reports",
        "variance",
        "variances",
        "differs",
        "differ",
        "different",
        "crm-only",
        "erp-only",
        "crm only",
        "erp only",
        "only",
    }
)
_LEAD_WORDS = frozenset(
    {
        "show",
        "find",
        "give",
        "list",
        "get",
        "what",
        "which",
        "compare",
        "display",
        "fetch",
        "provide",
        "tell",
        "see",
        "view",
        "all",
        "me",
    }
)
_CONTEXT = re.compile(
    r"\b(this customer|this invoice|these results|these transactions|those invoices|the invoices|"
    r"which invoices|show only|only mismatched|explain the|for this customer|belonging to this)\b",
    re.IGNORECASE,
)
_INHERIT = re.compile(
    r"\b(these results|these transactions|those invoices|the invoices|only mismatched|only the mismatched)\b",
    re.IGNORECASE,
)
_OP_PATTERN = re.compile(
    r"\s*(?:is\s+|of\s+|equals?\s+|=|:)?\s*"
    r"(greater than or equal to|greater than|more than|above|over|"
    r"less than or equal to|less than|under|below|at least|at most)?\s*",
    re.IGNORECASE,
)
_VALUE_END = re.compile(
    r"\s+\b(and|with|where|who|that|which|between|on|for|from|in|during)\b|[,?!]",
    re.IGNORECASE,
)
_GT = frozenset({"greater than", "more than", "above", "over"})
_GTE = frozenset({"greater than or equal to", "at least"})
_LT = frozenset({"less than", "under", "below"})
_LTE = frozenset({"less than or equal to", "at most"})


@dataclass(frozen=True)
class FieldFilter:
    field: str
    operator: str
    value: str


@dataclass
class QueryIntent:
    intent: str
    operation: str = ""
    date_from: date | None = None
    date_to: date | None = None
    invoices: tuple[str, ...] = ()
    filters: tuple[FieldFilter, ...] = ()
    status: str | None = None
    difference_field: str | None = None
    difference_fields: tuple[str, ...] = ()
    group_by: str | None = None
    metric: str | None = None
    clarification: str | None = None
    pending_slot: str | None = None
    use_cache: bool = False
    use_context: bool = False
    inherit_invoices: bool = False
    single_invoice_context: bool = False
    answer: str | None = None
    language: str = "en"
    extras: dict = field(default_factory=dict)
    wants_details: bool = False
    category: str = ""

    def __post_init__(self) -> None:
        if not self.operation:
            self.operation = {
                "reconciliation_report": "report",
                "field_query": "list",
                "clarification": "clarification",
                "greeting": "greeting",
                "out_of_scope": "out_of_scope",
            }.get(self.intent, self.intent)
        if self.difference_field and not self.difference_fields:
            self.difference_fields = (self.difference_field,)
        elif self.difference_fields and not self.difference_field:
            self.difference_field = self.difference_fields[0]


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _with_year(year: int, month: int, day: int, today: date, year_was_given: bool) -> date | None:
    parsed = _safe_date(year, month, day)
    if parsed and not year_was_given and parsed > today + timedelta(days=1):
        parsed = _safe_date(year - 1, month, day)
    return parsed


def _month_span(year: int, month: int) -> tuple[date, date]:
    start = date(year, month, 1)
    if month == 12:
        return start, date(year, 12, 31)
    return start, date(year, month + 1, 1) - timedelta(days=1)


def _quarter_span(year: int, quarter: int) -> tuple[date, date]:
    start_month = (quarter - 1) * 3 + 1
    start, _end = _month_span(year, start_month)
    _start, end = _month_span(year, start_month + 2)
    return start, end


def _week_span(day: date) -> tuple[date, date]:
    monday = day - timedelta(days=day.weekday())
    return monday, monday + timedelta(days=6)


def _previous_month(today: date) -> tuple[date, date]:
    first_this = today.replace(day=1)
    last_prev = first_this - timedelta(days=1)
    return last_prev.replace(day=1), last_prev


def _shift_quarter(today: date, back: int) -> tuple[date, date]:
    quarter = (today.month - 1) // 3 + 1
    year = today.year
    quarter -= back
    while quarter < 1:
        quarter += 4
        year -= 1
    return _quarter_span(year, quarter)


def extract_dates(text: str, today: date, day_first: bool) -> list[date]:
    found: list[date] = []
    for match in re.finditer(r"\b(\d{4})-(\d{2})-(\d{2})\b", text):
        parsed = _safe_date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        if parsed:
            found.append(parsed)
    for match in re.finditer(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})\b", text):
        first = int(match.group(1))
        second = int(match.group(2))
        year = int(match.group(3))
        if year < 100:
            year += 2000
        day, month = (first, second) if day_first else (second, first)
        parsed = _safe_date(year, month, day) or _safe_date(year, first, second)
        if parsed:
            found.append(parsed)
    day_month = re.compile(
        rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH_PATTERN})\.?\s*(\d{{4}})?\b",
        re.IGNORECASE,
    )
    for match in day_month.finditer(text):
        month = _MONTHS[match.group(2).lower()]
        year_text = match.group(3)
        year = int(year_text) if year_text else today.year
        parsed = _with_year(year, month, int(match.group(1)), today, year_text is not None)
        if parsed:
            found.append(parsed)
    month_day = re.compile(
        rf"\b({_MONTH_PATTERN})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,)?\s*(\d{{4}})?\b",
        re.IGNORECASE,
    )
    for match in month_day.finditer(text):
        month = _MONTHS[match.group(1).lower()]
        year_text = match.group(3)
        year = int(year_text) if year_text else today.year
        parsed = _with_year(year, month, int(match.group(2)), today, year_text is not None)
        if parsed:
            found.append(parsed)
    unique: list[date] = []
    for item in found:
        if item not in unique:
            unique.append(item)
    return unique


def _month_year_range(text: str, today: date) -> tuple[date, date] | None:
    match = re.search(rf"\b({_MONTH_PATTERN})\.?\s+(20\d{{2}})\b", text, re.IGNORECASE)
    if not match:
        return None
    return _month_span(int(match.group(2)), _MONTHS[match.group(1).lower()])


def _lone_month(text: str, today: date) -> tuple[date, date] | None:
    if re.search(r"\d", text):
        return None
    matches = re.findall(rf"\b({_MONTH_PATTERN})\b", text, re.IGNORECASE)
    names = {item.lower() for item in matches}
    if len(names) != 1:
        return None
    month = _MONTHS[names.pop()]
    start, end = _month_span(today.year, month)
    if start > today + timedelta(days=1):
        return _month_span(today.year - 1, month)
    return start, end


def relative_range(text: str, today: date) -> tuple[date, date] | None:
    lowered = text.lower()
    if re.search(r"\bday before yesterday\b", lowered):
        day = today - timedelta(days=2)
        return day, day
    if re.search(r"\byesterdays?\b", lowered):
        yesterday = today - timedelta(days=1)
        return yesterday, yesterday
    if re.search(r"\btoday\b", lowered):
        return today, today
    if re.search(r"\b(last|previous|past|latest)\s+7\b", lowered):
        return today - timedelta(days=6), today
    if re.search(r"\b(last|previous|past)\s+week\b", lowered):
        return _week_span(today - timedelta(days=7))
    if re.search(r"\b(this|current)\s+week\b", lowered):
        return _week_span(today)
    if re.search(r"\b(last|previous)\s+month\b", lowered):
        return _previous_month(today)
    if re.search(r"\b(this|current)\s+month\b", lowered):
        return _month_span(today.year, today.month)
    if re.search(r"\b(last|previous)\s+quarter\b", lowered):
        return _shift_quarter(today, 1)
    if re.search(r"\b(this|current)\s+quarter\b", lowered):
        return _shift_quarter(today, 0)
    return None


def _dates_from_text(text: str, today: date, day_first: bool) -> tuple[date | None, date | None]:
    explicit = extract_dates(text, today, day_first)
    if len(explicit) >= 2:
        start, end = explicit[0], explicit[1]
        return (start, end) if start <= end else (end, start)
    if len(explicit) == 1:
        return explicit[0], explicit[0]
    month = _month_year_range(text, today)
    if month:
        return month
    lone = _lone_month(text, today)
    if lone:
        return lone
    relative = relative_range(text, today)
    if relative:
        return relative
    return None, None


def _apply_relative(name: str, today: date) -> tuple[date, date] | None:
    key = (name or "").strip().lower()
    if key in {"yesterday"}:
        day = today - timedelta(days=1)
        return day, day
    if key == "today":
        return today, today
    if key in {"day_before_yesterday"}:
        day = today - timedelta(days=2)
        return day, day
    if key in {"previous_month", "last_month"}:
        return _previous_month(today)
    if key in {"this_month", "current_month"}:
        return _month_span(today.year, today.month)
    if key in {"last_7_days", "previous_7_days"}:
        return today - timedelta(days=6), today
    if key in {"this_week", "current_week"}:
        return _week_span(today)
    if key in {"last_week", "previous_week"}:
        return _week_span(today - timedelta(days=7))
    if key in {"this_quarter", "current_quarter"}:
        return _shift_quarter(today, 0)
    if key in {"last_quarter", "previous_quarter"}:
        return _shift_quarter(today, 1)
    return None


def extract_invoices(text: str) -> tuple[str, ...]:
    found: list[str] = []
    for match in re.finditer(r"\b(?:CRM-INV|INV)-[A-Za-z0-9-]+\b", text, re.IGNORECASE):
        found.append(match.group(0))
    for match in re.finditer(
        r"\binvoice(?:\s*(?:no\.?|number))?\s*#?\s*([A-Za-z0-9][A-Za-z0-9-]{2,})",
        text,
        re.IGNORECASE,
    ):
        token = match.group(1)
        if re.search(r"\d", token) and token.lower() not in {"number", "details", "no"} and not token.upper().startswith("APP-"):
            found.append(token)
    unique: list[str] = []
    seen: set[str] = set()
    for token in found:
        key = comparison_text(token)
        if key not in seen:
            seen.add(key)
            unique.append(token)
    return tuple(unique)


def _operator_name(word: str) -> str:
    if word in _GT:
        return "gt"
    if word in _GTE:
        return "gte"
    if word in _LT:
        return "lt"
    if word in _LTE:
        return "lte"
    return "equals"


def _default_operator(field_name: str, explicit: str) -> str:
    if explicit != "equals":
        return explicit
    if field_name in _CONTAINS_FIELDS:
        return "contains"
    return "equals"


_DETAIL_SUFFIX = re.compile(
    r"(?:\s+(?:transaction|invoice))?\s+(?:details?|transactions?)$",
    re.IGNORECASE,
)
_PERSON_AFTER_ANALYZE = re.compile(
    r"\b(?:analyze|analyse|analysis)\s+(?:the\s+)?(?:customer\s+)?"
    r"([A-Z][\w'&-]+(?:\s+[A-Z][\w'&.-]+)+)",
)
_PERSON_BEFORE_DETAILS = re.compile(
    r"\b([A-Z][\w'&-]+(?:\s+[A-Z][\w'&.-]+)+)\s+(?:transaction\s+)?details\b",
)


def _trim_customer_value(value: str) -> str:
    cleaned = " ".join(value.strip(" .,'\"").split())
    trimmed = _DETAIL_SUFFIX.sub("", cleaned).strip(" .,'\"")
    return trimmed or cleaned


def _person_name_filter(text: str) -> str:
    if re.search(r"\b(?:CRM-INV|INV)-[A-Za-z0-9-]+\b", text, re.IGNORECASE):
        return ""
    if not re.search(r"\b(analyse|analyze|analysis|details?)\b", text, re.IGNORECASE):
        return ""
    match = _PERSON_AFTER_ANALYZE.search(text) or _PERSON_BEFORE_DETAILS.search(text)
    if not match:
        return ""
    value = _trim_customer_value(match.group(1))
    if not value or value.split()[0].lower().rstrip(".") in _MONTHS:
        return ""
    if "report" in value.lower():
        return ""
    return value


def _acceptable(value: str) -> bool:
    cleaned = " ".join(value.strip(" .,'\"").split())
    if not cleaned:
        return False
    first = cleaned.split()[0].lower().rstrip(".")
    if first in _BAD_VALUES or cleaned.lower() in _BAD_VALUES or first in _MONTHS:
        return False
    if len(cleaned.split()) > 6:
        return False
    if re.search(r"\b(transactions?|highest|yesterday|today)\b", cleaned, re.IGNORECASE):
        return False
    return True


def _read_value(text: str, start: int) -> tuple[str, str, int]:
    rest = text[start:]
    op_match = _OP_PATTERN.match(rest)
    op_word = (op_match.group(1) or "").lower() if op_match else ""
    consumed = op_match.end() if op_match else 0
    value_part = rest[consumed:]
    end_rel = _VALUE_END.search(value_part)
    raw = value_part[: end_rel.start()] if end_rel else value_part
    value = " ".join(raw.strip(" ,'\".").split())
    end = start + consumed + (end_rel.start() if end_rel else len(value_part))
    return _operator_name(op_word), value, end


def _boundary(text: str, start: int, end: int) -> bool:
    before = text[start - 1] if start else " "
    after = text[end] if end < len(text) else " "
    return not before.isalnum() and not after.isalnum()


def _overlaps(spans: list[tuple[int, int]], start: int, end: int) -> bool:
    return any(not (end <= left or start >= right) for left, right in spans)


def _trim_lead(value: str) -> str:
    words = value.split()
    while words and words[0].lower() in _LEAD_WORDS:
        words.pop(0)
    return " ".join(words).strip(" .,'\"")


def _add_filter(filters: list[FieldFilter], field_name: str, operator: str, value: str) -> None:
    if not _acceptable(value):
        return
    filters.append(FieldFilter(field_name, _default_operator(field_name, operator), value.strip()))


def extract_filters(text: str) -> tuple[FieldFilter, ...]:
    filters: list[FieldFilter] = []
    spans: list[tuple[int, int]] = []
    index = 0
    lowered = text.lower()
    while index < len(text):
        matched = False
        for phrase, field_name in _PHRASES:
            end = index + len(phrase)
            if lowered.startswith(phrase, index) and _boundary(text, index, end):
                operator, value, value_end = _read_value(text, end)
                if field_name == "customer":
                    value = _trim_customer_value(value)
                if _acceptable(value):
                    _add_filter(filters, field_name, operator, value)
                    spans.append((index, max(value_end, end)))
                    index = max(value_end, end)
                    matched = True
                    break
        if not matched:
            index += 1

    def consider(start: int, end: int, field_name: str, operator: str, value: str) -> None:
        if _overlaps(spans, start, end):
            return
        _add_filter(filters, field_name, operator, value)
        spans.append((start, end))

    for match in re.finditer(r"\b(APP-[A-Za-z0-9-]+)\b", text, re.IGNORECASE):
        consider(match.start(), match.end(), "application_id", "equals", match.group(1))
    for match in re.finditer(r"\b(PAY-[A-Za-z0-9-]+)\b", text, re.IGNORECASE):
        consider(match.start(), match.end(), "payment_id", "equals", match.group(1))
    for match in re.finditer(r"\b(SAP-[A-Za-z0-9-]+)\b", text, re.IGNORECASE):
        consider(match.start(), match.end(), "superapp_payment_number", "equals", match.group(1))
    for match in re.finditer(
        r"\b([A-Z][\w'&-]*(?:\s+[A-Z][\w'&-]*){0,5})\s+transactions\b",
        text,
    ):
        value = _trim_lead(match.group(1))
        if not value or value.lower().rstrip(".") in _MONTHS:
            continue
        if comparison_text(value) in {"crm only", "erp only", "crm-only", "erp-only"}:
            continue
        field_name = "report_type" if "report" in value.lower() else "subject"
        consider(match.start(), match.end(), field_name, "contains", value)
    for match in re.finditer(
        r"\bfor\s+([A-Z][\w'&-]*(?:\s+[A-Z][\w'&-]*){1,4})\b",
        text,
    ):
        value = _trim_lead(match.group(1))
        if not value or value.split()[0].lower().rstrip(".") in _MONTHS:
            continue
        field_name = "report_type" if "report" in value.lower() else "subject"
        consider(match.start(), match.end(), field_name, "contains", value)
    for match in re.finditer(r"\bfrom\s+([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+){0,2})\b", text):
        value = match.group(1).strip()
        if value.split()[0].lower().rstrip(".") in _MONTHS:
            continue
        consider(match.start(), match.end(), "location", "contains", value)
    for match in re.finditer(
        r"\bpurchased\s+([A-Za-z][\w'&-]*(?:\s+[A-Za-z][\w'&-]*){0,6})",
        text,
        re.IGNORECASE,
    ):
        consider(match.start(), match.end(), "report_type", "contains", match.group(1).strip(" .,"))
    for match in re.finditer(
        r"\bwith\s+((?:[A-Za-z][\w'&-]*)(?:\s+(?!and\b|where\b|on\b|for\b|from\b|who\b|that\b|which\b)[A-Za-z][\w'&-]*){0,3})",
        text,
        re.IGNORECASE,
    ):
        value = match.group(1).strip(" .,")
        if value.lower() in _BAD_VALUES or value.split()[0].lower().rstrip(".") in _MONTHS:
            continue
        consider(match.start(), match.end(), "method_of_payment", "equals", value)
    if not any(item.field in {"customer", "subject"} for item in filters):
        person = _person_name_filter(text)
        if person:
            consider(0, len(text), "customer", "contains", person)

    unique: list[FieldFilter] = []
    seen: set[tuple[str, str, str]] = set()
    for item in filters:
        key = (item.field, item.operator, comparison_text(item.value))
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return tuple(unique)


_DIFF_WORDS = re.compile(
    r"\b(varian(?:ce|ces)|differ(?:s|ence|ences|ent|ing)?|mismatch(?:es|ed)?)\b|"
    r"(فرق|فروقات|اختلاف|تباين)",
    re.IGNORECASE,
)
_DETAIL_WORDS = re.compile(
    r"\b(analyse|analyze|analysis|transaction details|invoice details|show the invoices|"
    r"list the (?:transactions|invoices|records)|give me the (?:records|invoices)|"
    r"give me the .+ transactions|invoice references)\b|"
    r"(حلل|تحليل|تفاصيل المعاملات|اعرض الفواتير)",
    re.IGNORECASE,
)
_CRM_ONLY = re.compile(
    r"\bcrm[\s-]*only\b|\bonly in crm\b|\bpresent only in crm\b|"
    r"\bin crm but not(?: in)? erp\b|\bmissing(?: in| from)? erp\b|\bnot in erp\b|"
    r"(موجود(?:ة)? في crm فقط|مفقود(?:ة)? في erp|crm فقط)",
    re.IGNORECASE,
)
_ERP_ONLY = re.compile(
    r"\berp[\s-]*only\b|\bonly in erp\b|\bpresent only in erp\b|"
    r"\bin erp but not(?: in)? crm\b|\bmissing(?: in| from)? crm\b|\bnot in crm\b|"
    r"(موجود(?:ة)? في erp فقط|مفقود(?:ة)? في crm|erp فقط)",
    re.IGNORECASE,
)
_CATEGORY_FILTER_VALUES = frozenset(
    {
        "crm-only",
        "erp-only",
        "crm only",
        "erp only",
        "only",
        "differs",
        "differ",
        "variance",
        "variances",
        "difference",
        "differences",
        "mismatch",
        "mismatches",
    }
)


def wants_details(text: str) -> bool:
    return bool(_DETAIL_WORDS.search(text or ""))


def _named_difference_fields(lowered: str) -> list[str]:
    fields: list[str] = []
    differ = bool(_DIFF_WORDS.search(lowered))
    if re.search(r"\bvat\b", lowered) and (differ or "compare" in lowered or "values" in lowered):
        fields.append("vat")
    if "unit price" in lowered and differ:
        fields.append("unit_price")
    if re.search(r"\b(total price|total amount)\b", lowered) and differ:
        fields.append("total_price")
    if re.search(r"\b(amounts?|totals)\b", lowered) and differ:
        fields.append("amount")
    if re.search(r"\bcrm\b.+\berp\b.+\bamounts?\b|\bamounts?\b.+\bcrm\b.+\berp\b", lowered) and differ:
        fields.append("amount")
    if re.search(r"\bpayment methods?\b|\bmethods? of payment\b", lowered) and differ:
        fields.append("method_of_payment")
    if "payment reference" in lowered and differ:
        fields.append("superapp_payment_number")
    if re.search(r"\bcustomers?\b", lowered) and differ and "this customer" not in lowered:
        fields.append("customer")
    if re.search(r"\bchannels?\b", lowered) and differ:
        fields.append("channel")
    if re.search(r"\breport types?\b|\breport names?\b", lowered) and differ:
        fields.append("report_type")
    if re.search(r"\bpayment sources?\b|\bpayment channels?\b", lowered) and differ:
        fields.append("payment_source")
    return list(dict.fromkeys(fields))


def category_for(status: str | None, difference_fields: tuple[str, ...], operation: str = "") -> str:
    if status == "missing_in_erp":
        return "crm_only"
    if status == "missing_in_crm":
        return "erp_only"
    if status == "duplicate":
        return "duplicate"
    if "amount" in difference_fields or "total_price" in difference_fields:
        return "amount_variance"
    mapping = {
        "channel": "channel_difference",
        "customer": "customer_difference",
        "method_of_payment": "payment_method_difference",
        "report_type": "report_type_difference",
        "payment_source": "payment_source_difference",
        "unit_price": "amount_variance",
        "vat": "vat_difference",
    }
    for field_name in difference_fields:
        if field_name in mapping:
            return mapping[field_name]
    if status in {"issues", "field_mismatch"}:
        return "issues"
    if operation == "report":
        return "overall"
    return ""


def _status_and_difference(text: str) -> tuple[str | None, tuple[str, ...]]:
    lowered = text.lower()
    status = None
    fields = _named_difference_fields(lowered)
    only_mismatch = bool(re.search(r"\bonly\b", lowered) and re.search(r"\bmismatch", lowered))
    if _CRM_ONLY.search(text) and not _ERP_ONLY.search(text):
        status = "missing_in_erp"
        fields = []
    elif _ERP_ONLY.search(text):
        status = "missing_in_crm"
        fields = []
    elif "duplicate" in lowered or "مكرر" in text:
        status = "duplicate"
    elif "cross-date" in lowered or "cross date" in lowered or re.search(r"\bdelayed\b", lowered):
        status = "cross_date_match"
    elif re.search(r"\b(unsuccessful|not successful|failed|failure)\b", lowered):
        status = "unsuccessful"
    elif only_mismatch:
        status = "field_mismatch"
    elif fields:
        status = None
    elif _DIFF_WORDS.search(lowered):
        status = "issues"
    if "vat" in fields and "compare" in lowered and not _DIFF_WORDS.search(lowered):
        status = None
    return status, tuple(fields)


def strip_category_filters(filters: tuple[FieldFilter, ...]) -> tuple[FieldFilter, ...]:
    kept: list[FieldFilter] = []
    for item in filters:
        value = comparison_text(item.value)
        if value in _CATEGORY_FILTER_VALUES or item.value.strip().lower() in _CATEGORY_FILTER_VALUES:
            continue
        kept.append(item)
    return tuple(kept)


_RANK_WORDS = re.compile(
    r"\b(highest|most|top|ranking|rank|top-performing|top performing)\b|"
    r"generates? the highest|generated the highest",
    re.IGNORECASE,
)
_REVENUE_WORDS = re.compile(r"\b(revenue|revenues|amount|amounts)\b", re.IGNORECASE)
_ALLOWED_GROUPS = {"channel", "date", "customer", "report_type", "payment_source"}


def _rank_group(lowered: str) -> str | None:
    if re.search(r"\breport types?\b|\breport names?\b", lowered):
        return "report_type"
    if re.search(r"\bpayment sources?\b", lowered):
        return "payment_source"
    if re.search(r"\bwhich date\b|\bwhat date\b|\bwhich day\b|\bby date\b", lowered):
        return "date"
    if re.search(r"\bcustomers?\b", lowered) and not re.search(r"\bchannels?\b", lowered):
        return "customer"
    if re.search(r"\bchannels?\b", lowered):
        return "channel"
    if re.search(r"\bcustomers?\b", lowered):
        return "customer"
    return None


def detect_ranking(text: str) -> tuple[str, str] | None:
    lowered = (text or "").lower()
    group = _rank_group(lowered)
    revenue_group = bool(re.search(r"\brevenue\b.+\bby\b|\bby\b.+\brevenue\b|\brevenue by\b", lowered))
    ranking = bool(_RANK_WORDS.search(lowered)) or revenue_group or bool(
        re.search(r"\bcompare\b.+\b(channels?|report types?|payment sources?|customers?)\b", lowered)
    )
    if re.search(r"\b(differ\w*|mismatch\w*)\b", lowered) and not ranking:
        return None
    if not ranking:
        return None
    if group is None:
        group = "channel"
    if re.search(r"\b(differ\w*|mismatch\w*|missing)\b", lowered):
        metric = "difference_count"
    elif _REVENUE_WORDS.search(lowered):
        metric = "amount"
    else:
        metric = "count"
    return group, metric


def apply_question_category(intent: QueryIntent, text: str) -> QueryIntent:
    intent.filters = strip_category_filters(intent.filters)
    intent.wants_details = wants_details(text)
    ranking = detect_ranking(text)
    if ranking:
        intent.operation = "rank"
        intent.intent = "field_query"
        intent.group_by, intent.metric = ranking
        intent.status = None
        intent.difference_fields = ()
        intent.difference_field = None
        intent.category = "rank"
        return intent
    status, differences = _status_and_difference(text)
    if status or differences:
        intent.status = status
        intent.difference_fields = differences
        intent.difference_field = differences[0] if differences else None
        if intent.operation == "report" or (
            intent.operation in {"list", "compare"} and not intent.invoices
        ):
            intent.operation = "explain"
            intent.intent = "field_query"
    intent.category = category_for(intent.status, intent.difference_fields, intent.operation)
    return intent


def _classify(
    text: str,
    filters: tuple[FieldFilter, ...],
    invoices: tuple[str, ...],
    status: str | None,
    differences: tuple[str, ...],
) -> tuple[str, str | None, str | None, bool, bool, bool]:
    lowered = text.lower()
    use_context = bool(_CONTEXT.search(text))
    inherit = bool(_INHERIT.search(text))
    single_invoice = bool(re.search(r"\bthis invoice\b", lowered))
    if single_invoice:
        use_context = True
    if re.search(r"\bexport\b", lowered):
        return "export", None, None, True, True, False
    ranking = detect_ranking(text)
    if ranking:
        group, metric = ranking
        return "rank", group, metric, use_context, inherit, single_invoice
    if re.search(r"\bcompare\b", lowered):
        return "compare", None, None, use_context, inherit, single_invoice
    wants_report = bool(
        re.search(r"\b(reconciliation report|overall report|report for|the report|a report)\b", lowered)
    ) or ("reconcil" in lowered and "report" in lowered)
    if wants_report and not filters and not invoices and not status and not differences:
        return "report", None, None, use_context, inherit, single_invoice
    if status or differences or re.search(r"\b(differ\w*|mismatch\w*|missing|duplicate|unsuccessful|varian(?:ce|ces)|crm[\s-]*only|erp[\s-]*only)\b", lowered):
        return "explain", None, None, use_context, inherit, single_invoice
    other_filters = tuple(item for item in filters if item.field != "invoice_number")
    if invoices and not other_filters and re.search(r"\b(show|detail|details|invoice)\b", lowered):
        return "compare", None, None, use_context, inherit, single_invoice
    if re.search(r"\b(payment details|invoice details|complete invoice)\b", lowered):
        return "compare", None, None, use_context or single_invoice, inherit, single_invoice
    return "list", None, None, use_context, inherit, single_invoice


def _clarification(slot: str, lang: str = "en") -> QueryIntent:
    key = "clarify_date" if slot == "date" else "clarify_filters"
    question = t(key, lang)
    return QueryIntent(
        intent="clarification",
        operation="clarification",
        clarification=question,
        pending_slot=slot,
        answer=question,
        language=normalize_lang(lang),
    )


def _make(
    operation: str,
    *,
    date_from: date | None = None,
    date_to: date | None = None,
    invoices: tuple[str, ...] = (),
    filters: tuple[FieldFilter, ...] = (),
    status: str | None = None,
    difference_fields: tuple[str, ...] = (),
    group_by: str | None = None,
    metric: str | None = None,
    use_cache: bool = False,
    use_context: bool = False,
    inherit_invoices: bool = False,
    single_invoice_context: bool = False,
    answer: str | None = None,
    language: str = "en",
    wants_details: bool = False,
    category: str = "",
) -> QueryIntent:
    intent = "reconciliation_report" if operation == "report" else "field_query"
    return QueryIntent(
        intent=intent,
        operation=operation,
        date_from=date_from,
        date_to=date_to,
        invoices=invoices,
        filters=filters,
        status=status,
        difference_fields=difference_fields,
        group_by=group_by,
        metric=metric,
        use_cache=use_cache,
        use_context=use_context,
        inherit_invoices=inherit_invoices,
        single_invoice_context=single_invoice_context,
        answer=answer,
        language=normalize_lang(language),
        wants_details=wants_details,
        category=category,
    )


def parse_deterministic(
    message: str,
    *,
    today: date,
    day_first: bool,
    pending: str | None,
    language: str = "en",
) -> QueryIntent:
    """Resolve the request without a model. Used for the welcome prompts, tests, and model fallback."""
    lang = normalize_lang(language)
    text = (message or "").strip()
    if not text:
        return _clarification("filters", lang)
    if is_prompt_injection(text):
        return QueryIntent(intent="out_of_scope", operation="out_of_scope", answer=out_of_scope_reply(lang), language=lang)
    if text in {WELCOME_YESTERDAY, WELCOME_YESTERDAY_AR}:
        yesterday = today - timedelta(days=1)
        return _make("report", date_from=yesterday, date_to=yesterday, use_cache=True, language=lang)
    if text in {WELCOME_DATE, WELCOME_DATE_AR}:
        return _clarification("date", lang)
    if text in {WELCOME_COMPARE, WELCOME_COMPARE_AR}:
        return _clarification("filters", lang)
    if looks_like_greeting(text):
        return QueryIntent(intent="greeting", operation="greeting", answer=greeting_reply(lang), language=lang)

    start, end = _dates_from_text(text, today, day_first)
    invoices = extract_invoices(text)
    filters = strip_category_filters(extract_filters(text))
    status, differences = _status_and_difference(text)
    operation, group_by, metric, use_context, inherit, single_invoice = _classify(text, filters, invoices, status, differences)
    lowered = text.lower()
    if operation == "rank" and status == "issues":
        status = None
    if operation == "rank" and "missing" in lowered and "erp" in lowered:
        status = "missing_in_erp"

    if pending == "date" and start and end and not filters and not invoices and not status and not differences:
        return _make("report", date_from=start, date_to=end, language=lang)
    if pending == "filters" and (invoices or filters or status or differences) and start is None and end is None:
        use_context = False

    has_target = bool(
        invoices
        or filters
        or status
        or differences
        or (start and end)
        or operation in {"rank", "compare", "explain", "export", "report"}
    )
    if operation == "export":
        return _make("export", use_context=True, inherit_invoices=True, language=lang)
    if not has_target and not looks_like_finance(text):
        return QueryIntent(intent="out_of_scope", operation="out_of_scope", answer=out_of_scope_reply(lang), language=lang)
    if operation == "report":
        if not (start and end):
            return _clarification("date", lang)
        return apply_question_category(_make("report", date_from=start, date_to=end, language=lang), text)
    if not has_target and looks_like_finance(text):
        return _clarification("filters", lang)
    return apply_question_category(
        _make(
            operation,
            date_from=start,
            date_to=end,
            invoices=invoices,
            filters=filters,
            status=status,
            difference_fields=differences,
            group_by=group_by,
            metric=metric,
            use_context=use_context,
            inherit_invoices=inherit,
            single_invoice_context=single_invoice,
            language=lang,
        ),
        text,
    )


def plan_to_dict(intent: QueryIntent) -> dict:
    return {
        "operation": intent.operation,
        "date_from": intent.date_from.isoformat() if intent.date_from else None,
        "date_to": intent.date_to.isoformat() if intent.date_to else None,
        "filters": [{"field": item.field, "operator": item.operator, "value": item.value} for item in intent.filters],
        "invoices": list(intent.invoices),
        "status": intent.status,
        "difference_fields": list(intent.difference_fields),
        "group_by": intent.group_by,
        "metric": intent.metric,
        "wants_details": intent.wants_details,
        "category": intent.category,
    }


def merge_with_context(intent: QueryIntent, prior: dict | None) -> QueryIntent:
    """Fill a follow-up from the previous question without stacking a new subject onto it."""
    if intent.operation in {"greeting", "out_of_scope", "clarification", "export"}:
        return intent
    if not intent.use_context or not prior:
        return intent
    plan = prior.get("last_plan") or {}
    if not plan:
        return intent
    if intent.date_from is None and plan.get("date_from") and plan.get("date_to"):
        intent.date_from = date.fromisoformat(str(plan["date_from"]))
        intent.date_to = date.fromisoformat(str(plan["date_to"]))
    if not intent.filters and plan.get("filters"):
        intent.filters = tuple(
            FieldFilter(str(item["field"]), str(item.get("operator") or "equals"), str(item["value"]))
            for item in plan["filters"]
            if isinstance(item, dict) and item.get("field") and item.get("value")
        )
    result_ids = [str(item) for item in (prior.get("invoice_numbers") or []) if str(item).strip()]
    named = [str(item) for item in (plan.get("invoices") or []) if str(item).strip()]
    if intent.single_invoice_context and not intent.invoices:
        if named:
            intent.invoices = tuple(named)
        elif len(result_ids) == 1:
            intent.invoices = tuple(result_ids)
    elif intent.inherit_invoices and not intent.invoices:
        intent.invoices = tuple(result_ids)
    return intent


def _iso(value: object) -> date | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _intent_from_payload(payload: dict, today: date, language: str = "en") -> QueryIntent:
    lang = normalize_lang(language)
    operation = str(payload.get("operation") or payload.get("intent") or "clarification")
    legacy = {
        "reconciliation_report": "report",
        "field_query": "list",
    }
    operation = legacy.get(operation, operation)
    if operation not in {"report", "list", "compare", "rank", "explain", "export", "clarification", "greeting", "out_of_scope"}:
        operation = "clarification"
    relative = _apply_relative(str(payload.get("relative") or ""), today)
    start = _iso(payload.get("date_from"))
    end = _iso(payload.get("date_to"))
    if relative and not (start and end):
        start, end = relative
    if start and end and end < start:
        start, end = end, start
    invoices = tuple(str(item) for item in payload.get("invoices") or [] if str(item).strip())
    filters: list[FieldFilter] = []
    for item in payload.get("filters") or []:
        if isinstance(item, dict) and item.get("field") and item.get("value") is not None:
            filters.append(
                FieldFilter(str(item["field"]), str(item.get("operator") or "equals"), str(item["value"]))
            )
    status = payload.get("status") or None
    raw_fields = payload.get("difference_fields") or []
    if not raw_fields and payload.get("difference_field"):
        raw_fields = [payload.get("difference_field")]
    differences = tuple(str(item) for item in raw_fields if str(item).strip())
    question = payload.get("clarification_question") or None
    pending = payload.get("pending_slot") or None
    answer = None
    if operation == "out_of_scope":
        answer = out_of_scope_reply(lang)
    elif operation == "greeting":
        answer = greeting_reply(lang)
    elif operation == "clarification":
        answer = question or _clarification(pending or "filters", lang).answer
    group_by = payload.get("group_by") or None
    if group_by not in _ALLOWED_GROUPS:
        group_by = None
    metric = payload.get("metric") or None
    intent_name = "reconciliation_report" if operation == "report" else operation
    if operation in {"list", "compare", "rank", "explain", "export"}:
        intent_name = "field_query"
    if operation == "clarification":
        intent_name = "clarification"
    return QueryIntent(
        intent=intent_name,
        operation=operation,
        date_from=start,
        date_to=end,
        invoices=invoices,
        filters=tuple(filters),
        status=status if status else None,
        difference_fields=differences,
        group_by=group_by if group_by else None,
        metric=metric if metric else None,
        clarification=question,
        pending_slot=pending if pending in {"date", "filters"} else None,
        use_context=bool(payload.get("use_context")),
        inherit_invoices=bool(payload.get("inherit_invoices")),
        answer=answer,
        language=lang,
    )


class IntentService:
    """Prefer the model when it is configured, and keep the welcome prompts deterministic."""

    def __init__(self, config) -> None:
        self.config = config

    def understand(
        self,
        message: str,
        *,
        today: date,
        pending: str | None,
        context: dict | None = None,
        language: str = "en",
    ) -> QueryIntent:
        lang = normalize_lang(language)
        text = (message or "").strip()
        if is_prompt_injection(text):
            return QueryIntent(intent="out_of_scope", operation="out_of_scope", answer=out_of_scope_reply(lang), language=lang)
        deterministic = parse_deterministic(
            text, today=today, day_first=self.config.date_day_first, pending=pending, language=lang
        )
        if text in _WELCOME_ALL or pending:
            return deterministic
        if self.config.uses_llm:
            parsed = self._from_llm(text, today, context, lang)
            if parsed is not None:
                if parsed.operation == "out_of_scope" and deterministic.operation in {"report", "list", "compare", "rank", "explain", "export"}:
                    return deterministic
                named_customer = any(item.field in {"customer", "subject"} for item in deterministic.filters)
                if (
                    parsed.operation in {"out_of_scope", "clarification"}
                    and named_customer
                    and deterministic.operation in {"list", "compare", "explain"}
                ):
                    return deterministic
                start, end = _dates_from_text(text, today, self.config.date_day_first)
                if start and end:
                    parsed.date_from = start
                    parsed.date_to = end
                if deterministic.use_context:
                    parsed.use_context = True
                    parsed.inherit_invoices = parsed.inherit_invoices or deterministic.inherit_invoices
                    parsed.single_invoice_context = parsed.single_invoice_context or deterministic.single_invoice_context
                if not parsed.filters and deterministic.filters:
                    parsed.filters = deterministic.filters
                if not parsed.invoices and deterministic.invoices:
                    parsed.invoices = deterministic.invoices
                if not parsed.status and deterministic.status:
                    parsed.status = deterministic.status
                if not parsed.difference_fields and deterministic.difference_fields:
                    parsed.difference_fields = deterministic.difference_fields
                    parsed.difference_field = deterministic.difference_field
                parsed.language = lang
                return apply_question_category(parsed, text)
        return deterministic

    def _from_llm(self, message: str, today: date, context: dict | None, language: str = "en") -> QueryIntent | None:
        try:
            from openai import AzureOpenAI

            client = AzureOpenAI(
                azure_endpoint=self.config.azure_openai_endpoint,
                api_key=self.config.azure_openai_api_key or "managed-identity",
                api_version=self.config.azure_openai_api_version,
            )
            payload = {"business_today": today.isoformat(), "message": message, "language": normalize_lang(language)}
            if context and context.get("last_plan"):
                payload["previous_question"] = context["last_plan"]
            completion = client.chat.completions.create(
                model=self.config.azure_openai_chat_deployment,
                temperature=0,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": INTENT_SYSTEM_PROMPT},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                ],
            )
            content = completion.choices[0].message.content or "{}"
            return _intent_from_payload(json.loads(content), today, language)
        except Exception:
            logger.exception("Intent model failed; using the deterministic parser")
            return None

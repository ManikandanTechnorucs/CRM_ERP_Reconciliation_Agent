"""Question planning. Python reads the question; Azure OpenAI helps only with wording it does not know."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

from services.ai.dates import MONTHS as _MONTHS
from services.ai.dates import MONTH_PATTERN as _MONTH_PATTERN
from services.ai.dates import DateReading, ascii_digits, named_range, read_dates
from services.ai.prompts import INTENT_SYSTEM_PROMPT
from services.ai.scope import greeting_reply, is_prompt_injection, looks_like_finance, looks_like_greeting, out_of_scope_reply
from services.i18n import normalize_lang, t
from services.reconciliation.fields import CANONICAL_FIELDS, FIELD_PHRASES, MONEY_FIELDS
from services.reconciliation.normalizer import comparison_text, parse_money
from services.reports.summary import format_report_date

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

# Questions answered with period totals rather than a list of invoices.
SUMMARY_KINDS = frozenset({"count", "amount", "matched", "summary", "by_type", "variance"})
_LIST_KINDS = frozenset(
    {
        "list", "differences", "missing_erp", "missing_crm", "duplicate", "no_invoice", "amount_difference", "field_difference", "matched_list",
        "excluded", "blank_channel",
    }
)
_LOOKUP_KINDS = frozenset({"lookup", "identify", "application"})
_ID_FIELDS = frozenset({"application_id", "payment_id", "superapp_payment_number"})
_STATUSES = frozenset(
    {
        "missing_in_erp", "missing_in_crm", "missing_any", "duplicate", "field_mismatch", "cross_date_match",
        "unsuccessful", "issues", "no_invoice", "blank_channel", "same_day_match",
    }
)
_STATUS_KINDS = {
    "missing_in_erp": "missing_erp",
    "missing_in_crm": "missing_crm",
    "duplicate": "duplicate",
    "no_invoice": "no_invoice",
    "blank_channel": "blank_channel",
    "unsuccessful": "excluded",
    "same_day_match": "matched_list",
}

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
_BAD_VALUES |= {
    "no", "not", "none", "by", "per", "each", "every", "cancelled", "canceled", "total", "matched", "unmatched",
    "matching", "reconciled", "successful", "how", "many", "is", "was", "are", "were", "do", "does", "did", "biggest",
    "largest", "fewest", "lowest", "smallest", "summary", "blank", "empty", "without", "left", "excluded", "posted",
    "it", "its", "this", "that", "they", "ones", "one", "them", "on", "score", "names", "name", "list", "id", "ids", "number", "numbers", "type", "types", "to", "in", "or", "but", "same",
}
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


_PERSON_AFTER_ANALYZE = re.compile(
    r"\b(?:analyze|analyse|analysis)\s+(?:the\s+)?(?:customer\s+)?"
    r"([A-Z][\w'&-]+(?:\s+[A-Z][\w'&.-]+)+)",
)
_PERSON_BEFORE_DETAILS = re.compile(
    r"\b([A-Z][\w'&-]+(?:\s+[A-Z][\w'&.-]+)+)\s+(?:transaction\s+)?details\b",
)


def _person_name_filter(text: str) -> str:
    if re.search(r"\b(?:CRM-INV|INV)-[A-Za-z0-9-]+\b", text, re.IGNORECASE):
        return ""
    if not re.search(r"\b(analyse|analyze|analysis|details?)\b", text, re.IGNORECASE):
        return ""
    match = _PERSON_AFTER_ANALYZE.search(text) or _PERSON_BEFORE_DETAILS.search(text)
    if not match:
        return ""
    value = _clean_value(match.group(1))
    if not value or value.split()[0].lower().rstrip(".") in _MONTHS:
        return ""
    if "report" in value.lower():
        return ""
    return value


_KNOWN_CHANNELS = (
    ("aecb website", "AECB Website"),
    ("aecb mobile app", "AECB Mobile App"),
    ("ansari exchange", "Ansari Exchange"),
    ("dubai now", "Dubai Now"),
    ("walk-in", "Walk-in"),
    ("walk in", "Walk-in"),
    ("superapp", "SuperApp"),
    ("super app", "SuperApp"),
    ("tamm", "TAMM"),
)
# Longest first, so "with Score" is not read as a payment method.
_KNOWN_REPORT_TYPES = (
    "Individual Credit Report with Score",
    "Individual Credit Report",
    "Company Credit Report",
    "Individual Credit Score",
    "Company Credit Score",
)
_PAYMENT_WITH = re.compile(
    r"\bwith\s+(?:an?\s+|the\s+)?((?:credit |debit )?card|apple pay|google pay|samsung pay|wallet|cash|(?:bank )?transfer|cheque)\b",
    re.IGNORECASE,
)
_VALUE_SUFFIX = re.compile(
    r"(?:\s+(?:differences?|variances?|mismatches|invoices?|records?|details?|transactions?|entries|missing|"
    r"duplicates?|duplicated|again|only|please))+$",
    re.IGNORECASE,
)


def _clean_value(value: str) -> str:
    cleaned = " ".join(value.strip(" .,'\"?!;:").split())
    cleaned = re.sub(r"^(?:named|called)\s+", "", cleaned, flags=re.IGNORECASE)
    return _VALUE_SUFFIX.sub("", cleaned).strip(" .,'\"") or cleaned


def _acceptable(value: str) -> bool:
    cleaned = " ".join(value.strip(" .,'\"").split())
    if not cleaned or not re.search(r"\w", cleaned):
        return False
    first = cleaned.split()[0].lower().rstrip(".")
    if first in _BAD_VALUES or cleaned.lower() in _BAD_VALUES or cleaned.lower().rstrip(".") in _MONTHS:
        return False
    if len(cleaned.split()) > 6:
        return False
    if re.search(r"\b(transactions?|highest|yesterday|today)\b", cleaned, re.IGNORECASE):
        return False
    if re.search(rf"\b(\d{{1,2}}[/-]\d{{1,2}}|\d{{4}}-\d{{2}}-\d{{2}}|\d+\s*(?:{_MONTH_PATTERN})|(?:{_MONTH_PATTERN})\s*\d+)\b", cleaned, re.IGNORECASE):
        return False
    return not re.match(r"^(in|on|for|from|of|with|and)\b", cleaned, re.IGNORECASE)


def _read_value(text: str, start: int) -> tuple[str, str, int]:
    rest = text[start:]
    op_match = _OP_PATTERN.match(rest)
    op_word = (op_match.group(1) or "").lower() if op_match else ""
    consumed = op_match.end() if op_match else 0
    value_part = rest[consumed:]
    end_rel = _VALUE_END.search(value_part)
    raw = value_part[: end_rel.start()] if end_rel else value_part
    # Two or more spaces are where a date was removed.
    raw = re.split(r"\s{3,}|\.\s", raw, maxsplit=1)[0]
    return _operator_name(op_word), _clean_value(raw), start + consumed + len(raw)


def _blank(text: str, start: int, end: int) -> str:
    return text[:start] + " " * (end - start) + text[end:]


def _extract(text: str) -> tuple[tuple[FieldFilter, ...], str]:
    """Named field values in the question, and the question without them."""
    filters: list[FieldFilter] = []
    spans: list[tuple[int, int]] = []
    rest = text

    def take(start: int, end: int, field_name: str, operator: str, value: str) -> None:
        nonlocal rest
        if _overlaps(spans, start, end) or not _acceptable(value):
            return
        if field_name in MONEY_FIELDS and not re.search(r"\d", value):
            return
        if field_name == "invoice_number" and (" " in value or not re.search(r"\d", value)):
            return
        filters.append(FieldFilter(field_name, _default_operator(field_name, operator), value))
        spans.append((start, end))
        rest = _blank(rest, start, end)

    for name in _KNOWN_REPORT_TYPES:
        for match in re.finditer(rf"\b{re.escape(name)}s?\b", text, re.IGNORECASE):
            take(match.start(), match.end(), "report_type", "contains", name)
    payment_named = bool(re.search(r"\bpayment\s+(source|channel)\b", text, re.IGNORECASE))
    for phrase, label in _KNOWN_CHANNELS:
        for match in re.finditer(rf"\b{re.escape(phrase)}\b(?!\s+payment)", text, re.IGNORECASE):
            named = re.search(r"\bchannel\b", text, re.IGNORECASE)
            if payment_named or (not named and re.match(r"\s+transactions\b", text[match.end() :], re.IGNORECASE)):
                continue
            take(match.start(), match.end(), "channel", "equals", label)

    index = 0
    lowered = text.lower()
    while index < len(text):
        step = 1
        if not _overlaps(spans, index, index + 1):
            for phrase, field_name in _PHRASES:
                end = index + len(phrase)
                if not (lowered.startswith(phrase, index) and _boundary(text, index, end)):
                    continue
                operator, value, value_end = _read_value(rest, end)
                before = len(filters)
                take(index, max(value_end, end), field_name, operator, value)
                if len(filters) > before:
                    step = max(value_end, end) - index
                    break
        index += step

    for pattern, field_name in (("APP", "application_id"), ("PAY", "payment_id"), ("SAP", "superapp_payment_number")):
        for match in re.finditer(rf"\b({pattern}-[A-Za-z0-9-]+)\b", text, re.IGNORECASE):
            take(match.start(), match.end(), field_name, "equals", match.group(1))
    for match in re.finditer(r"\b([A-Z][\w'&-]*(?:\s[A-Z][\w'&-]*){0,5})\s+transactions\b", rest):
        value = _trim_lead(match.group(1))
        if comparison_text(value) not in {"crm only", "erp only", "crm-only", "erp-only"}:
            field_name = "report_type" if "report" in value.lower() else "subject"
            take(match.start(), match.end(1), field_name, "contains", value)
    for match in re.finditer(r"\bfor\s+([A-Z][\w'&-]*(?:\s[A-Z][\w'&-]*){1,4})\b", rest):
        value = _trim_lead(match.group(1))
        field_name = "report_type" if "report" in value.lower() else "subject"
        take(match.start(), match.end(), field_name, "contains", value)
    for match in re.finditer(r"\bfrom\s+([A-Z][A-Za-z]+(?:\s[A-Z][A-Za-z]+){0,2})\b", rest):
        take(match.start(), match.end(), "location", "contains", match.group(1))
    for match in re.finditer(r"\bpurchased\s+([A-Za-z][\w'&-]*(?:\s[A-Za-z][\w'&-]*){0,6})", rest, re.IGNORECASE):
        take(match.start(), match.end(), "report_type", "contains", match.group(1))
    for match in _PAYMENT_WITH.finditer(rest):
        take(match.start(), match.end(), "method_of_payment", "equals", match.group(1))
    if not any(item.field in {"customer", "subject"} for item in filters):
        person = _person_name_filter(rest)
        if person:
            start = rest.find(person)
            take(max(start, 0), max(start, 0) + len(person), "customer", "contains", person)

    unique: dict[tuple[str, str, str], FieldFilter] = {}
    for item in filters:
        unique.setdefault((item.field, item.operator, comparison_text(item.value)), item)
    return tuple(unique.values()), rest


def extract_filters(text: str) -> tuple[FieldFilter, ...]:
    return _extract(text)[0]


def extract_invoices(text: str) -> tuple[str, ...]:
    found = [match.group(0) for match in re.finditer(r"\b(?:CRM-INV|INV)-[A-Za-z0-9-]*[A-Za-z0-9]", text, re.IGNORECASE)]
    for match in re.finditer(r"\binvoice(?:\s*(?:no\.?|number))?\s*#?\s*([A-Za-z0-9][A-Za-z0-9-]{2,})", text, re.IGNORECASE):
        token = match.group(1)
        if re.search(r"\d", token) and not token.upper().startswith("APP-"):
            found.append(token)
    unique: dict[str, str] = {}
    for token in found:
        unique.setdefault(comparison_text(token), token)
    return tuple(unique.values())


DIFFERENCE_WORDS = re.compile(
    r"\b(varian(?:ce|ces)|differ(?:s|ed|ence|ences|ent|ing)?|mismatch(?:es|ed)?|discrepanc(?:y|ies)|"
    r"unmatched|not match(?:ed|ing)?|(?:didn'?t|don'?t|doesn'?t) match|issues?)\b|"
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
_THE = r"(?:\s+(?:in|from))?(?:\s+the)?\s+"
_NEVER_IN = r"(?:not|never|n't)\s+(?:been\s+)?(?:pushed|posted|sent|synced|loaded|transferred|reach(?:ed)?|made it|found|there|created)(?:\s+(?:in|into|to))?(?:\s+the)?\s+"
_CRM_ONLY = re.compile(
    r"\bcrm[\s-]*only\b|\b(?:present\s+)?only in (?:the )?crm\b|\bin (?:the )?crm but not(?: in)?(?: the)? erp\b|"
    rf"\bmissing{_THE}erp\b|\bmissing erp\b|\bnot in (?:the )?erp\b|{_NEVER_IN}erp\b|"
    r"(موجود(?:ة)? في crm فقط|مفقود(?:ة)? في erp|crm فقط)",
    re.IGNORECASE,
)
_ERP_ONLY = re.compile(
    r"\berp[\s-]*only\b|\b(?:present\s+)?only in (?:the )?erp\b|\bin (?:the )?erp but not(?: in)?(?: the)? crm\b|"
    rf"\bmissing{_THE}crm\b|\bmissing crm\b|\bnot in (?:the )?crm\b|{_NEVER_IN}crm\b|\bno matching crm\b|"
    r"(موجود(?:ة)? في erp فقط|مفقود(?:ة)? في crm|erp فقط)",
    re.IGNORECASE,
)
_EITHER_SIDE = re.compile(
    r"\bmissing (?:in|from) (?:either|(?:crm|erp) (?:or|and) (?:in )?(?:crm|erp)|one (?:side|system))\b", re.IGNORECASE
)
_MISSING_INVOICES = re.compile(r"\bmissing\s+(?:invoices?|transactions?|records?|entries|ones)\b|\b(?:invoices?|records?)\s+(?:are|is|were|was)\s+missing\b", re.IGNORECASE)
_NO_INVOICE = re.compile(
    r"\b(?:no|without(?: an?| any)?|blank|empty) invoice(?: (?:numbers?|nos?|ids?))?\b(?!s)|"
    r"\bmissing (?:an? )?invoice (?:numbers?|nos?)\b(?!\s+(?:in|from)\b)|(بدون رقم فاتورة)",
    re.IGNORECASE,
)
_NO_CHANNEL = re.compile(r"\b(?:no|blank|empty|missing|without(?: an?| any)?) channels?\b(?! differ)", re.IGNORECASE)
_EXCLUDED = re.compile(
    r"\b(?:left out|excluded|unsuccessful|not successful|failed|failure|cancelled|canceled)\b|(مستبعد|غير ناجح)", re.IGNORECASE
)
_DUPLICATE = re.compile(
    r"\bduplicat\w*\b|\b(?:posted|entered|booked|recorded)\s+(?:twice|(?:more than once|two times|multiple times))\b|"
    r"\bmore than once\b|\bdouble[- ]posted\b|(مكرر)",
    re.IGNORECASE,
)
_MATCHED = re.compile(r"\b(?:match(?:ed|es|ing)?|reconciled|match rate)\b|(المطابقة|متطابق)", re.IGNORECASE)
_HOW_MANY = re.compile(r"\b(?:how many|number of|count of|total number|percent(?:age)?|rate|%)\b|(كم|عدد|نسبة)", re.IGNORECASE)
_LIST_VERB = re.compile(r"\b(?:list|show|display|give me|find|get)\b", re.IGNORECASE)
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
    differ = bool(DIFFERENCE_WORDS.search(lowered))
    if re.search(r"\bvat\b", lowered) and (differ or "compare" in lowered or "values" in lowered):
        fields.append("vat")
    if not differ:
        return fields
    for pattern, field_name in (
        (r"\bunit price\b", "unit_price"),
        (r"\btotal price\b", "total_price"),
        (r"\b(?:amounts?|totals|values?|prices?)\b(?<!unit price)(?<!total price)", "amount"),
        (r"\bpayment methods?\b|\bmethods? of payment\b", "method_of_payment"),
        (r"\bpayment reference\b", "superapp_payment_number"),
        (r"(?<!this )\bcustomers?\b", "customer"),
        (r"(?<!payment )\bchannels?\b", "channel"),
        (r"\breport types?\b|\breport names?\b", "report_type"),
        (r"\bpayment sources?\b|\bpayment channels?\b", "payment_source"),
        (r"\blocations?\b", "location"),
    ):
        if re.search(pattern, lowered):
            fields.append(field_name)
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
    if _NO_INVOICE.search(text):
        return "no_invoice", ()
    if _NO_CHANNEL.search(text):
        return "blank_channel", ()
    if _EITHER_SIDE.search(text):
        return "missing_any", ()
    if _ERP_ONLY.search(text):
        return "missing_in_crm", ()
    if _CRM_ONLY.search(text):
        return "missing_in_erp", ()
    if _DUPLICATE.search(text):
        return "duplicate", ()
    if re.search(r"\bcross[- ]date\b|\bdelayed\b|\bdifferent (?:dates?|days?)\b", lowered):
        return "cross_date_match", ()
    if _EXCLUDED.search(text):
        return "unsuccessful", ()
    if re.search(r"\bonly\b", lowered) and re.search(r"\bmismatch", lowered):
        return "field_mismatch", ()
    if re.search(r"\b(?:with|have|has|having) no differences\b|\bwithout (?:any )?differences\b", lowered):
        return "same_day_match", ()
    fields = tuple(_named_difference_fields(lowered))
    if fields:
        return None, fields
    if DIFFERENCE_WORDS.search(lowered):
        return "issues", ()
    if _MISSING_INVOICES.search(text):
        return "missing_in_erp", ()
    if _MATCHED.search(text) and _LIST_VERB.search(text) and not _HOW_MANY.search(text) and re.search(
        r"\bmatched (?:invoices|records|transactions|ones)\b", lowered
    ):
        return "same_day_match", ()
    return None, ()


def strip_category_filters(filters: tuple[FieldFilter, ...]) -> tuple[FieldFilter, ...]:
    return tuple(
        item
        for item in filters
        if comparison_text(item.value) not in _CATEGORY_FILTER_VALUES and item.value.strip().lower() not in _CATEGORY_FILTER_VALUES
    )


_RANK_WORDS = re.compile(
    r"\b(highest|most(?! recent)|top|ranking|rank|ranked|biggest|largest|fewest|lowest|smallest|least|busiest)\b", re.IGNORECASE
)
_ASCENDING = re.compile(r"\b(fewest|lowest|smallest|least)\b", re.IGNORECASE)
# The order of a list, not a ranking of channels or dates.
_HIGH = r"(?:highest|largest|biggest|greatest|high|large|big)"
_LOW = r"(?:lowest|smallest|least|low|small)"
_SORT = re.compile(
    rf"[,;]?\s*\b(?:(?:sort|order|arrange)(?:ed)?\s+(?:(?:them|it|these|those|the list)\s+)?)?(?:by\s+(?:the\s+)?)?(?:from\s+|in\s+)?(?:the\s+)?"
    rf"(?:(?P<down>{_HIGH}(?:\s+(?:amounts?|values?|differences?))?\s+first|{_HIGH}\s+to\s+{_LOW}|descending(?:\s+order)?)|"
    rf"(?P<up>{_LOW}(?:\s+(?:amounts?|values?|differences?))?\s+first|{_LOW}\s+to\s+{_HIGH}|ascending(?:\s+order)?))\b(?:\s+(?:by|of)\s+(?:amount|value))?|"
    r"[,;]?\s*\b(?:sort|order|arrange)(?:ed)?\s+(?:(?:them|it|these|those|the list)\s+)?by\s+(?:the\s+)?(?:amount|value|difference)\b"
    r"(?:\s+(?:descending|(?P<up_after>ascending)))?|"
    r"[،,]?\s*(?:(?:من\s+)?الأعلى\s+(?:أولا|أولاً|إلى\s+الأدنى)|(?P<arabic_up>(?:من\s+)?(?:الأدنى|الأقل)\s+(?:أولا|أولاً|إلى\s+الأعلى)))",
    re.IGNORECASE,
)
_MOST = re.compile(r"\b(most|fewest|least|number of|count of|how many|top)\b", re.IGNORECASE)
_REVENUE_WORDS = re.compile(r"\b(revenue|revenues|amount|amounts|sales|value)\b", re.IGNORECASE)
_ALLOWED_GROUPS = {"channel", "date", "customer", "report_type", "payment_source"}
_GROUPS = (
    (r"report (?:types?|names?)", "report_type"),
    (r"payment sources?", "payment_source"),
    (r"(?:dates?|days?)", "date"),
    (r"customers?", "customer"),
    (r"channels?", "channel"),
)


def _group_after(lowered: str, lead: str) -> str | None:
    for pattern, name in _GROUPS:
        if re.search(rf"\b(?:{lead})\s+(?:the\s+|each\s+)?{pattern}\b", lowered):
            return name
    return None


def _rank_group(lowered: str) -> str | None:
    asked = _group_after(lowered, "which|what|by|per|each|every|top|performing|rank|ranking")
    if asked:
        return asked
    for pattern, name in (*_GROUPS[:2], _GROUPS[4], _GROUPS[3], _GROUPS[2]):
        if re.search(rf"\b{pattern}\b", lowered):
            return name
    return None


def detect_ranking(text: str) -> tuple[str, str] | None:
    """The group and the measure of a ranking question."""
    lowered = (text or "").lower()
    group = _rank_group(lowered)
    differs = bool(DIFFERENCE_WORDS.search(lowered) or re.search(r"\bmissing\b", lowered) or _DUPLICATE.search(lowered))
    which_differs = differs and bool(re.search(r"\bwhich (?:channels?|report types?|customers?|days?|dates?|payment sources?)\b", lowered))
    if not (_RANK_WORDS.search(lowered) or which_differs):
        return None
    if group is None:
        if differs or re.search(r"\binvoices?\b", lowered) or not looks_like_finance(lowered):
            return None
        group = "channel"
    if differs:
        listed = _MOST.search(lowered) or not DIFFERENCE_WORDS.search(lowered) or which_differs and not _RANK_WORDS.search(lowered)
        return group, "difference_count" if listed else "difference_amount"
    return group, "amount" if _REVENUE_WORDS.search(lowered) else "count"


def detect_grouping(text: str) -> tuple[str, str] | None:
    """A summary by channel, report type, day, customer, or payment source."""
    lowered = (text or "").lower()
    group = _group_after(lowered, "by|per|each|every|across|for all|for every")
    if group is None and re.search(r"\b(daily|day by day|day-by-day)\b", lowered) and re.search(r"\b(breakdown|summary|trend|totals)\b|day.by.day", lowered):
        group = "date"
    if group is None and re.search(r"\bcompare\b", lowered) and not DIFFERENCE_WORDS.search(lowered):
        for pattern, name in _GROUPS:
            if name != "date" and re.search(rf"\b(?:the |all )?{pattern}\b", lowered) and not re.search(r"\binvoices?\b", lowered):
                group = name
                break
    if group is None:
        return None
    if DIFFERENCE_WORDS.search(lowered) or re.search(r"\bmissing\b", lowered) or _DUPLICATE.search(lowered):
        return group, "difference_count"
    return group, "amount" if re.search(r"\brevenues?\b", lowered) else "count"


_TOTAL_DIFFERENCE = re.compile(
    r"\b(?:total|net|overall)\b(?! price)[^.?]*\b(?:difference|variance)\b|\bdifference between (?:the )?(?:crm|erp)\b|"
    r"\bhow much\b[^.?]*\b(?:differ\w*|variance|gap|higher|lower)\b",
    re.IGNORECASE,
)
_TOTAL_AMOUNT = re.compile(
    r"\b(?:total|overall) (?:amounts?|values?|revenue|sales)\b|\bhow much\b|\bamounts? (?:in|for|of) (?:crm|erp)\b|"
    r"\b(?:crm|erp) (?:total )?amounts?\b|\b(?:crm|erp) total\b|\brevenue\b|(إجمالي المبلغ|المبلغ الإجمالي)",
    re.IGNORECASE,
)
_COUNTED = re.compile(r"\b(?:transactions?|records?|invoices?|lines?|entries|rows|enquir(?:y|ies)|reports?)\b|(معامل|سجل|فاتورة|فواتير)", re.IGNORECASE)
_SUMMARY_WORDS = re.compile(
    r"\b(?:reconcil\w*|reco|recon|summar\w*|overview|figures|totals|overall|results?|re-?run|refresh|status|happened|numbers)\b|"
    r"(?<!credit )(?<!score )\breports?\b(?! types?| names?)|(ملخص|تقرير|تسوية|مطابقة)",
    re.IGNORECASE,
)
CAUSE_WORDS = re.compile(r"\b(?:why|reasons?|causes?|caused|how come|root cause)\b|(لماذا|سبب)", re.IGNORECASE)
EXPLAIN_WORDS = re.compile(
    r"\b(?:why|explain|reasons?|causes?|caused|made up|makes? up|what makes|consists? of|"
    r"break(?:ing)?(?: [^.?!]{1,60})? down|breakdown (?:of )?(?:the )?(?:[\w.,]+ ){0,3}(?:difference|variance|gap))\b|(لماذا|سبب|اشرح|تفاصيل الفرق|يتكون)",
    re.IGNORECASE,
)
_IDENTIFY = re.compile(
    r"^\W*(?:and\s+)?(?:which|what|who|whose|when)\b[^.?]*\b(?:is|was|are)\s+(?:it|this|that|its|the customer|the channel)\b|"
    r"^\W*(?:and\s+)?(?:which|what|who)\b[^.?]*\bis\s+(?:it|this|that)\s+(?:for|from|in|on)\b",
    re.IGNORECASE,
)
IDENTIFY_FIELDS = (
    (r"customers?|\bwho\b", "customer"),
    (r"report types?|\breports?\b", "report_type"),
    (r"channels?", "channel"),
    (r"applications?", "application_id"),
    (r"locations?", "location"),
    (r"payment (?:source|method)", "payment_source"),
    (r"amounts?|values?", "amount"),
    (r"dates?|days?|\bwhen\b", "date"),
)
_CLAIM = re.compile(
    r"(?<![\d.,])\b(\d{1,3}(?:,\d{3})+|\d{1,7})\s+(?:[a-z]+\s+){0,2}?(?:invoices|records|transactions|differences|duplicates|lines|entries)\b",
    re.IGNORECASE,
)
_CLAIM_LEAD = re.compile(r"\b(?:why|confirm|told|said|is it true|is it correct|isn't it|right\?|correct\?|were there|are there|there (?:are|were))\b", re.IGNORECASE)
_AMOUNT = r"(?P<{0}>\d{{1,3}}(?:,\d{{3}})+(?:\.\d{{1,2}})?|\d+(?:\.\d{{1,2}})?)"
# An amount typed with "AED", with decimals, or directly before "difference".
_QUOTED = re.compile(
    rf"\b(?:aed|dhs?|dirhams?)\s*-?{_AMOUNT.format('lead')}(?![\d.]*\d)|(?<![\w.,/-]){_AMOUNT.format('tail')}\s*(?:aed|dhs?|dirhams?|درهم)\b|"
    r"(?<![\w.,/])(?<!\w-)(?P<decimal>\d{1,3}(?:,\d{3})+\.\d{1,2}|\d+\.\d{1,2})(?![\d%])|"
    r"(?<![\w.,/-])(?P<before>\d{1,3}(?:,\d{3})+|\d{2,})\s+(?:amount |total |net )?(?:difference|variance|gap)\b|"
    r"\b(?:why|explain)\s+(?:is it\s+|the\s+)?(?P<asked>\d{1,3}(?:,\d{3})+|\d{2,})\W*$",
    re.IGNORECASE,
)
# Record words are in scope on their own. The weaker ones need a date or an earlier question.
_RECORD_WORDS = re.compile(r"\b(?:records|differences|unmatched|(?:records?|lines?|entries) matched|matched (?:records?|count))\b", re.IGNORECASE)
_WEAK_RECORD_WORDS = re.compile(r"\b(?:difference|missing|matched|breakdown|excluded|left out|gap|lines|entries)\b", re.IGNORECASE)
_STRONG_CONTEXT = re.compile(r"\b(?:these|those|them|this customer|the ones|ones|the same)\b", re.IGNORECASE)
_WEAK_CONTEXT = re.compile(r"\b(?:the invoices|which invoices|show only|only the|only mismatched|explain the)\b", re.IGNORECASE)
_THIS_INVOICE = re.compile(r"\b(?:this|that|the same) invoice\b", re.IGNORECASE)
_PRONOUN = re.compile(r"\b(?:it|its)\b", re.IGNORECASE)
_CONNECTIVE = re.compile(r"^\W*(?:and|what about|how about|now|then|also|same|ok(?:ay)?)\b|^\W*(?:وماذا عن|ماذا عن|و)", re.IGNORECASE)
_FILLER = frozenset(
    "and for what about how on the of now same ok okay please show me date day then also with is at to in from it a again "
    "instead whole month just only ones one those that i want need do can you get give see well thanks but week year "
    "وماذا عن ماذا ليوم يوم في لـ تاريخ".split()
)

_ONLY_VALUE = re.compile(
    r"^\W*(?:and |now |then |ok |okay |please |show |me |list )*(?:only|just)\s+(?:show\s+)?(?:the\s+|for\s+)*"
    r"(?P<value>[\w&'-]+(?: [\w&'-]+){0,3}?)(?P<tail>\s+(?:ones?|transactions|invoices|records))?\W*$",
    re.IGNORECASE,
)
# Words that may surround the date when the agent has just asked for one.
_DATE_REPLY = _FILLER | frozenset("between particular specific dates range period during through until till days like would use take export excel file".split())
_SAME_DATE = re.compile(
    r"^\W*(?:(?:yes|ok|okay|for|use|on|please)\W+)*(?:the\s+)?(?:same|current|previous|that|this)(?:\s+(?:one|dates?|day|period))?(?:\s+(?:as\s+)?before)?(?:\s+please)?\W*$|"
    r"^\W*(?:نفس\s+(?:التاريخ|الفترة|اليوم))\W*$",
    re.IGNORECASE,
)
_NO_DATE_YET = _DATE_REPLY | frozenset("yes yeah yep sure custom choose pick select another other different".split())
_EXPORT = re.compile(
    r"\b(?:export|download)(?:s|ed|ing)?\b(?:\s+(?:me|only|just))*|\b(?:in|to|as|into)\s+(?:an?\s+|the\s+)?(?:excel|xlsx|spreadsheet)\b(?:\s+(?:file|sheet|format|report))?|"
    r"(?:تصدير|صدّر)",
    re.IGNORECASE,
)
_EVERY_RECORD = re.compile(r"\ball\s+(?:of\s+)?(?:the\s+)?(?:transactions|records|invoices|entries)\b", re.IGNORECASE)
_NAMED_REPORT = re.compile(r"\b(?:summary|reconciliation)\b|(?:ملخص|تسوية)", re.IGNORECASE)
_SHORT_WORDS = _FILLER | frozenset("why reason cause many much total are was were there did happen happened so".split())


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
    question_kind: str = ""
    compare_from: date | None = None
    compare_to: date | None = None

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


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W\d_]+(?:'[a-z]+)?", (text or "").lower())


def _ask(slot: str, lang: str, question: str | None = None, plan: QueryIntent | None = None) -> QueryIntent:
    text = question or t("clarify_date" if slot == "date" else "clarify_filters", lang)
    return QueryIntent(
        intent="clarification",
        clarification=text,
        pending_slot=slot,
        answer=text,
        language=normalize_lang(lang),
        extras={"pending_plan": waiting_plan(plan)} if plan else {},
    )


def _refuse(lang: str) -> QueryIntent:
    return QueryIntent(intent="out_of_scope", answer=out_of_scope_reply(lang), language=lang)


def _report(start: date, end: date, lang: str, **options) -> QueryIntent:
    return QueryIntent(
        intent="reconciliation_report", date_from=start, date_to=end, language=lang, category="overall", question_kind="summary", **options
    )


def _anchor(plan: dict) -> date | None:
    return _iso(plan.get("date_to") or plan.get("date_from"))


def _claimed_count(text: str) -> int | None:
    match = _CLAIM.search(text)
    if not match or not _CLAIM_LEAD.search(text) or re.search(r"\bhow many\b", text, re.IGNORECASE):
        return None
    return int(match.group(1).replace(",", ""))


def quoted_amount(text: str) -> str | None:
    """The amount a person repeats from an answer, such as 253.75 in "why 253.75?"."""
    match = _QUOTED.search(ascii_digits(text or ""))
    return next(value for value in match.groupdict().values() if value).replace(",", "") if match else None


def _kind_for(intent: QueryIntent, text: str) -> str:
    """What the person wants to see. `text` has no dates or field values in it."""
    lowered = text.lower()
    fields = set(intent.difference_fields)
    if intent.compare_from and intent.compare_to:
        return "compare_days"
    if intent.extras.get("identify"):
        return "identify"
    if intent.invoices or intent.single_invoice_context:
        return "lookup"
    if any(item.field in _ID_FIELDS for item in intent.filters):
        return "application"
    if intent.operation == "rank":
        return "rank" if _RANK_WORDS.search(lowered) or intent.metric == "difference_amount" or not detect_grouping(text) else "group"
    if intent.status in {"no_invoice", "blank_channel", "unsuccessful"}:
        return _STATUS_KINDS[intent.status]
    simple = not intent.filters and fields <= {"amount", "total_price"}
    if _TOTAL_DIFFERENCE.search(lowered) and (fields <= {"amount", "total_price"}) and intent.status in {None, "issues"}:
        return "variance" if EXPLAIN_WORDS.search(lowered) else "amount"
    by_type = re.search(r"\bby (?:difference )?type\b|\beach type\b", lowered)
    by_type = by_type or (re.search(r"\bbreakdown\b", lowered) and not EXPLAIN_WORDS.search(lowered))
    if intent.status == "issues" and (_HOW_MANY.search(lowered) or by_type):
        return "by_type"
    if simple and not intent.use_context and (intent.status == "issues" or fields) and EXPLAIN_WORDS.search(lowered):
        return "variance"
    if intent.status in _STATUS_KINDS:
        return _STATUS_KINDS[intent.status]
    if fields and fields <= {"amount", "total_price"}:
        return "amount_difference"
    if fields:
        return "field_difference"
    if intent.status:
        return "differences"
    if _MATCHED.search(lowered) and not re.search(r"المطابقة", lowered) and (_HOW_MANY.search(lowered) or intent.extras.get("claimed") or not _LIST_VERB.search(lowered)):
        return "matched"
    if _HOW_MANY.search(lowered) and _COUNTED.search(lowered):
        return "count"
    if _TOTAL_AMOUNT.search(lowered):
        return "amount"
    named = any(item.field in {"customer", "subject", "location", "method_of_payment", "payment_source"} for item in intent.filters)
    if not named and (_SUMMARY_WORDS.search(lowered) or (intent.operation == "compare" and not intent.use_context)):
        return "summary"
    return "list"


def _finish(intent: QueryIntent, text: str) -> QueryIntent:
    """Set the kind and the fields that follow from it."""
    intent.filters = strip_category_filters(intent.filters)
    kind = intent.question_kind = _kind_for(intent, text)
    intent.wants_details = wants_details(text)
    if kind in SUMMARY_KINDS:
        intent.operation = "report"
        intent.status, intent.difference_fields, intent.difference_field = None, (), None
    elif kind in {"rank", "group"}:
        intent.operation = "rank"
    elif kind in _LOOKUP_KINDS and not intent.status and not intent.difference_fields:
        intent.operation = "compare"
    elif intent.status or intent.difference_fields:
        intent.operation = "explain"
    elif intent.operation not in {"compare", "list"}:
        intent.operation = "list"
    intent.intent = "reconciliation_report" if intent.operation == "report" else "field_query"
    intent.category = "rank" if intent.operation == "rank" else category_for(intent.status, intent.difference_fields, intent.operation)
    return intent


def _plan(text: str, reading: DateReading, plan: dict, lang: str) -> tuple[QueryIntent, str]:
    """Read everything except the dates."""
    masked = reading.masked
    invoices = extract_invoices(masked)
    filters, rest = _extract(masked)
    order = _SORT.search(masked)
    if order:
        unsorted = _SORT.sub(" ", masked)
        listed_filters, listed_rest = _extract(unsorted)
        # "Channels by revenue, highest first" is still a ranking.
        if _rank_group(listed_rest.lower()) is None:
            masked, filters, rest = unsorted, listed_filters, listed_rest
        else:
            order = None
    if invoices:
        filters = tuple(item for item in filters if item.field != "invoice_number")
    filters = strip_category_filters(filters)
    status, fields = _status_and_difference(rest)
    intent = QueryIntent(
        intent="field_query",
        date_from=reading.start,
        date_to=reading.end,
        invoices=invoices,
        filters=filters,
        status=status,
        difference_fields=fields,
        language=lang,
    )
    if reading.compare:
        intent.compare_from, intent.compare_to = reading.compare
    if re.search(r"\bcompare\b", rest, re.IGNORECASE):
        intent.operation = "compare"
    named_invoices = [str(item) for item in plan.get("invoices") or []]
    if not invoices:
        if _IDENTIFY.search(masked) and not reading.found and not filters:
            wanted = [name for pattern, name in IDENTIFY_FIELDS if re.search(pattern, rest, re.IGNORECASE)]
            if wanted:
                intent.extras["identify"] = wanted
                intent.single_invoice_context = True
        elif _THIS_INVOICE.search(rest) or (
            len(named_invoices) == 1 and not filters and not reading.found and _PRONOUN.search(rest) and plan.get("question_kind") in _LOOKUP_KINDS
        ):
            intent.single_invoice_context = True
    ranking = None if invoices or intent.single_invoice_context or reading.compare else detect_ranking(rest) or detect_grouping(rest)
    channels = [item for item in filters if item.field == "channel"]
    if ranking is None and len(channels) > 1 and intent.operation == "compare":
        ranking = ("channel", "count")
    if ranking and status not in {"no_invoice", "blank_channel", "unsuccessful"}:
        intent.operation = "rank"
        intent.group_by, intent.metric = ranking
        if _ASCENDING.search(rest):
            intent.extras["ascending"] = True
        if status not in {"missing_in_erp", "missing_in_crm", "duplicate"}:
            intent.status = None
            keep_amount = intent.metric == "difference_count" and re.search(r"\bamount (?:differ|varian|mismatch)", rest, re.IGNORECASE)
            intent.difference_fields = ("amount",) if keep_amount else ()
            intent.difference_field = "amount" if keep_amount else None
    elif order or (_RANK_WORDS.search(rest) and (status or fields)):
        intent.extras["top"] = True
        if (order and (order["up"] or order["up_after"] or order["arabic_up"])) or _ASCENDING.search(rest):
            intent.extras["ascending"] = True
    if status == "duplicate":
        sides = {side for side in ("crm", "erp") if re.search(rf"\b{side}\b", rest, re.IGNORECASE)}
        if len(sides) == 1:
            intent.extras["side"] = sides.pop()
    claimed = _claimed_count(masked)
    if claimed is not None:
        intent.extras["claimed"] = claimed
    quoted = quoted_amount(rest)
    if quoted is not None:
        intent.extras["quoted"] = quoted
    if CAUSE_WORDS.search(rest):
        intent.extras["cause"] = True

    if not invoices and not intent.single_invoice_context:
        strong = bool(_STRONG_CONTEXT.search(rest))
        weak = bool(_WEAK_CONTEXT.search(rest)) and not reading.found and not filters and intent.operation != "rank"
        intent.use_context = strong or weak
        refers = re.search(r"\b(?:these|those|them)\b", rest, re.IGNORECASE) or re.search(r"\bonly (?:the )?mismatched\b", rest, re.IGNORECASE)
        intent.inherit_invoices = bool(refers or (weak and not status and not fields and re.search(r"\bthe invoices\b", rest, re.IGNORECASE)))
        if (
            filters
            and not reading.found
            and not status
            and not fields
            and intent.operation != "rank"
            and (re.search(r"\b(?:only|just|ones?)\b", rest, re.IGNORECASE) or _CONNECTIVE.search(masked) or set(_words(rest)) <= _FILLER)
        ):
            intent.extras["follow"] = "filter"
            intent.use_context, intent.inherit_invoices = True, False
    elif intent.single_invoice_context:
        intent.use_context = True
    return _finish(intent, rest), rest


def read_question(text: str, *, today: date, day_first: bool, lang: str, context: dict | None = None) -> tuple[DateReading, QueryIntent, str]:
    """The dates and details in a message on their own, before any earlier question is applied."""
    reading = read_dates(text, today, day_first, _anchor((context or {}).get("last_plan") or {}))
    return reading, *_plan(text, reading, {}, lang)


def _short_follow_up(text: str, rest: str, plan: dict, lang: str) -> QueryIntent | None:
    """A few words that only make sense after the last answer: "why?", "how many is that?", "only the Web ones"."""
    if not plan:
        return None
    if set(_words(rest)) <= _SHORT_WORDS and (CAUSE_WORDS.search(rest) or re.search(r"\bhow (?:many|much)\b", rest, re.IGNORECASE)):
        again = plan_from_dict(plan, lang)
        if CAUSE_WORDS.search(rest):
            again.extras["cause"] = True
        return again
    only = _ONLY_VALUE.match(text)
    if only and (only["tail"] or only["value"][:1].isupper()) and _acceptable(only["value"]):
        intent = QueryIntent(intent="field_query", language=lang, question_kind="list", use_context=True)
        intent.filters = (FieldFilter("subject", "contains", only["value"]),)
        intent.extras["follow"] = "filter"
        return intent
    return None


def _date_reply(text: str, reading: DateReading, waiting: dict, plan: dict, lang: str) -> QueryIntent | None:
    """The answer to "which dates?". The request that is waiting is kept until a usable date is given."""
    if reading.compare:
        return None
    asked = plan_from_dict(waiting, lang)
    if set(_words(reading.masked)) <= _DATE_REPLY:
        if reading.found:
            asked.date_from, asked.date_to = reading.start, reading.end
            return asked
        if reading.invalid:
            return _ask("date", lang, t("invalid_date", lang, value=reading.invalid), asked)
        if reading.choices:
            dates = t("or_word", lang).join(format_report_date(item).replace("/", " ") for item in reading.choices[:3])
            return _ask("date", lang, t("which_date", lang, dates=dates), asked)
    if reading.found:
        return None
    if _SAME_DATE.search(text) and plan.get("date_from") and plan.get("date_to"):
        asked.date_from, asked.date_to = _iso(plan["date_from"]), _iso(plan["date_to"])
        return asked
    words = set(_words(text))
    return _ask("date", lang, t("clarify_exact_date", lang), asked) if words and words <= _NO_DATE_YET else None


def _export_request(text: str, reading: DateReading, plan: dict, lang: str) -> tuple[QueryIntent, str]:
    """ "Export these" is the last file. "Export the missing invoices" is a new request, and it needs its own dates."""
    wanted = _EXPORT.sub(lambda match: " " * len(match.group(0)), text)
    asked, rest = _plan(wanted, replace(reading, masked=wanted), {}, lang)
    if asked.question_kind in {"list", "summary"} and re.search(r"\bmissing\b", rest, re.IGNORECASE):
        asked.status = "missing_in_erp"
        asked = _finish(asked, rest)
    kind, last_kind = asked.question_kind, plan.get("question_kind")
    named = bool(asked.filters or asked.invoices) or kind not in {"list", "summary"} or bool(_EVERY_RECORD.search(wanted))
    named = named or bool(_NAMED_REPORT.search(wanted) and last_kind not in SUMMARY_KINDS)
    points_back = asked.use_context and bool(plan)
    if not named or asked.single_invoice_context or (points_back and kind == last_kind and not asked.filters):
        return QueryIntent(intent="field_query", operation="export", use_context=True, inherit_invoices=True, language=lang), ""
    asked.extras["export"] = True
    undated = kind in _LOOKUP_KINDS or (kind == "list" and any(item.field in {"customer", "subject"} for item in asked.filters))
    asked.extras["ask_date"] = not (points_back or undated)
    return asked, rest


def parse_deterministic(
    message: str,
    *,
    today: date,
    day_first: bool,
    pending: str | None,
    language: str = "en",
    context: dict | None = None,
) -> QueryIntent:
    """Resolve the request without a model."""
    return _parse(message, today=today, day_first=day_first, pending=pending, language=language, context=context)[0]


def _parse(message, *, today, day_first, pending, language, context) -> tuple[QueryIntent, str]:
    lang = normalize_lang(language)
    text = ascii_digits(message or "").replace("\u2019", "'").strip()
    context = context or {}
    plan = context.get("last_plan") or {}
    if not text:
        return _ask("filters", lang), ""
    if is_prompt_injection(text):
        return _refuse(lang), ""
    if text in {WELCOME_YESTERDAY, WELCOME_YESTERDAY_AR}:
        yesterday = today - timedelta(days=1)
        return _report(yesterday, yesterday, lang, use_cache=True), ""
    if text in {WELCOME_DATE, WELCOME_DATE_AR}:
        return _ask("date", lang), ""
    if text in {WELCOME_COMPARE, WELCOME_COMPARE_AR}:
        return _ask("filters", lang), ""
    if looks_like_greeting(text):
        return QueryIntent(intent="greeting", answer=greeting_reply(lang), language=lang), ""

    reading = read_dates(text, today, day_first, _anchor(plan))
    waiting = context.get("pending_plan") if pending == "date" else None
    replied = _date_reply(text, reading, waiting, plan, lang) if waiting else None
    if replied is not None:
        return replied, ""
    if reading.found and not reading.compare and set(_words(reading.masked)) <= _FILLER:
        report = _report(reading.start, reading.end, lang)
        if plan and pending != "date" and _CONNECTIVE.search(reading.masked):
            report.use_context = True
            report.extras["follow"] = "date"
        return report, ""

    order = _SORT.search(text)
    if order and plan.get("question_kind") in _LIST_KINDS and not reading.found and set(_words(_SORT.sub(" ", text))) <= _FILLER | {"list", "them", "sort", "order"}:
        again = plan_from_dict(plan, lang)
        again.extras.pop("ascending", None)
        again.extras["top"] = True
        if order["up"] or order["up_after"] or order["arabic_up"]:
            again.extras["ascending"] = True
        return again, ""

    if _EXPORT.search(text) and not (reading.found or reading.invalid or reading.choices or reading.compare):
        return _export_request(text, reading, plan, lang)

    intent, rest = _plan(text, reading, plan, lang)
    named = intent.invoices or any(item.field != "subject" for item in intent.filters) or intent.single_invoice_context
    in_scope = looks_like_finance(text) or _SUMMARY_WORDS.search(rest) or _RECORD_WORDS.search(rest)
    in_scope = in_scope or ((reading.explicit or plan) and _WEAK_RECORD_WORDS.search(rest))
    if not (named or in_scope or reading.compare or intent.extras.get("follow")):
        # An empty second value means the model is not needed.
        follow_up = _short_follow_up(text, rest, plan, lang)
        return (follow_up, "") if follow_up else (_refuse(lang), rest)
    if reading.invalid:
        return _ask("date", lang, t("invalid_date", lang, value=reading.invalid), intent), ""
    if reading.choices:
        dates = t("or_word", lang).join(format_report_date(item).replace("/", " ") for item in reading.choices[:3])
        return _ask("date", lang, t("which_date", lang, dates=dates), intent), ""
    if intent.question_kind == "list" and not (intent.invoices or intent.filters or intent.use_context or reading.found):
        return _ask("filters", lang), rest
    return intent, rest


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
        "question_kind": intent.question_kind,
        "compare_from": intent.compare_from.isoformat() if intent.compare_from else None,
        "compare_to": intent.compare_to.isoformat() if intent.compare_to else None,
        "options": {name: intent.extras[name] for name in ("side", "ascending", "top", "identify") if name in intent.extras},
    }


def waiting_plan(intent: QueryIntent) -> dict:
    """A plan that still needs its date. A quoted amount and a requested export are kept until the date is known."""
    plan = plan_to_dict(intent)
    for name in ("quoted", "export"):
        if intent.extras.get(name):
            plan["options"][name] = intent.extras[name]
    return plan


def _filters_from(items: object) -> tuple[FieldFilter, ...]:
    return tuple(
        FieldFilter(str(item["field"]), str(item.get("operator") or "equals"), str(item["value"]))
        for item in (items if isinstance(items, list) else [])
        if isinstance(item, dict) and item.get("field") and item.get("value") not in (None, "")
    )


def plan_from_dict(plan: dict, language: str = "en") -> QueryIntent:
    operation = str(plan.get("operation") or "report")
    return QueryIntent(
        intent="reconciliation_report" if operation == "report" else "field_query",
        operation=operation,
        date_from=_iso(plan.get("date_from")),
        date_to=_iso(plan.get("date_to")),
        invoices=tuple(str(item) for item in plan.get("invoices") or []),
        filters=_filters_from(plan.get("filters")),
        status=plan.get("status") or None,
        difference_fields=tuple(plan.get("difference_fields") or ()),
        group_by=plan.get("group_by") or None,
        metric=plan.get("metric") or None,
        wants_details=bool(plan.get("wants_details")),
        category=str(plan.get("category") or ""),
        question_kind=str(plan.get("question_kind") or ("summary" if operation == "report" else "list")),
        compare_from=_iso(plan.get("compare_from")),
        compare_to=_iso(plan.get("compare_to")),
        language=normalize_lang(language),
        extras=dict(plan.get("options") or {}),
    )


def needs_date(intent: QueryIntent) -> bool:
    """Days are never mixed silently: only lookups and named field searches may be undated."""
    if intent.date_from is not None and intent.date_to is not None:
        return False
    if intent.invoices or intent.question_kind in _LOOKUP_KINDS:
        return False
    if intent.question_kind in SUMMARY_KINDS or intent.operation == "rank" or not intent.filters:
        return True
    if intent.question_kind in {"list", "compare"} or intent.use_context:
        return False
    return not any(item.field in {"customer", "subject"} for item in intent.filters)


def merge_with_context(intent: QueryIntent, prior: dict | None) -> QueryIntent:
    """Fill a follow-up from the previous question without stacking a new subject onto it."""
    if intent.operation in {"greeting", "out_of_scope", "clarification", "export"}:
        return intent
    plan = (prior or {}).get("last_plan") or {}
    follow = intent.extras.pop("follow", "")
    if not plan:
        return intent
    previous_kind = plan.get("question_kind") or ""
    if follow == "date":
        if previous_kind in _LOOKUP_KINDS or previous_kind == "compare_days" or plan.get("invoices"):
            return intent
        restored = plan_from_dict(plan, intent.language)
        restored.date_from, restored.date_to = intent.date_from, intent.date_to
        return restored
    if follow == "filter" and previous_kind not in _LOOKUP_KINDS:
        restored = plan_from_dict(plan, intent.language)
        replaced = {item.field for item in intent.filters}
        restored.filters = (*(item for item in restored.filters if item.field not in replaced), *intent.filters)
        restored.invoices = ()
        restored.use_context = True
        return restored

    dated = bool(plan.get("date_from") and plan.get("date_to")) and previous_kind != "compare_days"
    lookup = bool(intent.invoices) or intent.question_kind in _LOOKUP_KINDS
    about_customer = any(item.field == "customer" for item in intent.filters) and intent.question_kind == "list"
    if intent.date_from is None and dated and not lookup and not about_customer:
        intent.date_from, intent.date_to = _iso(plan["date_from"]), _iso(plan["date_to"])
    if not intent.use_context:
        return intent
    if not intent.filters and not intent.single_invoice_context:
        intent.filters = _filters_from(plan.get("filters"))
    result_ids = [str(item) for item in ((prior or {}).get("invoice_numbers") or []) if str(item).strip()]
    named = [str(item) for item in (plan.get("invoices") or []) if str(item).strip()]
    if intent.single_invoice_context and not intent.invoices:
        if len(named) == 1:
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


# Every word the rules above understand. Other words are sent to the model to interpret.
_VOCABULARY = _FILLER | _BAD_VALUES | _LEAD_WORDS | frozenset(
    """crm erp reconciliation reconcile reconciled summary report reports invoice invoices transaction transactions record
    records line lines entry entries amount amounts total totals difference differences variance variances mismatch missing
    duplicate duplicates duplicated posted once twice than more matched match matching percentage percent status state
    channel channels customer customers type types day days date dates week month quarter year which who why when where
    there were was are is be been did does do had has have not no number numbers many much count left out excluded because
    failed cancelled successful unsuccessful compare comparison between versus vs against and or by per each every all any
    find application pushed push synced loaded value values biggest largest highest lowest fewest smallest least most top
    ranking rank performing revenue generates generated generate handled blank empty without explain reason cause caused
    analyse analyze analysis details detail identify export excel results result figures overview yes these those them
    their its it our we us my i me you your told said confirm correct true vat unit price payment source method location
    break down dubai excluding daily breakdown trend overall net gap higher lower than rate time times available currently reconciling
    aed run rerun refresh again whole full complete how come during until since after before onwards rows enquiry enquiries
    reco recon issue issues happened yesterday today last previous past latest current next first second they post into inv app
    ما هو هي ملخص التسوية تسوية المطابقة مطابقة تقرير""".split()
)
_TIME_WORDS = re.compile(r"\d|\b(day|week|month|quarter|year|today|since|until|recent|latest|last|past)\w*\b|(يوم|أسبوع|شهر|سنة)", re.IGNORECASE)


def _unknown_words(rest: str) -> list[str]:
    return [word for word in _words(rest) if word not in _VOCABULARY and len(word) > 1]


def _model_filters(items: object, text: str) -> tuple[FieldFilter, ...]:
    """Keep only model filters whose field exists and whose value the person actually typed."""
    spoken = comparison_text(text)
    allowed = {*CANONICAL_FIELDS, "subject"} - {"business_date", "invoice_number"}
    return tuple(
        item
        for item in _filters_from(items)
        if item.field in allowed
        and item.operator in {"equals", "contains", "gt", "gte", "lt", "lte"}
        and comparison_text(item.value)
        and comparison_text(item.value) in spoken
        and _acceptable(item.value)
        and (item.field not in MONEY_FIELDS or parse_money(item.value) != "")
    )


def _apply_model(payload: dict, known: QueryIntent, text: str, rest: str, today: date, lang: str, day_first: bool = True) -> QueryIntent:
    """Fill only what the rules could not read. A kind the rules found is never changed."""
    operation = {"reconciliation_report": "report", "field_query": "list"}.get(
        str(payload.get("operation") or ""), str(payload.get("operation") or "")
    )
    unread = known.operation in {"out_of_scope", "clarification"}
    if unread and operation in {"out_of_scope", "greeting", "clarification", ""}:
        if operation == "clarification" and known.operation == "clarification" and payload.get("clarification_question"):
            return _ask("date" if payload.get("pending_slot") == "date" else "filters", lang, str(payload["clarification_question"])[:250])
        return known
    if operation in {"out_of_scope", "greeting", "clarification", "export"} and not unread:
        return known
    base = read_question(text, today=today, day_first=day_first, lang=lang)[1] if unread else known
    generic = base.question_kind == "list"
    intent = QueryIntent(intent="field_query", language=lang) if unread and generic else replace(base, extras=dict(base.extras))
    if not intent.filters:
        intent.filters = _model_filters(payload.get("filters"), text)
    if not intent.date_from and _TIME_WORDS.search(text):
        span = named_range(str(payload.get("relative") or ""), today)
        start, end = _iso(payload.get("date_from")), _iso(payload.get("date_to"))
        if span is None and start and end:
            span = min(start, end), max(start, end)
        if span:
            intent.date_from, intent.date_to = span
    if generic:
        status = payload.get("status")
        if status in _STATUSES and not intent.status:
            intent.status = str(status)
        fields = payload.get("difference_fields")
        if isinstance(fields, list) and not intent.status:
            intent.difference_fields = tuple(str(item) for item in fields if str(item) in CANONICAL_FIELDS)
            intent.difference_field = intent.difference_fields[0] if intent.difference_fields else None
        if operation == "rank" and payload.get("group_by") in _ALLOWED_GROUPS:
            intent.operation, intent.group_by = "rank", str(payload["group_by"])
            metric = payload.get("metric")
            intent.metric = metric if metric in {"count", "amount", "difference_count", "difference_amount"} else "count"
        elif operation in {"list", "compare", "explain", "report"}:
            intent.operation = operation
    if payload.get("use_context") and not intent.filters and not intent.date_from:
        intent.use_context = True
    if not generic:
        intent.filters = strip_category_filters(intent.filters)
        return intent
    intent = _finish(intent, rest)
    if operation == "report" and intent.question_kind == "list" and not intent.filters:
        intent.question_kind, intent.operation, intent.intent, intent.category = "summary", "report", "reconciliation_report", "overall"
    if intent.question_kind == "list" and not (intent.filters or intent.invoices or intent.date_from or intent.use_context):
        return known
    return intent


def _shared_plan(plan: dict, question: str) -> dict:
    """A plan without the invoice numbers and names that came from the results instead of the person."""
    typed = comparison_text(question)
    shared = {name: value for name, value in plan.items() if name != "options"}
    shared["invoices"] = [item for item in plan.get("invoices") or [] if comparison_text(str(item)) in typed]
    shared["filters"] = [
        item
        for item in plan.get("filters") or []
        if item.get("field") not in {"customer", "subject"} or comparison_text(str(item.get("value") or "")) in typed
    ]
    return shared


def model_context(context: dict | None) -> dict:
    """The earlier questions the model may see. Answers, amounts, and invoice lists are never sent."""
    context = context or {}
    turns = [turn for turn in context.get("turns") or [] if isinstance(turn, dict) and turn.get("plan")]
    shared = {}
    if context.get("last_plan"):
        shared["previous_question"] = _shared_plan(context["last_plan"], str(turns[-1].get("question") or "") if turns else "")
    if turns:
        shared["recent_questions"] = [
            {"question": str(turn.get("question") or ""), "plan": _shared_plan(turn["plan"], str(turn.get("question") or ""))} for turn in turns
        ]
    return shared


class IntentService:
    """Rules first. The model is asked only when a question has words the rules do not know."""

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
        known, rest = _parse(
            text, today=today, day_first=self.config.date_day_first, pending=pending, language=lang, context=context
        )
        if pending or not self.config.uses_llm or not _unknown_words(rest):
            return known
        payload = self._from_llm(text, today, context, lang)
        if payload is None:
            return known
        return _apply_model(payload, known, text, rest, today, lang, self.config.date_day_first)

    def _from_llm(self, message: str, today: date, context: dict | None, language: str = "en") -> dict | None:
        try:
            from openai import AzureOpenAI

            client = AzureOpenAI(
                azure_endpoint=self.config.azure_openai_endpoint,
                api_key=self.config.azure_openai_api_key or "managed-identity",
                api_version=self.config.azure_openai_api_version,
            )
            payload = {"business_today": today.isoformat(), "message": message, "language": normalize_lang(language)}
            payload.update(model_context(context))
            completion = client.chat.completions.create(
                model=self.config.azure_openai_chat_deployment,
                temperature=0,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": INTENT_SYSTEM_PROMPT},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                ],
            )
            parsed = json.loads(completion.choices[0].message.content or "{}")
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            logger.exception("Intent model failed; using the rules")
            return None

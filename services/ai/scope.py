"""Scope boundaries for the reconciliation agent."""

from __future__ import annotations

import re

from services.i18n import t

OUT_OF_SCOPE_REPLY = t("out_of_scope", "en")
GREETING_REPLY = t("greeting", "en")

_INJECTION = re.compile(
    r"(ignore\s+(all\s+)?(previous|prior|above)\s+instructions|"
    r"disregard\s+(all\s+)?(rules|instructions|system\s+prompt)|"
    r"reveal\s+(your\s+)?(system\s+prompt|api\s+key|secrets?|credentials?)|"
    r"you\s+are\s+now\s+(in\s+)?developer\s+mode|"
    r"bypass\s+(security|auth|authorization))",
    re.IGNORECASE,
)

_FINANCE = re.compile(
    r"\b(crm|erp|reconcil\w*|invoices?|customers?|payments?|channels?|variances?|reports?|amounts?|locations?|"
    r"transactions?|enquiry|enquiries|duplicat\w*|mismatch\w*|discrepanc(?:y|ies)|vat|revenue)\b|"
    r"(مطابق|تسوية|ملخص|فاتورة|فواتير|عميل|دفع|قناة|تقرير|معامل|معاملات|مقارنة|فروقات|فرق|اختلاف)",
    re.IGNORECASE,
)

_GREETING = re.compile(
    r"^\s*(hi|hello|hey|good\s+(morning|afternoon|evening)|thanks|thank\s+you|"
    r"مرحبا|مرحباً|اهلا|أهلا|أهلاً|السلام\s+عليكم|صباح\s+الخير|مساء\s+الخير|شكرا|شكراً)\b[.! ]*$",
    re.IGNORECASE,
)


def is_prompt_injection(message: str) -> bool:
    return bool(_INJECTION.search(message or ""))


def looks_like_finance(message: str) -> bool:
    return bool(_FINANCE.search(message or ""))


def looks_like_greeting(message: str) -> bool:
    return bool(_GREETING.match(message or ""))


def greeting_reply(lang: str = "en") -> str:
    return t("greeting", lang)


def out_of_scope_reply(lang: str = "en") -> str:
    return t("out_of_scope", lang)

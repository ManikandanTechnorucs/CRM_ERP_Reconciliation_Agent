"""Turn raw CRM and ERP rows into comparable records."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from services.reconciliation.fields import (
    CANONICAL_FIELDS,
    MONEY_FIELDS,
    aliases_for,
    header_key,
    superapp_canonical_key,
)
from services.reconciliation.models import SourceRecord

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


def collapse_text(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip())


def comparison_text(value: str) -> str:
    return collapse_text(value).casefold()


def cell_to_str(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return format(Decimal(str(value)), "f")
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value).strip()


def parse_money(value: str) -> str:
    text = collapse_text(value)
    if not text or text.lower() in {"null", "none", "na", "n/a", "-"}:
        return ""
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1]
    text = text.replace(",", "")
    text = re.sub(r"[^0-9.\-]", "", text)
    if text in {"", "-", ".", "-."}:
        return ""
    try:
        amount = Decimal(text)
    except InvalidOperation:
        return ""
    if negative:
        amount = -amount
    return f"{amount.quantize(Decimal('0.01'))}"


def parse_business_date(value: str, *, timezone_name: str, day_first: bool) -> date | None:
    text = collapse_text(value)
    if not text or text.lower() in {"null", "none", "na", "n/a"}:
        return None
    zone = ZoneInfo(timezone_name)

    iso_match = re.match(
        r"^(\d{4})-(\d{2})-(\d{2})(?:[t\s](\d{2}):(\d{2})(?::(\d{2}))?)?(z|[+-]\d{2}:?\d{2})?$",
        text,
        re.IGNORECASE,
    )
    if iso_match:
        year, month, day = int(iso_match.group(1)), int(iso_match.group(2)), int(iso_match.group(3))
        if iso_match.group(4) is not None:
            hour = int(iso_match.group(4))
            minute = int(iso_match.group(5))
            second = int(iso_match.group(6) or 0)
            tz_token = iso_match.group(7)
            if tz_token:
                if tz_token.lower() == "z":
                    moment = datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)
                else:
                    sign = 1 if tz_token[0] == "+" else -1
                    digits = tz_token[1:].replace(":", "")
                    offset_hours = int(digits[:2])
                    offset_minutes = int(digits[2:4] or 0)
                    from datetime import timedelta

                    moment = datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)
                    moment -= timedelta(hours=sign * offset_hours, minutes=sign * offset_minutes)
                return moment.astimezone(zone).date()
            return datetime(year, month, day, hour, minute, second, tzinfo=zone).date()
        return date(year, month, day)

    named = re.match(
        r"^(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)\s+(\d{4})$",
        text,
        re.IGNORECASE,
    )
    if named:
        month = _MONTHS.get(named.group(2).lower())
        if month:
            return date(int(named.group(3)), month, int(named.group(1)))

    numeric = re.match(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})$", text)
    if numeric:
        first = int(numeric.group(1))
        second = int(numeric.group(2))
        year = int(numeric.group(3))
        if year < 100:
            year += 2000
        if day_first:
            day, month = first, second
        else:
            month, day = first, second
        try:
            return date(year, month, day)
        except ValueError:
            try:
                return date(year, first, second) if day_first else date(year, second, first)
            except ValueError:
                return None
    return None


def _stable_id(source: str, parts: list[str]) -> str:
    payload = json.dumps([source, *parts], ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:40]
    return f"{source}_{digest}"


def _content_hash(normalized: dict[str, str], raw: dict[str, str]) -> str:
    payload = json.dumps({"normalized": normalized, "raw": raw}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _identity_parts(source: str, normalized: dict[str, str]) -> list[str]:
    invoice = normalized.get("invoice_number", "")
    if source == "crm":
        extras = [
            normalized.get("application_id", ""),
            normalized.get("payment_id", ""),
            normalized.get("superapp_payment_number", ""),
        ]
    else:
        extras = [
            normalized.get("application_id", ""),
            normalized.get("payment_reference_id", ""),
            normalized.get("payment_gateway_transactions_id", ""),
        ]
    if any(extras):
        return [invoice, *extras]
    row_hash = hashlib.sha256(
        json.dumps(normalized, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:24]
    return [invoice, "row", row_hash]


def normalize_row(
    source: str,
    raw: dict[str, object],
    *,
    timezone_name: str,
    day_first: bool,
    superapp_erp_field: str,
    source_file: str = "",
) -> SourceRecord | None:
    """Normalize one source row. Returns None when the invoice number is blank."""
    alias = aliases_for(source)
    display: dict[str, str] = {key: "" for key in CANONICAL_FIELDS}
    for header, value in raw.items():
        canonical = alias.get(header_key(str(header)))
        if not canonical:
            continue
        text = cell_to_str(value)
        if text and not display.get(canonical):
            display[canonical] = collapse_text(text)

    if source == "erp":
        if not display["customer"] and display["customer_secondary"]:
            display["customer"] = display["customer_secondary"]
        if not display["business_date"] and display["created"]:
            display["business_date"] = display["created"]
        if display["channel_name"]:
            display["channel"] = display["channel_name"]
        if display["payment_channel_name"]:
            display["payment_source"] = display["payment_channel_name"]
        if display["report_name_final"]:
            display["report_type"] = display["report_name_final"]
        if not display["unit_price"] and display["amount"]:
            display["unit_price"] = display["amount"]
        if not display["vat"] and display["vat_amount"]:
            display["vat"] = display["vat_amount"]
        superapp_key = superapp_canonical_key(superapp_erp_field)
        if display.get(superapp_key):
            display["superapp_payment_number"] = display[superapp_key]

    normalized: dict[str, str] = {}
    for key, shown in display.items():
        if key in MONEY_FIELDS:
            normalized[key] = parse_money(shown)
        elif key == "business_date":
            parsed = parse_business_date(shown, timezone_name=timezone_name, day_first=day_first)
            normalized[key] = parsed.isoformat() if parsed else ""
        else:
            normalized[key] = comparison_text(shown)

    invoice = normalized.get("invoice_number", "")
    if not invoice:
        return None

    business_date = parse_business_date(display.get("business_date", ""), timezone_name=timezone_name, day_first=day_first)
    raw_text = {str(key): cell_to_str(value) for key, value in raw.items()}
    record_id = _stable_id(source, _identity_parts(source, normalized))
    return SourceRecord(
        source=source,
        business_date=business_date,
        invoice_number=invoice,
        invoice_display=display.get("invoice_number") or invoice,
        normalized=normalized,
        display=display,
        raw=raw_text,
        record_id=record_id,
        content_hash=_content_hash(normalized, raw_text),
        source_file=source_file,
    )

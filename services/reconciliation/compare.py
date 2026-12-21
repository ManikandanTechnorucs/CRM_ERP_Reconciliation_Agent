"""Field comparison. Equal amounts never create a match by themselves."""

from __future__ import annotations

from decimal import Decimal

from services.reconciliation.fields import COMPARE_FIELDS
from services.reconciliation.models import SourceRecord

_FIELD_ORDER = [label for _key, label, _kind in COMPARE_FIELDS]


def compare_pair(crm: SourceRecord, erp: SourceRecord, tolerance: Decimal) -> list[str]:
    """Return human-readable differences for mapped fields. An empty list means the fields agree."""
    differences: list[str] = []
    for key, label, kind in COMPARE_FIELDS:
        left = crm.normalized.get(key, "")
        right = erp.normalized.get(key, "")
        if kind == "money":
            if left == "" and right == "":
                continue
            if left == "" or right == "":
                differences.append(f"{label} differs (CRM: {left or 'blank'}, ERP: {right or 'blank'})")
                continue
            if abs(Decimal(left) - Decimal(right)) > tolerance:
                differences.append(f"{label} differs (CRM: {left}, ERP: {right})")
            continue
        if left != right:
            crm_shown = crm.display.get(key) or "blank"
            erp_shown = erp.display.get(key) or "blank"
            differences.append(f"{label} differs (CRM: {crm_shown}, ERP: {erp_shown})")
    return differences


def field_labels(differences: list[str] | tuple[str, ...]) -> list[str]:
    """Field names from detailed difference text, in comparison order."""
    found = {item.split(" differs", 1)[0].strip() for item in differences if " differs" in item}
    return [label for label in _FIELD_ORDER if label in found]


def join_field_names(labels: list[str]) -> str:
    if not labels:
        return ""
    if len(labels) == 1:
        return f"{labels[0]} differs"
    if len(labels) == 2:
        return f"{labels[0]} and {labels[1]} differ"
    return ", ".join(labels[:-1]) + f", and {labels[-1]} differ"


def signed_day_text(day_delta: int) -> str:
    unit = "day" if abs(day_delta) == 1 else "days"
    if day_delta > 0:
        return f"+{day_delta} {unit}"
    if day_delta < 0:
        return f"{day_delta} {unit}"
    return "same day"


def pair_remark(differences: list[str] | tuple[str, ...], day_delta: int) -> str:
    """One short remark. Detailed CRM and ERP values stay on the difference list."""
    parts: list[str] = []
    field_text = join_field_names(field_labels(differences))
    if field_text:
        parts.append(field_text)
    if day_delta != 0:
        phrase = f"cross-date ({signed_day_text(day_delta)})"
        parts.append(phrase if parts else phrase[:1].upper() + phrase[1:])
    return "; ".join(parts)


def duplicate_remark(crm_count: int, erp_count: int) -> str:
    crm_duplicate = crm_count > 1
    erp_duplicate = erp_count > 1
    if crm_duplicate and erp_duplicate:
        return f"Duplicate invoice in CRM ({crm_count} rows) and ERP ({erp_count} rows)"
    if crm_duplicate:
        return f"Duplicate invoice in CRM ({crm_count} rows)"
    if erp_duplicate:
        return f"Duplicate invoice in ERP ({erp_count} rows)"
    if crm_count >= 1 and erp_count == 0:
        return "Missing in ERP"
    if erp_count >= 1 and crm_count == 0:
        return "Missing in CRM"
    return ""

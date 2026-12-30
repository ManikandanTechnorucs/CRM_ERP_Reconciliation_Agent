"""Normalized transaction records shared by sync, matching, and reporting."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any


def money_or_zero(value: str) -> Decimal:
    text = (value or "").strip()
    if not text:
        return Decimal("0.00")
    return Decimal(text)


@dataclass
class SourceRecord:
    """One CRM or ERP transaction after normalization."""

    source: str
    business_date: date | None
    invoice_number: str
    invoice_display: str
    normalized: dict[str, str]
    display: dict[str, str]
    raw: dict[str, str]
    record_id: str
    content_hash: str
    source_file: str = ""
    differences: tuple[str, ...] = field(default_factory=tuple)

    def amount(self, key: str) -> Decimal:
        return money_or_zero(self.normalized.get(key, ""))

    def text(self, key: str, *, display: bool = False) -> str:
        source = self.display if display else self.normalized
        return source.get(key, "") or ""


@dataclass
class Contribution:
    """One summary atom. A confirmed pair contributes both sides once."""

    status: str
    invoice_number: str
    group_date: date
    description_key: str
    description: str
    channel_key: str
    channel: str
    crm_count: int
    crm_amount: Decimal
    erp_count: int
    erp_amount: Decimal
    remark: str
    crm_date: date | None = None
    erp_date: date | None = None
    day_delta: int | None = None
    differences: tuple[str, ...] = ()
    crm_record_id: str | None = None
    erp_record_id: str | None = None
    location_key: str = ""
    location: str = ""

    @property
    def enquiry_variance(self) -> int:
        return self.crm_count - self.erp_count

    @property
    def amount_variance(self) -> Decimal:
        return (self.crm_amount - self.erp_amount).quantize(Decimal("0.01"))


@dataclass
class ReconciliationResult:
    report_date: date
    lines: list[Contribution]

    def to_audit(self, run_id: str) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for index, line in enumerate(self.lines):
            entries.append(
                {
                    "id": f"{run_id}_{index:05d}",
                    "reportDate": self.report_date.isoformat(),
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
        return entries

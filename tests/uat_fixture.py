"""Invented rows and a fixed clock for the answer and guardrail tests. No live source is used."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import services.datalake.fixture_data as fixture_data
from config import Config
from services.bootstrap import build_context

AUGUST = datetime(2026, 8, 12, 8, 0, tzinfo=timezone.utc)
# The guardrail prompts name 30 Dec 2026, so their invented rows fall on that day.
DECEMBER = datetime(2026, 12, 31, 8, 0, tzinfo=timezone.utc)
_base_rows = fixture_data.build_fixture_rows


def _rows(today: date):
    """The sample rows plus a failed line, a blank channel, an ERP duplicate, and a CRM row without an invoice."""
    crm, erp = _base_rows(today)
    yesterday = today - timedelta(days=1)

    def crm_row(invoice: str, application: str, price: str) -> dict[str, str]:
        return {
            **crm[0],
            "Date": yesterday.strftime("%d/%m/%Y"),
            "Invoice No": invoice,
            "Customer": "Customer QX",
            "Application Id": application,
            "SuperApp Payment Number": f"SAP-{application}",
            "Payment Id": f"PAY-{application}",
            "Unit Price": price,
            "VAT": "0.00",
            "Total Price": price,
        }

    def erp_row(invoice: str, application: str, price: str, **changes: str) -> dict[str, str]:
        row = fixture_data._erp(
            yesterday, invoice, "Customer QX", "Credit Report", application, "SuperApp", f"SAP-{application}", "Web", "Dubai", price, price, "Online"
        )
        return {**row, "Status": "Successful", **changes}

    crm += [
        crm_row("INV-1011", "APP-1011", "90.00"),
        crm_row("INV-1012", "APP-1012", "45.00"),
        crm_row("INV-1013", "APP-1013", "35.00"),
        crm_row("", "APP-1014", "20.00"),
    ]
    erp += [
        erp_row("INV-1011", "APP-1011", "90.00", **{"Channel": "", "Channel ID": "", "Channel Name": "", "Institution ID": "31003"}),
        erp_row("INV-1012", "APP-1012", "45.00", **{"Payment Gateway Transactions ID": "GW-1", "CRM Payment reference": "PAY-APP-1012", "Created": "2026-08-11T21:47:52"}),
        erp_row("INV-1012", "APP-1012", "45.00", **{"Payment Gateway Transactions ID": "GW-2", "CRM Payment reference": "PAY-APP-1012", "Created": "2026-08-11T22:04:52"}),
        erp_row("INV-1013", "APP-1013", "35.00", Status="Failed"),
    ]
    # One amount difference on the day before, so that two days can be compared.
    before = (yesterday - timedelta(days=1)).strftime("%d/%m/%Y")
    crm.append({**crm_row("INV-1015", "APP-1015", "12.00"), "Date": before})
    erp.append(erp_row("INV-1015", "APP-1015", "10.00", **{"Invoice date": before, "Created": before}))
    return crm, erp


def make_context(monkeypatch, now: datetime):
    monkeypatch.setattr(fixture_data, "build_fixture_rows", _rows)
    config = Config.from_env()
    assert config.resolved_backend == "fixture"
    assert not config.uses_llm and not config.uses_cosmos
    return build_context(config, warm=True, clock=lambda: now)


def forbid_reads(monkeypatch, context) -> None:
    """Any attempt to load CRM or ERP rows, or to store a report, fails the test."""

    def blocked(*_args, **_kwargs):
        raise AssertionError("A refused message reached the data layer")

    for name in ("read_source", "read_all", "read_raw_rows"):
        monkeypatch.setattr(context.reader, name, blocked)
    for name in ("query", "query_all"):
        if hasattr(context.store, name):
            monkeypatch.setattr(context.store, name, blocked)
    monkeypatch.setattr(context.reports, "save", blocked)

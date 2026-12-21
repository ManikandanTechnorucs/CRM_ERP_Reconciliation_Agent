"""Shared record factory for reconciliation tests."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from services.reconciliation.models import SourceRecord
from services.reconciliation.normalizer import comparison_text


def make_record(
    source: str,
    on: date,
    invoice: str,
    *,
    customer: str = "ABC",
    report_type: str = "Credit Report",
    application_id: str = "APP-1",
    payment_source: str = "SuperApp",
    superapp: str = "SAP-1",
    request_type: str = "Online",
    location: str = "Dubai",
    unit_price: str = "100.00",
    total: str = "105.00",
    channel: str = "Web",
    payment_id: str = "PAY-1",
    payment_reference_id: str = "SAP-1",
) -> SourceRecord:
    normalized = {
        "invoice_number": comparison_text(invoice),
        "business_date": on.isoformat(),
        "customer": comparison_text(customer),
        "customer_secondary": "",
        "report_type": comparison_text(report_type),
        "application_id": comparison_text(application_id),
        "payment_source": comparison_text(payment_source),
        "superapp_payment_number": comparison_text(superapp),
        "request_initiation_type": comparison_text(request_type),
        "location": comparison_text(location),
        "unit_price": str(Decimal(unit_price).quantize(Decimal("0.01"))),
        "total_price": str(Decimal(total).quantize(Decimal("0.01"))),
        "channel": comparison_text(channel),
        "channel_name": comparison_text(channel),
        "vat": "",
        "payment_id": comparison_text(payment_id),
        "method_of_payment": "",
        "customer_subject_id": "",
        "subscriber_group": "",
        "report_id": "",
        "crm_payment_reference": "",
        "quantity": "",
        "amount": "",
        "vat_amount": "",
        "journal": "",
        "channel_id": "",
        "payment_channel_name": "",
        "payment_gateway_transactions_id": "",
        "payment_reference_id": comparison_text(payment_reference_id),
        "created": "",
        "period": "",
        "report_name_final": "",
        "record_type": "",
    }
    display = {
        key: value
        for key, value in {
            "invoice_number": invoice.strip(),
            "customer": customer.strip(),
            "report_type": report_type.strip(),
            "application_id": application_id.strip(),
            "payment_source": payment_source.strip(),
            "superapp_payment_number": superapp.strip(),
            "request_initiation_type": request_type.strip(),
            "location": location.strip(),
            "unit_price": normalized["unit_price"],
            "total_price": normalized["total_price"],
            "channel": channel.strip(),
        }.items()
    }
    record_id = f"{source}_{invoice.strip()}_{on.isoformat()}_{payment_id}"
    return SourceRecord(
        source=source,
        business_date=on,
        invoice_number=normalized["invoice_number"],
        invoice_display=invoice.strip(),
        normalized=normalized,
        display=display,
        raw={"Invoice": invoice},
        record_id=record_id,
        content_hash=record_id,
        source_file="test",
    )

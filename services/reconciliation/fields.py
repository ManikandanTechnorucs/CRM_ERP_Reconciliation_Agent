"""Canonical CRM and ERP fields, aliases, and comparison rules."""

from __future__ import annotations

import re

CANONICAL_FIELDS: tuple[str, ...] = (
    "invoice_number",
    "business_date",
    "customer",
    "customer_secondary",
    "report_type",
    "application_id",
    "payment_source",
    "superapp_payment_number",
    "request_initiation_type",
    "location",
    "unit_price",
    "total_price",
    "channel",
    "channel_name",
    "vat",
    "payment_id",
    "method_of_payment",
    "customer_subject_id",
    "subscriber_group",
    "report_id",
    "crm_payment_reference",
    "quantity",
    "amount",
    "vat_amount",
    "journal",
    "channel_id",
    "payment_channel_name",
    "payment_gateway_transactions_id",
    "payment_reference_id",
    "created",
    "period",
    "report_name_final",
    "record_type",
    "transaction_status",
)

MONEY_FIELDS = frozenset({"unit_price", "total_price", "vat", "amount", "vat_amount"})

# Official mapped comparisons. Channel is included because the summary groups by it.
COMPARE_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("customer", "Customer", "text"),
    ("report_type", "Report Type", "text"),
    ("application_id", "Application Id", "text"),
    ("payment_source", "Payment Source", "text"),
    ("request_initiation_type", "Request Initiation Type", "text"),
    ("location", "Location", "text"),
    ("channel", "Channel", "text"),
    ("unit_price", "Unit Price", "money"),
    ("total_price", "Total Price", "money"),
)

CRM_ALIASES: dict[str, str] = {
    "date": "business_date",
    "invoiceno": "invoice_number",
    "invoicenumber": "invoice_number",
    "customer": "customer",
    "reporttype": "report_type",
    "applicationid": "application_id",
    "requestinitiationtype": "request_initiation_type",
    "paymentsource": "payment_source",
    "methodofpayment": "method_of_payment",
    "superapppaymentnumber": "superapp_payment_number",
    "paymentid": "payment_id",
    "transactionstatus": "transaction_status",
    "paymentstatus": "transaction_status",
    "channel": "channel",
    "location": "location",
    "unitprice": "unit_price",
    "vat": "vat",
    "totalprice": "total_price",
}

ERP_ALIASES: dict[str, str] = {
    "crminvoicenumber": "invoice_number",
    "invoicenumber": "invoice_number",
    "invoicedate": "business_date",
    "customersubjectid": "customer_subject_id",
    "customer": "customer_secondary",
    "customername": "customer",
    "subscribergroup": "subscriber_group",
    "reportid": "report_id",
    "crmpaymentreference": "crm_payment_reference",
    "location": "location",
    "paymentmethod": "method_of_payment",
    "quantity": "quantity",
    "amount": "amount",
    "vatamount": "vat_amount",
    "journal": "journal",
    "channel": "channel",
    "channelid": "channel_id",
    "channelname": "channel_name",
    "crmrequestnumber": "application_id",
    "paymentchannel": "payment_source",
    "paymentchannelname": "payment_channel_name",
    "paymentgatewaytransactionsid": "payment_gateway_transactions_id",
    "paymentreferenceid": "payment_reference_id",
    "created": "created",
    "requestinitiationtype": "request_initiation_type",
    "period": "period",
    "amountfinal": "unit_price",
    "total": "total_price",
    "reportname": "report_type",
    "reportnamefinal": "report_name_final",
    "type": "record_type",
    "transactionstatus": "transaction_status",
    "paymentstatus": "transaction_status",
    "erpstatus": "transaction_status",
}

SUPERAPP_FIELD_KEYS: dict[str, str] = {
    "paymentreferenceid": "payment_reference_id",
    "crmpaymentreference": "crm_payment_reference",
    "paymentgatewaytransactionsid": "payment_gateway_transactions_id",
}

FIELD_LABELS: dict[str, str] = {key: label for key, label, _kind in COMPARE_FIELDS}
FIELD_LABELS.update(
    {
        "vat": "VAT",
        "superapp_payment_number": "SuperApp Payment Number",
        "payment_id": "Payment Id",
        "method_of_payment": "Method of Payment",
        "quantity": "Quantity",
        "amount": "Amount",
        "journal": "Journal",
        "period": "Period",
        "record_type": "Type",
        "customer_subject_id": "Customer subject ID",
        "subscriber_group": "Subscriber group",
        "report_id": "Report ID",
        "payment_reference_id": "Payment Reference Id",
        "payment_gateway_transactions_id": "Payment Gateway Transactions ID",
        "crm_payment_reference": "CRM Payment reference",
        "transaction_status": "Transaction status",
        "subject": "Transaction",
        "amount": "Amount",
    }
)

# Phrases a finance user may use for a canonical field. Longer phrases are matched first.
FIELD_PHRASES: tuple[tuple[str, str], ...] = (
    ("superapp payment number", "superapp_payment_number"),
    ("super app payment number", "superapp_payment_number"),
    ("method of payment", "method_of_payment"),
    ("payment method", "method_of_payment"),
    ("payment source", "payment_source"),
    ("payment channel name", "payment_source"),
    ("payment channel", "payment_source"),
    ("application id", "application_id"),
    ("application number", "application_id"),
    ("crm request number", "application_id"),
    ("request number", "application_id"),
    ("report type", "report_type"),
    ("report name", "report_type"),
    ("unit price", "unit_price"),
    ("total price", "total_price"),
    ("total amount", "total_price"),
    ("vat amount", "vat"),
    ("payment id", "payment_id"),
    ("invoice number", "invoice_number"),
    ("invoice no", "invoice_number"),
    ("customer name", "customer"),
    ("channel name", "channel"),
    ("superapp payment", "superapp_payment_number"),
    ("location", "location"),
    ("channel", "channel"),
    ("customer", "customer"),
    ("vat", "vat"),
    ("invoice", "invoice_number"),
)

# Shown when a person asks to compare a transaction. The scheduled matcher still uses COMPARE_FIELDS.
QUESTION_COMPARE_FIELDS: tuple[tuple[str, str, str], ...] = (
    *COMPARE_FIELDS,
    ("method_of_payment", "Method of Payment", "text"),
    ("vat", "VAT", "money"),
    ("payment_id", "Payment Id", "text"),
)

SUBJECT_FIELDS: tuple[str, ...] = (
    "customer",
    "channel",
    "channel_name",
    "payment_source",
    "payment_channel_name",
)


def values_for(normalized: dict[str, str], field_name: str) -> list[str]:
    """Comparable values for a question field, including name and code aliases."""
    if field_name == "subject":
        keys = SUBJECT_FIELDS
    elif field_name == "channel":
        keys = ("channel", "channel_name")
    elif field_name == "payment_source":
        keys = ("payment_source", "payment_channel_name")
    elif field_name == "report_type":
        keys = ("report_type", "report_name_final")
    elif field_name == "unit_price":
        keys = ("unit_price", "amount")
    elif field_name == "vat":
        keys = ("vat", "vat_amount")
    elif field_name == "payment_id":
        # The ERP keeps the CRM payment ID in "CRM Payment reference".
        keys = ("payment_id", "crm_payment_reference")
    elif field_name == "superapp_payment_number":
        keys = ("superapp_payment_number", "payment_reference_id", "crm_payment_reference")
    else:
        keys = (field_name,)
    found: list[str] = []
    for key in keys:
        value = normalized.get(key, "")
        if value and value not in found:
            found.append(value)
    return found


def header_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def aliases_for(source: str) -> dict[str, str]:
    if source == "crm":
        return CRM_ALIASES
    if source == "erp":
        return ERP_ALIASES
    raise ValueError(f"Unknown source '{source}'")


def superapp_canonical_key(configured_name: str) -> str:
    return SUPERAPP_FIELD_KEYS.get(header_key(configured_name), "payment_reference_id")


def label_for(field_name: str) -> str:
    return FIELD_LABELS.get(field_name, field_name.replace("_", " ").title())

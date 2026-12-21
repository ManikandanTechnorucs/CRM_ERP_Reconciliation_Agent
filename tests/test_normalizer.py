from datetime import date

from services.reconciliation.normalizer import normalize_row, parse_business_date, parse_money


def test_money_and_blank_values():
    assert parse_money("1,234.5") == "1234.50"
    assert parse_money("(20)") == "-20.00"
    assert parse_money("") == ""
    assert parse_money("null") == ""
    assert parse_money("AED 10") == "10.00"


def test_dates_are_day_first_and_timezone_aware():
    assert parse_business_date("05/11/2026", timezone_name="Asia/Dubai", day_first=True) == date(2026, 11, 5)
    assert parse_business_date("2026-11-14", timezone_name="Asia/Dubai", day_first=True) == date(2026, 11, 14)
    assert parse_business_date("14 November 2026", timezone_name="Asia/Dubai", day_first=True) == date(2026, 11, 14)
    assert parse_business_date("   ", timezone_name="Asia/Dubai", day_first=True) is None
    assert parse_business_date("2026-12-16T22:30:00Z", timezone_name="Asia/Dubai", day_first=True) == date(2026, 12, 17)


def test_header_aliases_case_spaces_and_mapping():
    crm = normalize_row(
        "crm",
        {
            "Invoice No": "  inv-1001 ",
            "Customer": "  Abc   Corp ",
            "Total Price": "105",
            "Date": "16/12/2026",
            "Unit Price": "100.00",
            "Report Type": "Credit Report",
            "Channel": "Web",
            "Payment Source": "SuperApp",
            "Application Id": "APP-1",
            "SuperApp Payment Number": "SAP-1",
            "Request Initiation Type": "Online",
            "Location": "Dubai",
        },
        timezone_name="Asia/Dubai",
        day_first=True,
        superapp_erp_field="Payment Reference Id",
    )
    erp = normalize_row(
        "erp",
        {
            "CRM Invoice number": "INV-1001",
            "Customer name": "ABC CORP",
            "Customer": "SUBJECT",
            "Invoice date": "16/12/2026",
            "Amount-Final": "100.00",
            "Total": "105.00",
            "Report name": "Credit Report",
            "Payment Channel": "SuperApp",
            "CRM Request Number": "APP-1",
            "Payment Reference Id": "SAP-1",
            "Request Initiation Type": "Online",
            "Location": "Dubai",
            "Channel Name": "Web",
        },
        timezone_name="Asia/Dubai",
        day_first=True,
        superapp_erp_field="Payment Reference Id",
    )
    assert crm is not None and erp is not None
    assert crm.invoice_number == erp.invoice_number == "inv-1001"
    assert crm.normalized["customer"] == "abc corp"
    assert erp.normalized["customer"] == "abc corp"
    assert erp.normalized["superapp_payment_number"] == "sap-1"
    assert erp.normalized["unit_price"] == "100.00"
    assert erp.normalized["channel"] == "web"
    assert crm.business_date == date(2026, 12, 16)


def test_channel_name_is_used_when_the_code_differs():
    erp = normalize_row(
        "erp",
        {
            "CRM Invoice number": "INV-1",
            "Invoice date": "16/12/2026",
            "Channel": "CH-1",
            "Channel Name": "Dubai Now",
            "Payment Channel": "DN",
            "Payment Channel Name": "Dubai Now",
            "Report name": "Draft",
            "Report name-Final": "Individual Credit Report",
            "Amount": "70.00",
            "Amount-Final": "75.00",
            "VAT amount": "3.75",
            "Total": "78.75",
        },
        timezone_name="Asia/Dubai",
        day_first=True,
        superapp_erp_field="Payment Reference Id",
    )
    assert erp is not None
    assert erp.normalized["channel"] == "dubai now"
    assert erp.normalized["payment_source"] == "dubai now"
    assert erp.normalized["report_type"] == "individual credit report"
    assert erp.normalized["unit_price"] == "75.00"
    assert erp.normalized["vat"] == "3.75"


def test_blank_invoice_is_dropped():
    assert normalize_row(
        "crm",
        {"Invoice No": "  ", "Total Price": "10"},
        timezone_name="Asia/Dubai",
        day_first=True,
        superapp_erp_field="Payment Reference Id",
    ) is None

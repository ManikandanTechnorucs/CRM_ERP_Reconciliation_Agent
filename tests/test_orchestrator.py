import json
from datetime import datetime, timedelta, timezone
from io import BytesIO

from openpyxl import load_workbook

from services.ai.intent import WELCOME_YESTERDAY, WELCOME_YESTERDAY_AR
from services.bootstrap import build_context
from services.i18n import t
from services.jobs import job_plan
from services.reports.summary import SUMMARY_HEADERS
from config import Config


def _context():
    config = Config.from_env()
    assert config.resolved_backend == "fixture"
    return build_context(config, warm=True)


def test_openai_endpoint_drops_the_sdk_path(monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://example.openai.azure.com/openai/v1/")
    assert Config.from_env().azure_openai_endpoint == "https://example.openai.azure.com"


def test_chat_returns_an_error_answer_instead_of_http_500(monkeypatch):
    from fastapi.testclient import TestClient

    import api

    with TestClient(api.app) as client:
        monkeypatch.setattr(api._context.orchestrator, "handle", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("down")))
        response = client.post(
            "/api/chat",
            json={"message": "Yesterday's reconciliation report is ready. Would you like to preview it?", "session_id": "diag", "language": "en"},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["response_type"] == "error"
    assert body["answer"]


def test_job_plan_is_hourly_sync_retention_and_two_reconcile_times():
    config = Config.from_env()
    assert job_plan(config) == [
        ("sync", {"minute": 10}),
        ("retention", {"hour": 0, "minute": 30}),
        ("reconcile", {"hour": 0, "minute": 0}),
        ("reconcile", {"hour": 7, "minute": 0}),
    ]


def test_yesterday_report_preview_download_and_cache():
    context = _context()
    first = context.orchestrator.handle(
        "session-1",
        "Yesterday's reconciliation report is ready. Would you like to preview it?",
    )
    assert first.response_type == "reconciliation"
    assert first.source == "cosmos"
    assert first.preview is not None
    assert first.preview["columns"] == list(SUMMARY_HEADERS)
    assert first.preview["totals"]["crm_enquiries"] != "0"
    assert first.download_url
    content, name = context.reports.get_xlsx(first.report_id)
    assert name.endswith(".xlsx")
    workbook = load_workbook(BytesIO(content))
    assert workbook.sheetnames == ["Summary", "Variance"]
    sheet = workbook["Summary"]
    assert sheet["A3"].value == "Date"
    assert sheet["D3"].value == "CRM"
    assert sheet["F3"].value == "ERP"
    assert sheet["H3"].value == "Variance"
    assert sheet["J3"].value == "Remarks"
    assert [cell.value for cell in sheet[4]][:10] == [None, None, None, *SUMMARY_HEADERS[3:9], None]
    merges = {str(item) for item in sheet.merged_cells.ranges}
    assert {"D3:E3", "F3:G3", "H3:I3", "A3:A4", "J3:J4"} <= merges
    assert workbook["Summary"]["A1"].value == "Reconciliation Summary – CRM vs ERP"
    assert "rows loaded" not in sheet["A2"].value
    assert "Result rows: " in sheet["A2"].value
    second = context.orchestrator.handle(
        "session-1",
        "Yesterday's reconciliation report is ready. Would you like to preview it?",
    )
    assert second.source == "blob"


def test_stored_report_with_an_older_layout_is_rebuilt():
    context = _context()
    yesterday = context.orchestrator.today() - timedelta(days=1)
    first = context.orchestrator.handle("layout-1", WELCOME_YESTERDAY)
    old_preview = {key: value for key, value in first.preview.items() if key != "workbook_layout"}
    context.reports.files.clear()
    old = context.reports.save(
        b"old layout",
        report_date=yesterday,
        generated_at=datetime(2020, 1, 1, tzinfo=timezone.utc),
        answer=first.answer,
        source="cosmos",
        preview=old_preview,
        scheduled=False,
    )
    rebuilt = context.orchestrator.yesterday_report()
    assert rebuilt.source != "blob"
    assert rebuilt.report_id != old.report_id
    assert context.orchestrator.yesterday_report().report_id == rebuilt.report_id


def test_stale_superapp_remark_is_recomputed():
    context = _context()
    yesterday = context.orchestrator.today() - timedelta(days=1)
    context.reports.save(
        b"stale",
        report_date=yesterday,
        generated_at=datetime(2020, 1, 1, tzinfo=timezone.utc),
        answer="SuperApp Payment Number differs",
        source="blob",
        preview={
            "columns": ["Remarks"],
            "rows": [["SuperApp Payment Number differs"]],
            "totals": {"crm_enquiries": "1", "erp_enquiries": "1"},
        },
        scheduled=False,
    )
    fresh = context.orchestrator.handle("stale-session", WELCOME_YESTERDAY)
    assert fresh.source != "blob"
    assert fresh.preview is not None
    assert "SuperApp Payment Number" not in fresh.answer
    assert "SuperApp Payment Number" not in json.dumps(fresh.preview)
    again = context.orchestrator.handle("stale-session", WELCOME_YESTERDAY)
    assert again.source == "blob"
    assert "SuperApp Payment Number" not in again.answer
    assert "SuperApp Payment Number" not in json.dumps(again.preview)


def test_field_query_out_of_scope_clarification_and_historical_source():
    context = _context()
    payment = context.orchestrator.handle("session-2", "Show transactions where Payment Source is SuperApp")
    assert payment.response_type == "table"
    flat = " ".join(" ".join(row) for row in payment.preview["rows"]).lower()
    assert "1001" in flat
    assert "1009" not in flat

    outside = context.orchestrator.handle("session-3", "What's the weather in Paris?")
    assert outside.response_type == "out_of_scope"
    assert outside.preview is None

    clarify = context.orchestrator.handle(
        "session-4",
        "Generate a CRM-ERP reconciliation report for a specific date.",
    )
    assert clarify.response_type == "clarification"
    dated = context.orchestrator.handle("session-4", "15 November 2026")
    assert dated.response_type == "reconciliation"
    assert dated.source == "datalake"

    from datetime import timedelta

    today = context.config.business_today()
    old_day = today - timedelta(days=40)
    old = context.orchestrator.handle("session-5", f"Generate the reconciliation report for {old_day.strftime('%d/%m/%Y')}")
    assert old.source == "datalake"
    assert old.preview["totals"]["crm_enquiries"] != "0"


def test_questions_follow_the_asked_scope_and_hide_empty_tables():
    context = _context()
    forbidden = ("cosmos", "data lake", "datalake", "blob", "scheduler")

    payment = context.orchestrator.handle("scope-1", "Show transactions where Payment Source is SuperApp")
    assert payment.response_type == "table"
    assert payment.preview is not None
    flat = " ".join(" ".join(row) for row in payment.preview["rows"]).lower()
    assert "1001" in flat
    assert "1009" not in flat
    assert payment.download_url
    assert not any(word in payment.answer.lower() for word in forbidden)

    differences = context.orchestrator.handle("scope-1", "Which invoices have differences?")
    assert differences.preview is not None
    differed = " ".join(" ".join(row) for row in differences.preview["rows"]).lower()
    assert "1003" in differed
    assert "1009" not in differed
    assert not any(word in differences.answer.lower() for word in forbidden)

    invoice = context.orchestrator.handle("scope-2", "Show invoice INV-1001")
    assert invoice.preview is not None
    assert invoice.preview["columns"][0] == "Field"
    invoice_text = " ".join(" ".join(row) for row in invoice.preview["rows"]).lower()
    assert "customer" in invoice_text
    assert "match" in invoice.answer.lower()
    missing_invoice = context.orchestrator.handle("scope-2", "Is this invoice missing in ERP?")
    assert "no." in missing_invoice.answer.lower()
    assert missing_invoice.preview is None

    missing = context.orchestrator.handle("scope-3", "Show missing ERP transactions for yesterday")
    assert missing.preview is not None
    missing_text = " ".join(" ".join(row) for row in missing.preview["rows"]).lower()
    assert "1002" in missing_text

    ranking = context.orchestrator.handle("scope-4", "Which channel had the highest number of transactions yesterday?")
    assert ranking.preview is not None
    assert ranking.preview["columns"][0] == "Channel"
    assert "web" in ranking.answer.lower()

    empty = context.orchestrator.handle("scope-5", "Show all transactions for Aisha Khan")
    assert empty.preview is None
    assert empty.download_url is None
    assert "no transactions" in empty.answer.lower()

    context.orchestrator.handle("scope-6", "Show transactions where Payment Source is SuperApp")
    exported = context.orchestrator.handle("scope-6", "Export these results to Excel.")
    assert exported.download_url
    assert exported.preview is None
    assert "excel" in exported.answer.lower()


def _preview_text(result) -> str:
    assert result.preview is not None
    return " ".join(" ".join(row) for row in result.preview["rows"]).lower()


def test_category_questions_filter_preview_and_answers():
    context = _context()
    full = context.orchestrator.handle("cat-full", "Show yesterday's transactions")
    assert full.preview is not None
    full_rows = len(full.preview["rows"])

    variance = context.orchestrator.handle("cat-var", "What are the amount variances for yesterday?")
    assert variance.preview is not None
    assert variance.preview["focus"] == "amount_variance"
    assert variance.preview["show_details"] is False
    variance_text = _preview_text(variance)
    assert "1003" in variance_text
    assert "1002" not in variance_text
    assert "1001" not in variance_text
    assert len(variance.preview["rows"]) < full_rows
    assert "amount" in variance.answer.lower()
    statuses = [row[variance.preview["columns"].index("Status")].lower() for row in variance.preview["rows"]]
    assert statuses
    assert all(status == "difference" for status in statuses)
    exported = context.orchestrator.handle("cat-var", "Export these results to Excel.")
    assert exported.download_url
    content, _name = context.reports.get_xlsx(variance.report_id)
    workbook = load_workbook(BytesIO(content))
    exceptions = workbook["Variance"]
    invoices = [str(cell.value or "") for cell in exceptions["A"]]
    assert any("1003" in value for value in invoices)
    assert not any("1002" in value for value in invoices)

    details = context.orchestrator.handle(
        "cat-details",
        "Analyse the transaction details and identify the amount variances for yesterday.",
    )
    assert details.preview is not None
    assert details.preview["show_details"] is True
    assert "1003" in details.answer.lower()
    assert "invoice" in details.preview["columns"][0].lower()

    crm_only = context.orchestrator.handle(
        "cat-crm",
        "Analyse the transaction details and find the CRM-only transactions for yesterday.",
    )
    assert crm_only.preview is not None
    assert crm_only.preview["focus"] == "crm_only"
    crm_text = _preview_text(crm_only)
    assert "1002" in crm_text
    assert "1003" not in crm_text
    crm_statuses = [row[crm_only.preview["columns"].index("Status")] for row in crm_only.preview["rows"]]
    assert crm_statuses
    assert all(status == "Missing in ERP" for status in crm_statuses)
    assert "crm-only" in crm_only.answer.lower() or "missing in erp" in crm_only.answer.lower()

    channel = context.orchestrator.handle("cat-channel", "Show channel differences for yesterday")
    assert "no differences" in channel.answer.lower()
    assert channel.preview is None

    duplicates = context.orchestrator.handle("cat-dup", "Show duplicate transactions for yesterday")
    assert duplicates.preview is not None
    assert duplicates.preview["focus"] == "duplicate"
    assert "1005" in _preview_text(duplicates)

    report = context.orchestrator.handle("cat-report", "Show the reconciliation report for yesterday")
    assert report.preview is not None
    assert report.preview["columns"][0] == "Date"
    assert report.preview.get("focus") in {None, "overall", ""}


def test_ranking_and_revenue_answers_and_excel():
    context = _context()
    report_revenue = context.orchestrator.handle(
        "rank-type",
        "Which report type generates the highest transaction revenue yesterday?",
    )
    assert report_revenue.preview is not None
    assert report_revenue.preview["columns"][0] == "Report Type"
    assert report_revenue.preview["title"] == "Report type revenue"
    assert report_revenue.preview["focus"] == "rank"
    assert report_revenue.preview["rows"][0][0] == "Credit Report"
    assert "credit report" in report_revenue.answer.lower()
    assert "highest" in report_revenue.answer.lower() or "amount" in report_revenue.answer.lower()
    content, _name = context.reports.get_xlsx(report_revenue.report_id)
    workbook = load_workbook(BytesIO(content))
    assert "Ranking" in workbook.sheetnames
    ranking_sheet = workbook["Ranking"]
    assert ranking_sheet["A2"].value == "Report Type"
    assert ranking_sheet["A3"].value == report_revenue.preview["rows"][0][0]
    assert f'{ranking_sheet["D3"].value:,.2f}' == report_revenue.preview["rows"][0][3]
    assert "Summary" in workbook.sheetnames
    assert "Variance" in workbook.sheetnames

    channel_revenue = context.orchestrator.handle("rank-channel-amount", "Highest revenue by channel yesterday")
    assert channel_revenue.preview is not None
    assert channel_revenue.preview["columns"][0] == "Channel"
    assert channel_revenue.preview["title"] == "Channel revenue"
    assert channel_revenue.preview["rows"][0][0].lower() == "web"
    web_amount = channel_revenue.preview["rows"][0][3]
    branch_amount = next(row[3] for row in channel_revenue.preview["rows"] if row[0].lower() == "branch")
    assert web_amount != branch_amount

    channel_count = context.orchestrator.handle(
        "rank-channel-count",
        "Which channel had the highest number of transactions yesterday?",
    )
    assert channel_count.preview is not None
    assert channel_count.preview["columns"][0] == "Channel"
    assert channel_count.preview["title"] == "Channels"
    assert "web" in channel_count.answer.lower()

    payment_revenue = context.orchestrator.handle("rank-pay", "Revenue by payment source yesterday")
    assert payment_revenue.preview is not None
    assert payment_revenue.preview["columns"][0] == "Payment Source"
    assert payment_revenue.preview["title"] == "Payment source revenue"
    assert payment_revenue.preview["rows"][0][0] == "SuperApp"

    top_customers = context.orchestrator.handle("rank-customer", "Top performing customers yesterday")
    assert top_customers.preview is not None
    assert top_customers.preview["columns"][0] == "Customer"

    variance = context.orchestrator.handle("rank-keep-var", "What are the amount variances for yesterday?")
    assert variance.preview is not None
    assert variance.preview["focus"] == "amount_variance"
    assert "Invoice" in variance.preview["columns"]

    crm_only = context.orchestrator.handle("rank-keep-crm", "Show CRM-only transactions for yesterday")
    assert crm_only.preview is not None
    assert crm_only.preview["focus"] == "crm_only"

    customer = context.orchestrator.handle("rank-keep-cust", "Show all transactions for customer ABC yesterday")
    assert customer.preview is not None
    assert "Invoice" in customer.preview["columns"]

    invoice = context.orchestrator.handle("rank-keep-inv", "Show invoice INV-1001")
    assert invoice.preview is not None
    assert invoice.preview["columns"][0] in {"Field", "Invoice"}

    report = context.orchestrator.handle("rank-keep-report", "Show the reconciliation report for yesterday")
    assert report.preview is not None
    assert report.preview["columns"][0] == "Date"
    report_book = load_workbook(BytesIO(context.reports.get_xlsx(report.report_id)[0]))
    assert report_book.sheetnames == ["Summary", "Variance"]


def test_undated_invoice_and_field_searches_skip_the_default_range():
    context = _context()
    historical = context.orchestrator.handle("undated-old", "Analyze the details of invoice INV-OLD-1.")
    assert historical.preview is not None
    historical_text = " ".join(" ".join(row) for row in historical.preview["rows"]).lower()
    assert "historical co" in historical_text or "inv-old-1" in historical.answer.lower()
    assert "16/" not in historical.answer
    assert historical.download_url

    missing = context.orchestrator.handle("undated-missing", "Analyze the details of invoice INV-MISSING.")
    assert missing.preview is None
    assert "no transactions" in missing.answer.lower()
    assert "16/" not in missing.answer
    assert " to " not in missing.answer.lower()

    dated = context.orchestrator.handle("dated-invoice", "Show invoice INV-1001 yesterday")
    assert dated.preview is not None
    assert dated.preview["columns"][0] == "Field"

    payment = context.orchestrator.handle("undated-pay", "Show transactions where Payment Source is SuperApp")
    assert payment.preview is not None
    payment_text = " ".join(" ".join(row) for row in payment.preview["rows"]).lower()
    assert "1001" in payment_text
    assert "old-1" in payment_text

    report = context.orchestrator.handle("dated-report-keep", "Show the reconciliation report for yesterday")
    assert report.preview is not None
    assert report.preview["columns"][0] == "Date"
    report_book = load_workbook(BytesIO(context.reports.get_xlsx(report.report_id)[0]))
    assert report_book.sheetnames == ["Summary", "Variance"]

    variance = context.orchestrator.handle("dated-var-keep", "What are the amount variances for yesterday?")
    assert variance.preview is not None
    assert variance.preview["focus"] == "amount_variance"

    crm_only = context.orchestrator.handle("dated-crm-keep", "Show CRM-only transactions for yesterday")
    assert crm_only.preview is not None
    assert crm_only.preview["focus"] == "crm_only"


def test_invoice_compare_marks_one_sided_fields_and_keeps_paired_results():
    context = _context()
    crm_only = context.orchestrator.handle("crm-only-compare", "Analyze the details of invoice INV-1002.")
    assert crm_only.preview is not None
    rows = {row[0]: row for row in crm_only.preview["rows"]}
    assert rows["Customer"][1]
    assert rows["Customer"][2] == "-"
    assert rows["Customer"][3] == "Only in CRM"
    assert rows["Date"][2] == "-"
    assert rows["Date"][3] == "Only in CRM"
    assert all(row[2] == "-" for row in crm_only.preview["rows"])
    assert all(row[3] == "Only in CRM" for row in crm_only.preview["rows"])
    assert all("blank" not in row for row in crm_only.preview["rows"])

    erp_only = context.orchestrator.handle("erp-only-compare", "Analyze the details of invoice INV-1008.")
    assert erp_only.preview is not None
    erp_rows = {row[0]: row for row in erp_only.preview["rows"]}
    assert erp_rows["Customer"][1] == "-"
    assert erp_rows["Customer"][3] == "Only in ERP"
    assert erp_rows["Date"][1] == "-"
    assert erp_rows["Date"][3] == "Only in ERP"

    matched = context.orchestrator.handle("matched-compare", "Show invoice INV-1001")
    assert matched.preview is not None
    matched_customer = next(row for row in matched.preview["rows"] if row[0] == "Customer")
    assert matched_customer[3] == "Matches"

    differed = context.orchestrator.handle("diff-compare", "Show invoice INV-1003")
    assert differed.preview is not None
    total = next(row for row in differed.preview["rows"] if row[0] == "Total Price")
    assert total[3] == "Differs"
    customer = next(row for row in differed.preview["rows"] if row[0] == "Customer")
    assert customer[3] == "Matches"


def test_period_report_totals_include_status_counts():
    context = _context()
    report = context.orchestrator.handle("period-summary", "Give me the report for yesterday.")
    assert report.preview is not None
    totals = report.preview["totals"]
    assert totals["crm_enquiries"] != "0"
    assert totals["erp_enquiries"] != "0"
    for key in (
        "matched",
        "crm_only",
        "erp_only",
        "mismatched",
        "mismatch_invoices",
        "cross_date",
        "duplicate",
        "channel_differs",
        "amount_differs",
    ):
        assert key in totals
    assert int(totals["crm_only"].replace(",", "")) >= 1
    assert int(totals["mismatched"].replace(",", "")) >= 1

    week = context.orchestrator.handle("period-week", "Give me the report for this week.")
    assert week.preview is not None
    assert week.preview["totals"]["crm_enquiries"]
    assert "matched" in week.preview["totals"]

    month = context.orchestrator.handle("period-month", "Give me the report for December 2026.")
    assert month.preview is not None
    assert month.preview["totals"]["crm_enquiries"]
    assert "matched" in month.preview["totals"]


def test_customer_name_details_return_that_customer():
    context = _context()
    for session, question in (
        ("name-1", "Analyze the Historical Co details"),
        ("name-2", "Analyze the Historical Co transaction details"),
        ("name-3", "Analyze the customer Historical Co transaction details"),
    ):
        result = context.orchestrator.handle(session, question)
        assert result.response_type == "table"
        assert result.preview is not None
        text = " ".join(" ".join(row) for row in result.preview["rows"]).lower()
        assert "historical" in text or "inv-old-1" in text
        assert "what should i compare" not in result.answer.lower()
        assert "outside that" not in result.answer.lower()


def test_arabic_language_replies():
    context = _context()
    greeting = context.orchestrator.handle("ar-1", "مرحبا", language="ar")
    assert greeting.response_type == "greeting"
    assert greeting.answer == t("greeting", "ar")

    outside = context.orchestrator.handle("ar-2", "ما الطقس في باريس؟", language="ar")
    assert outside.response_type == "out_of_scope"
    assert outside.answer == t("out_of_scope", "ar")

    clarify = context.orchestrator.handle(
        "ar-3",
        "أنشئ تقرير مطابقة CRM-ERP لتاريخ محدد.",
        language="ar",
    )
    assert clarify.response_type == "clarification"
    assert clarify.answer == t("clarify_date", "ar")

    report = context.orchestrator.handle("ar-4", WELCOME_YESTERDAY_AR, language="ar")
    assert report.response_type == "reconciliation"
    assert "المطابقة" in report.answer or "لم يُعثر" in report.answer

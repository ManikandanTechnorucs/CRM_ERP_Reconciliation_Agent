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
    assert workbook.sheetnames == ["Summary", "Exceptions", "Cross-Date", "Duplicates", "Run Info"]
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
    second = context.orchestrator.handle(
        "session-1",
        "Yesterday's reconciliation report is ready. Would you like to preview it?",
    )
    assert second.source == "blob"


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

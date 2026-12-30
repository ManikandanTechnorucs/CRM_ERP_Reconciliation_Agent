"""Preview and workbook remarks name each issue once and stay blank when there is none."""

from datetime import date
from decimal import Decimal
from io import BytesIO

from openpyxl import load_workbook

from services.reconciliation.engine import reconcile_date
from services.reconciliation.models import Contribution
from services.reporting.service import line_preview, summary_preview
from services.reports.excel_report import build_workbook
from services.reports.summary import build_summary
from tests.factories import make_record

DAY = date(2026, 11, 15)
TOLERANCE = Decimal("0.01")


def _reconcile(crm, erp):
    return reconcile_date(crm, erp, DAY, past_days=1, future_days=2, tolerance=TOLERANCE)


def test_preview_blanks_clean_remarks_and_keeps_issues():
    clean = _reconcile(
        [make_record("crm", DAY, "INV-1")],
        [make_record("erp", DAY, "INV-1")],
    )
    mismatch = _reconcile(
        [make_record("crm", DAY, "INV-3", total="210.00", unit_price="200.00", channel="Bank")],
        [make_record("erp", DAY, "INV-3", total="190.00", unit_price="180.00", channel="Bank")],
    )
    lines = clean.lines + mismatch.lines
    summary = build_summary(lines)
    preview = summary_preview(summary, lines)
    assert preview["totals"]["matched"] == "1"
    assert preview["totals"]["mismatched"] == "1"
    assert preview["totals"]["amount_differs"] == "1"
    assert preview["totals"]["crm_enquiries"] != ""
    remarks = [row[-1] for row in preview["rows"]]

    assert preview["truncated"] is False
    assert "" in remarks
    assert any(remark == "Unit Price and Total Price differ" for remark in remarks)
    assert "Matched" not in remarks
    assert "Subtotal" not in remarks
    assert "Grand total" not in remarks
    assert any(line.remark == "Unit Price and Total Price differ" for line in summary.lines)
    assert summary.grand is not None and summary.grand.remark == ""
    assert clean.lines[0].remark == ""
    matched = next(line for line in summary.lines if line.kind == "channel" and line.description == "Dubai - Web")
    assert matched.remark == ""
    assert matched.date_label == "15/Nov/2026"
    assert matched.as_row()[7] == "-"
    assert matched.as_row()[8] == "-"

    content = build_workbook(summary, lines, subtitle="Preview check", run_info=[("Report dates", "15/11/2026")])
    workbook = load_workbook(BytesIO(content))
    sheet = workbook["Summary"]
    merges = {str(item) for item in sheet.merged_cells.ranges}
    assert {"D3:E3", "F3:G3", "H3:I3"} <= merges
    excel_remarks = [row[9] for row in sheet.iter_rows(min_row=5, values_only=True)]
    assert "" in excel_remarks or None in excel_remarks
    assert "Matched" not in excel_remarks
    assert "Subtotal" not in excel_remarks
    assert "Grand total" not in excel_remarks
    assert "Unit Price and Total Price differ" in excel_remarks
    assert sheet["H5"].value == "-"

    detail = line_preview(lines, "Field comparison")
    assert detail["truncated"] is False
    assert len(detail["rows"]) == len(lines)
    assert detail["rows"][0][-1] == ""
    assert detail["rows"][1][-1] == "Unit Price and Total Price differ"
    assert lines[0].remark == ""


def test_line_preview_returns_every_row():
    lines = [
        Contribution(
            status="same_day_match" if index % 2 == 0 else "missing_in_erp",
            invoice_number=f"INV-{index}",
            group_date=DAY,
            description_key="credit report",
            description="Credit Report",
            channel_key="web",
            channel="Web",
            crm_count=1,
            crm_amount=Decimal("10.00"),
            erp_count=1 if index % 2 == 0 else 0,
            erp_amount=Decimal("10.00") if index % 2 == 0 else Decimal("0.00"),
            remark="Matched" if index % 2 == 0 else "Missing in ERP",
            crm_date=DAY,
            erp_date=DAY if index % 2 == 0 else None,
        )
        for index in range(60)
    ]
    preview = line_preview(lines, "All lines")
    assert preview["truncated"] is False
    assert len(preview["rows"]) == 60
    assert preview["rows"][0][-1] == ""
    assert preview["rows"][1][-1] == "Missing in ERP"
    assert lines[0].remark == "Matched"


def test_summary_splits_each_channel_by_location():
    result = _reconcile(
        [
            make_record("crm", DAY, "INV-1", location="Dubai", total="10.00"),
            make_record("crm", DAY, "INV-2", location="Abu Dhabi", total="20.00"),
            make_record("crm", DAY, "INV-3", location="Dubai", total="30.00"),
        ],
        [
            make_record("erp", DAY, "INV-1", location="Dubai", total="10.00"),
            make_record("erp", DAY, "INV-2", location="Sharjah", total="20.00"),
            make_record("erp", DAY, "INV-4", location="Ajman", total="40.00"),
        ],
    )
    summary = build_summary(result.lines)
    channels = [(line.description, line.crm_count, line.erp_count) for line in summary.lines if line.kind == "channel"]
    # A matched pair uses the CRM location. An ERP-only row uses its own.
    assert channels == [("Abu Dhabi - Web", 1, 1), ("Ajman - Web", 0, 1), ("Dubai - Web", 2, 1)]
    assert {line.channel for line in summary.lines if line.kind == "detail"} == {"Abu Dhabi - Web", "Ajman - Web", "Dubai - Web"}
    assert summary.grand is not None
    assert (summary.grand.crm_count, summary.grand.erp_count) == (3, 3)
    assert summary.grand.crm_amount == Decimal("60.00")


def test_summary_remark_names_a_shared_field_once():
    lines = []
    for index in range(5):
        result = _reconcile(
            [make_record("crm", DAY, f"INV-{index}", channel="Web", superapp=f"SAP-{index}")],
            [make_record("erp", DAY, f"INV-{index}", channel="App", superapp="")],
        )
        lines.extend(result.lines)
    summary = build_summary(lines)
    detail = [line for line in summary.lines if line.kind == "detail"]
    channel = next(line for line in summary.lines if line.kind == "channel")
    assert len(detail) == 1
    assert detail[0].remark == "Channel differs"
    assert channel.remark == detail[0].remark
    assert "SuperApp Payment Number" not in detail[0].remark
    assert "SAP-" not in detail[0].remark
    assert lines[0].differences
    assert "differs (CRM:" in lines[0].differences[0]

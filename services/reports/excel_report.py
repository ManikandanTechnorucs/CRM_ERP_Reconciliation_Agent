"""Excel workbook for the default reconciliation report."""

from __future__ import annotations

from datetime import datetime
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from services.calendar_utils import format_business_date
from services.reconciliation.models import Contribution
from services.reports.summary import SUMMARY_HEADERS, SummaryReport, format_money

TITLE = "Reconciliation Summary – CRM vs ERP"
HEADER_FILL = PatternFill("solid", fgColor="0F2744")
HEADER_FONT = Font(color="FFFFFF", bold=True, name="Calibri", size=11)
SUMMARY_HEADER_FILL = PatternFill("solid", fgColor="BDD7EE")
SUMMARY_HEADER_FONT = Font(color="1F4E79", bold=True, name="Calibri", size=11)
TITLE_FONT = Font(color="0F2744", bold=True, name="Calibri", size=16)
ZEBRA_FILL = PatternFill("solid", fgColor="F7F9FB")
CRM_ERP_FILL = PatternFill("solid", fgColor="E2EFDA")
VARIANCE_FILL = PatternFill("solid", fgColor="E6B0AA")
CHANNEL_FONT = Font(name="Calibri", size=11, bold=True, color="2E75B6")
BOLD_FONT = Font(name="Calibri", size=11, bold=True, color="1F4E79")
DETAIL_FONT = Font(name="Calibri", size=11, color="1F4E79")
THIN = Border(
    left=Side(style="thin", color="D0D7DE"),
    right=Side(style="thin", color="D0D7DE"),
    top=Side(style="thin", color="D0D7DE"),
    bottom=Side(style="thin", color="D0D7DE"),
)
COUNT_FORMAT = "#,##0"
MONEY_FORMAT = "#,##0.00"


def _apply_header(worksheet: Worksheet, headers: tuple[str, ...] | list[str], row: int) -> None:
    for index, header in enumerate(headers, start=1):
        cell = worksheet.cell(row, index, header)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        cell.border = THIN
    worksheet.auto_filter.ref = f"A{row}:{get_column_letter(len(headers))}{row}"
    worksheet.freeze_panes = f"A{row + 1}"
    worksheet.row_dimensions[row].height = 32
    worksheet.auto_filter.ref = f"A{row}:{get_column_letter(len(headers))}{max(row, worksheet.max_row)}"


def _fit_columns(worksheet: Worksheet, widths: list[int]) -> None:
    for index, width in enumerate(widths, start=1):
        worksheet.column_dimensions[get_column_letter(index)].width = width


def _summary_header_cell(worksheet: Worksheet, row: int, column: int, value: str) -> None:
    cell = worksheet.cell(row, column, value)
    cell.fill = SUMMARY_HEADER_FILL
    cell.font = SUMMARY_HEADER_FONT
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    cell.border = THIN


def _write_summary_header(worksheet: Worksheet) -> None:
    """Two header rows: CRM, ERP, and Variance each span their count and amount columns."""
    for row in (3, 4):
        for column in range(1, 11):
            _summary_header_cell(worksheet, row, column, "")
    for column, label in enumerate(("Date", "Description", "Channel"), start=1):
        worksheet.cell(3, column, label)
    groups = (
        (4, "CRM", ("No. of Enquiries (A)", "Amount (AED) (B)")),
        (6, "ERP", ("No. of Enquiries (C)", "Amount (AED) (D)")),
        (8, "Variance", ("No. of Enquiries (E = A-C)", "Amount (AED) (F = B-D)")),
    )
    for start, title, children in groups:
        worksheet.cell(3, start, title)
        for offset, child in enumerate(children):
            worksheet.cell(4, start + offset, child)
    worksheet.cell(3, 10, "Remarks")
    for column in (1, 2, 3, 10):
        worksheet.merge_cells(start_row=3, start_column=column, end_row=4, end_column=column)
    for start in (4, 6, 8):
        worksheet.merge_cells(start_row=3, start_column=start, end_row=3, end_column=start + 1)
    worksheet.row_dimensions[3].height = 22
    worksheet.row_dimensions[4].height = 32
    worksheet.freeze_panes = "A5"


def _variance_count(value: int) -> int | str:
    return "-" if value == 0 else value


def _variance_amount(value: float) -> float | str:
    return "-" if value == 0 else value


def _write_summary_row(
    worksheet: Worksheet,
    row_index: int,
    values: list[object],
    *,
    font: Font,
    outline_level: int = 0,
    hidden: bool = False,
) -> None:
    for column, value in enumerate(values, start=1):
        cell = worksheet.cell(row_index, column, value)
        cell.border = THIN
        cell.font = font
        cell.alignment = Alignment(vertical="center", wrap_text=(column == 10))
        if isinstance(value, float):
            cell.number_format = MONEY_FORMAT
        elif isinstance(value, int) and column in {4, 6, 8}:
            cell.number_format = COUNT_FORMAT
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value != 0:
            if column in {4, 5, 6, 7}:
                cell.fill = CRM_ERP_FILL
            elif column in {8, 9}:
                cell.fill = VARIANCE_FILL
    dim = worksheet.row_dimensions[row_index]
    dim.height = 18
    if outline_level:
        dim.outlineLevel = outline_level
    if hidden:
        dim.hidden = True


def _write_summary(worksheet: Worksheet, summary: SummaryReport, subtitle: str) -> None:
    worksheet.sheet_properties.tabColor = "0F2744"
    worksheet.sheet_properties.outlinePr.summaryBelow = False
    worksheet.sheet_view.showOutlineSymbols = True
    worksheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(SUMMARY_HEADERS))
    title_cell = worksheet.cell(1, 1, TITLE)
    title_cell.font = TITLE_FONT
    worksheet.row_dimensions[1].height = 24
    worksheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(SUMMARY_HEADERS))
    worksheet.cell(2, 1, subtitle).font = Font(name="Calibri", size=10, color="526072")
    _write_summary_header(worksheet)

    row_index = 5
    for line in summary.lines:
        values: list[object] = [
            line.date_label,
            line.description,
            line.channel,
            line.crm_count,
            float(line.crm_amount),
            line.erp_count,
            float(line.erp_amount),
            _variance_count(line.enquiry_variance),
            _variance_amount(float(line.amount_variance)),
            line.remark,
        ]
        if line.kind == "detail":
            _write_summary_row(worksheet, row_index, values, font=DETAIL_FONT, outline_level=1, hidden=True)
        else:
            _write_summary_row(worksheet, row_index, values, font=BOLD_FONT)
            if line.kind == "channel":
                worksheet.cell(row_index, 2).font = CHANNEL_FONT
        row_index += 1

    last_row = max(4, row_index - 1)
    worksheet.auto_filter.ref = f"A4:{get_column_letter(len(SUMMARY_HEADERS))}{last_row}"
    _fit_columns(worksheet, [16, 32, 22, 18, 16, 18, 16, 24, 22, 42])
    worksheet.page_setup.orientation = "landscape"
    worksheet.page_setup.fitToPage = True
    worksheet.page_setup.fitToWidth = 1
    worksheet.page_setup.fitToHeight = 0
    worksheet.sheet_view.showGridLines = False
    worksheet.oddHeader.left.text = TITLE


def _write_table(worksheet: Worksheet, headers: list[str], rows: list[list[object]], widths: list[int], tab_color: str) -> None:
    worksheet.sheet_properties.tabColor = tab_color
    _apply_header(worksheet, headers, 1)
    for row_index, row in enumerate(rows, start=2):
        for column, value in enumerate(row, start=1):
            cell = worksheet.cell(row_index, column, value)
            cell.border = THIN
            cell.font = Font(name="Calibri", size=11)
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            if isinstance(value, float):
                cell.number_format = MONEY_FORMAT
            if (row_index % 2) == 0:
                cell.fill = ZEBRA_FILL
        worksheet.row_dimensions[row_index].height = 30
    last_row = max(1, 1 + len(rows))
    worksheet.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{last_row}"
    _fit_columns(worksheet, widths)
    worksheet.freeze_panes = "A2"
    worksheet.sheet_view.showGridLines = False


def _write_ranking(worksheet: Worksheet, ranking: dict) -> None:
    title = str(ranking.get("title") or "Ranking")
    headers = [str(column) for column in ranking.get("columns") or []]
    rows = [[str(cell) for cell in row] for row in ranking.get("rows") or []]
    worksheet.sheet_properties.tabColor = "1F7A4D"
    worksheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max(1, len(headers)))
    worksheet.cell(1, 1, title).font = TITLE_FONT
    worksheet.row_dimensions[1].height = 24
    _apply_header(worksheet, headers or ["Ranking"], 2)
    for row_index, row in enumerate(rows, start=3):
        for column, value in enumerate(row, start=1):
            cell = worksheet.cell(row_index, column, value)
            cell.border = THIN
            cell.font = Font(name="Calibri", size=11)
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            if (row_index % 2) == 0:
                cell.fill = ZEBRA_FILL
        worksheet.row_dimensions[row_index].height = 22
    last_row = max(2, 2 + len(rows))
    worksheet.auto_filter.ref = f"A2:{get_column_letter(max(1, len(headers)))}{last_row}"
    _fit_columns(worksheet, [28, 18, 18, 16, 16, 14][: max(1, len(headers))] or [28])
    worksheet.freeze_panes = "A3"
    worksheet.sheet_view.showGridLines = False


def build_workbook(
    summary: SummaryReport,
    contributions: list[Contribution],
    *,
    subtitle: str,
    run_info: list[tuple[str, str]],
    ranking: dict | None = None,
) -> bytes:
    """Create the summary workbook plus exception, cross-date, duplicate, and run sheets."""
    workbook = Workbook()
    if ranking:
        ranking_sheet = workbook.active
        ranking_sheet.title = "Ranking"
        _write_ranking(ranking_sheet, ranking)
        summary_sheet = workbook.create_sheet("Summary")
    else:
        summary_sheet = workbook.active
        summary_sheet.title = "Summary"
    info_map = dict(run_info)
    loaded_parts = [
        f"{label}: {info_map[label]}"
        for label in ("CRM rows loaded", "ERP rows loaded")
        if label in info_map and str(info_map[label]).strip()
    ]
    summary_subtitle = " | ".join([subtitle, *loaded_parts]) if loaded_parts else subtitle
    _write_summary(summary_sheet, summary, summary_subtitle)

    exception_headers = [
        "Invoice",
        "Status",
        "CRM Date",
        "ERP Date",
        "Day Delta",
        "Description",
        "Channel",
        "CRM Amount",
        "ERP Amount",
        "Amount Difference",
        "Remark",
    ]
    exception_rows: list[list[object]] = []
    cross_rows: list[list[object]] = []
    duplicate_rows: list[list[object]] = []
    for line in contributions:
        base = [
            line.invoice_number,
            line.status,
            format_business_date(line.crm_date),
            format_business_date(line.erp_date),
            "" if line.day_delta is None else line.day_delta,
            line.description,
            line.channel,
            float(line.crm_amount),
            float(line.erp_amount),
            float(line.amount_variance),
            line.remark,
        ]
        if line.status != "same_day_match":
            exception_rows.append(base)
        if line.day_delta not in (None, 0) and line.status in {"cross_date_match", "field_mismatch"}:
            cross_rows.append(base)
        if line.status == "duplicate":
            duplicate_rows.append(base)

    exceptions = workbook.create_sheet("Exceptions")
    _write_table(exceptions, exception_headers, exception_rows, [18, 20, 14, 14, 12, 24, 16, 16, 16, 20, 64], "9B2C2C")
    cross = workbook.create_sheet("Cross-Date")
    _write_table(cross, exception_headers, cross_rows, [18, 20, 14, 14, 12, 24, 16, 16, 16, 20, 64], "B7791F")
    duplicates = workbook.create_sheet("Duplicates")
    _write_table(duplicates, exception_headers, duplicate_rows, [18, 20, 14, 14, 12, 24, 16, 16, 16, 20, 64], "6C3483")

    info = workbook.create_sheet("Run Info")
    info.sheet_properties.tabColor = "1F7A4D"
    info["A1"] = "Run information"
    info["A1"].font = TITLE_FONT
    info["A3"] = "Item"
    info["B3"] = "Value"
    _apply_header(info, ["Item", "Value"], 3)
    for index, (label, value) in enumerate(run_info, start=4):
        info.cell(index, 1, label).font = Font(name="Calibri", bold=True)
        info.cell(index, 2, value).font = Font(name="Calibri")
        info.cell(index, 1).border = THIN
        info.cell(index, 2).border = THIN
    info.column_dimensions["A"].width = 36
    info.column_dimensions["B"].width = 88
    info.sheet_view.showGridLines = False

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def workbook_subtitle(*, source: str, timezone_name: str, generated_at: datetime, date_label: str) -> str:
    generated = generated_at.strftime("%d/%m/%Y %H:%M")
    del source, timezone_name
    return f"{date_label} | Generated: {generated}"


def contribution_amount_note(line: Contribution) -> str:
    return f"CRM {format_money(line.crm_amount)} / ERP {format_money(line.erp_amount)}"

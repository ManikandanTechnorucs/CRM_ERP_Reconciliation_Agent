"""Excel workbook for the default reconciliation report."""

from __future__ import annotations

import re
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
# Raise this when the workbook layout changes, so stored daily reports are rebuilt instead of reused.
WORKBOOK_LAYOUT = 4
# SAAL standard palette (matches frontend/tailwind.config.js)
# ink: #090909 | bureau: #FFCF23 | spark: #F0B214 | sun: #FBEEA8 | mist: #F1F0EA | line: #DAD7C8
HEADER_FILL = PatternFill("solid", fgColor="090909")
HEADER_FONT = Font(color="FFFFFF", bold=True, name="Calibri", size=11)
SUMMARY_HEADER_FILL = PatternFill("solid", fgColor="FFCF23")
SUMMARY_HEADER_FONT = Font(color="090909", bold=True, name="Calibri", size=11)
TITLE_FONT = Font(color="090909", bold=True, name="Calibri", size=16)
ZEBRA_FILL = PatternFill("solid", fgColor="F1F0EA")
CRM_ERP_FILL = PatternFill("solid", fgColor="E2EFDA")
VARIANCE_FILL = PatternFill("solid", fgColor="E6B0AA")
CHANNEL_FONT = Font(name="Calibri", size=11, bold=True, color="090909")
BOLD_FONT = Font(name="Calibri", size=11, bold=True, color="090909")
DETAIL_FONT = Font(name="Calibri", size=11, color="2B2A26")
THIN = Border(
    left=Side(style="thin", color="DAD7C8"),
    right=Side(style="thin", color="DAD7C8"),
    top=Side(style="thin", color="DAD7C8"),
    bottom=Side(style="thin", color="DAD7C8"),
)
COUNT_FORMAT = "#,##0"
MONEY_FORMAT = "#,##0.00"


_NUMBER = re.compile(r"[+-]?\d{1,3}(?:,\d{3})*(?:\.\d{2})?")


def _put(worksheet: Worksheet, row: int, column: int, value: object):
    """Write a value. Source text that starts like a formula stays text."""
    cell = worksheet.cell(row, column, value)
    if isinstance(value, str) and value[:1] in {"=", "+", "-", "@"} and value != "-":
        cell.value = value
        cell.data_type = "s"
        cell.quotePrefix = True
    return cell


def _as_number(value: object) -> object:
    """Preview text such as 1,234.00 becomes a number that Excel can sum."""
    text = str(value)
    if not _NUMBER.fullmatch(text):
        return text
    plain = text.replace(",", "")
    return float(plain) if "." in plain else int(plain)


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
        cell = _put(worksheet, row_index, column, value)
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
    worksheet.sheet_properties.tabColor = "FFCF23"
    worksheet.sheet_properties.outlinePr.summaryBelow = False
    worksheet.sheet_view.showOutlineSymbols = True
    worksheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(SUMMARY_HEADERS))
    banner_fill = PatternFill("solid", fgColor="090909")
    title_cell = worksheet.cell(1, 1, TITLE)
    title_cell.font = Font(color="FFCF23", bold=True, name="Calibri", size=16)
    title_cell.fill = banner_fill
    title_cell.alignment = Alignment(vertical="center", horizontal="left")
    for column in range(1, len(SUMMARY_HEADERS) + 1):
        worksheet.cell(1, column).fill = banner_fill
    worksheet.row_dimensions[1].height = 28
    worksheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(SUMMARY_HEADERS))
    subtitle_cell = worksheet.cell(2, 1, subtitle)
    subtitle_cell.font = Font(name="Calibri", size=10, color="FFCF23")
    subtitle_cell.fill = banner_fill
    subtitle_cell.alignment = Alignment(vertical="center", horizontal="left")
    for column in range(1, len(SUMMARY_HEADERS) + 1):
        worksheet.cell(2, column).fill = banner_fill
    worksheet.row_dimensions[2].height = 20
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
    _fit_columns(worksheet, [16, 38, 36, 18, 16, 18, 16, 24, 22, 42])
    worksheet.page_setup.orientation = "landscape"
    worksheet.page_setup.fitToPage = True
    worksheet.page_setup.fitToWidth = 1
    worksheet.page_setup.fitToHeight = 0
    worksheet.sheet_view.showGridLines = False
    worksheet.oddHeader.left.text = TITLE


def _write_question_table(worksheet: Worksheet, table: dict, subtitle: str) -> None:
    """The question's own sheet. Rows under a group open and close with + / -."""
    headers = [str(column) for column in table.get("columns") or []] or ["Results"]
    children = table.get("children") or []
    worksheet.sheet_properties.tabColor = "090909"
    worksheet.sheet_properties.outlinePr.summaryBelow = False
    worksheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
    title = _put(worksheet, 1, 1, f"{table.get('title') or 'Results'} | {subtitle}")
    title.font = Font(color="FFCF23", bold=True, name="Calibri", size=14)
    for column in range(1, len(headers) + 1):
        worksheet.cell(1, column).fill = HEADER_FILL
    worksheet.row_dimensions[1].height = 26
    _apply_header(worksheet, headers, 2)
    highlighted = {index for index, name in enumerate(headers, start=1) if "difference" in name.casefold() or name == "Change"}
    widths = [max(14, len(name) + 4) for name in headers]
    row_index = 3

    def write(row: list[object], *, child: bool, bold: bool) -> None:
        nonlocal row_index
        for column, value in enumerate(row, start=1):
            shown = str(value) if column == 1 else _as_number(value)
            cell = _put(worksheet, row_index, column, shown)
            cell.border = THIN
            cell.font = BOLD_FONT if bold else DETAIL_FONT
            cell.alignment = Alignment(vertical="center", wrap_text=True, indent=1 if child and column == 1 else 0)
            if isinstance(shown, float):
                cell.number_format = MONEY_FORMAT
            elif isinstance(shown, int):
                cell.number_format = COUNT_FORMAT
            if isinstance(shown, (int, float)) and str(value).startswith("+"):
                cell.number_format = f"+{cell.number_format}"
            if column in highlighted and isinstance(shown, (int, float)) and shown:
                cell.fill = VARIANCE_FILL
            elif row_index % 2 == 0 and not child:
                cell.fill = ZEBRA_FILL
            widths[column - 1] = min(48, max(widths[column - 1], len(str(value)) + 3))
        dimension = worksheet.row_dimensions[row_index]
        dimension.height = 20
        if child:
            dimension.outlineLevel = 1
            dimension.hidden = True
        row_index += 1

    for index, row in enumerate(table.get("rows") or []):
        nested = children[index] if index < len(children) else []
        write(list(row), child=False, bold=bool(children))
        for item in nested:
            write([str(item[0]).strip(), *item[1:]], child=True, bold=False)
    worksheet.auto_filter.ref = f"A2:{get_column_letter(len(headers))}{max(2, row_index - 1)}"
    _fit_columns(worksheet, widths)
    worksheet.freeze_panes = "A3"
    worksheet.sheet_view.showGridLines = False


def _person(line: Contribution, people: dict[str, tuple[str, str]]) -> tuple[str, str]:
    for record_id in (line.crm_record_id, line.erp_record_id):
        if record_id and record_id in people:
            return people[record_id]
    return "", ""


_ISSUE_LABELS: dict[str, str] = {
    "missing_in_erp": "Missing in ERP",
    "missing_in_crm": "Missing in CRM",
    "duplicate": "Duplicate",
    "cross_date_match": "Cross-Date",
    "field_mismatch": "Field Mismatch",
    "no_invoice": "No Invoice Number",
}


def _issue_label(line: Contribution) -> str:
    if line.status == "field_mismatch" and line.day_delta not in (None, 0):
        return "Cross-Date / Field Mismatch"
    if line.status == "field_mismatch" and line.amount_variance:
        return "Amount Difference"
    return _ISSUE_LABELS.get(line.status, line.status.replace("_", " ").title())


def _issue_detail(line: Contribution) -> str:
    if line.differences:
        parts = list(line.differences)
        if line.day_delta not in (None, 0) and not any("cross-date" in part.casefold() for part in parts):
            sign = "+" if line.day_delta > 0 else ""
            unit = "day" if abs(line.day_delta) == 1 else "days"
            parts.append(f"Cross-date ({sign}{line.day_delta} {unit})")
        return "; ".join(parts)
    return line.remark


def _with_postings(line: Contribution, postings: dict[str, str]) -> str:
    details = postings.get(line.crm_record_id or "") or postings.get(line.erp_record_id or "")
    return f"{_issue_detail(line)}. {details}" if details and line.status == "duplicate" else _issue_detail(line)


def _write_variance_sheet(
    worksheet: Worksheet,
    headers: list[str],
    rows: list[list[object]],
    widths: list[int],
    expand: bool = False,
) -> None:
    """Write one unified Variance table grouped by Issue with collapsible + / - rows."""
    worksheet.sheet_properties.tabColor = "F0B214"
    worksheet.sheet_properties.outlinePr.summaryBelow = False
    worksheet.sheet_view.showOutlineSymbols = True
    _apply_header(worksheet, headers, 1)

    grouped_issues: dict[str, list[list[object]]] = {}
    for row in rows:
        issue_name = str(row[1]) if len(row) > 1 else "Other"
        grouped_issues.setdefault(issue_name, []).append(row)

    group_fill = PatternFill("solid", fgColor="FBEEA8")
    row_index = 2
    for issue_name, issue_rows in grouped_issues.items():
        crm_total = round(sum(float(r[7]) for r in issue_rows if isinstance(r[7], (int, float))), 2)
        erp_total = round(sum(float(r[8]) for r in issue_rows if isinstance(r[8], (int, float))), 2)
        diff_total = round(sum(float(r[9]) for r in issue_rows if isinstance(r[9], (int, float))), 2)
        summary_row: list[object] = [
            "",
            f"{issue_name} ({len(issue_rows)})",
            "",
            "",
            "",
            "",
            "",
            crm_total,
            erp_total,
            diff_total,
            *[""] * (len(headers) - 10),
        ]
        for column, value in enumerate(summary_row, start=1):
            cell = worksheet.cell(row_index, column, value)
            cell.border = THIN
            cell.font = BOLD_FONT
            cell.fill = group_fill
            cell.alignment = Alignment(vertical="center")
            if isinstance(value, float):
                cell.number_format = MONEY_FORMAT
            if column == 10 and value != 0:
                cell.fill = VARIANCE_FILL
        worksheet.row_dimensions[row_index].height = 22
        row_index += 1

        for detail_offset, row in enumerate(issue_rows):
            for column, value in enumerate(row, start=1):
                cell = _put(worksheet, row_index, column, value)
                cell.border = THIN
                cell.font = Font(name="Calibri", size=11, color="2B2A26")
                cell.alignment = Alignment(vertical="center", wrap_text=True)
                if isinstance(value, float):
                    cell.number_format = MONEY_FORMAT
                if (detail_offset % 2) == 1:
                    cell.fill = ZEBRA_FILL
                if column == 10 and isinstance(value, (int, float)) and not isinstance(value, bool) and value != 0:
                    cell.fill = VARIANCE_FILL
            dim = worksheet.row_dimensions[row_index]
            dim.height = 44 if len(str(row[10])) > 110 else 28
            dim.outlineLevel = 1
            dim.hidden = not expand
            row_index += 1

    last_row = max(1, row_index - 1)
    worksheet.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{last_row}"
    _fit_columns(worksheet, widths)
    worksheet.freeze_panes = "A2"
    worksheet.sheet_view.showGridLines = False


def build_workbook(
    summary: SummaryReport,
    contributions: list[Contribution],
    *,
    subtitle: str,
    run_info: list[tuple[str, str]],
    table: dict | None = None,
    include_summary: bool = True,
    include_variance: bool = True,
    expand: bool = False,
    people: dict[str, tuple[str, str]] | None = None,
    postings: dict[str, str] | None = None,
) -> bytes:
    """Create the workbook for one question.

    `table` is the question's own sheet: a ranking, a grouped comparison, or a list. The Summary and
    Variance sheets are added when they help. `expand` opens the Variance groups. `people` maps a
    record id to its customer and application. `postings` describes each record of a duplicated invoice.
    """
    workbook = Workbook()
    workbook.remove(workbook.active)
    if table:
        _write_question_table(workbook.create_sheet(str(table.get("sheet") or "Results")), table, subtitle)
    info_map = dict(run_info)
    loaded_parts = [
        f"{label}: {info_map[label]}"
        for label in ("Data source", "Result rows")
        if label in info_map and str(info_map[label]).strip()
    ]
    summary_subtitle = " | ".join([subtitle, *loaded_parts]) if loaded_parts else subtitle
    if include_summary:
        _write_summary(workbook.create_sheet("Summary"), summary, summary_subtitle)

    variance_headers = [
        "Invoice",
        "Issue",
        "CRM Date",
        "ERP Date",
        "Day Delta",
        "Description",
        "Channel",
        "CRM Amount",
        "ERP Amount",
        "Amount Difference",
        "Issue Details",
        *(["Customer", "Application Id"] if people is not None else []),
    ]
    variance_items = sorted(
        (line for line in contributions if line.status != "same_day_match"),
        key=lambda line: (
            line.group_date,
            line.channel.casefold(),
            line.description.casefold(),
            _issue_label(line),
            line.invoice_number,
        ),
    )
    variance_rows: list[list[object]] = [
        [
            line.invoice_number,
            _issue_label(line),
            format_business_date(line.crm_date),
            format_business_date(line.erp_date),
            "" if line.day_delta is None else line.day_delta,
            line.description,
            line.channel,
            float(line.crm_amount),
            float(line.erp_amount),
            float(line.amount_variance),
            _with_postings(line, postings or {}),
            *(_person(line, people) if people is not None else ()),
        ]
        for line in variance_items
    ]

    if (include_variance and (variance_rows or include_summary)) or not workbook.sheetnames:
        _write_variance_sheet(
            workbook.create_sheet("Variance"),
            variance_headers,
            variance_rows,
            [22, 26, 14, 14, 12, 34, 20, 16, 16, 20, 60, 24, 20][: len(variance_headers)],
            expand=expand,
        )

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def workbook_subtitle(*, source: str, timezone_name: str, generated_at: datetime, date_label: str) -> str:
    generated = generated_at.strftime("%d/%m/%Y %H:%M")
    del source, timezone_name
    return f"{date_label} | Generated: {generated}"


def contribution_amount_note(line: Contribution) -> str:
    return f"CRM {format_money(line.crm_amount)} / ERP {format_money(line.erp_amount)}"

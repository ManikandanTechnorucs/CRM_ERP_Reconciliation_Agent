from datetime import date, datetime, timedelta

from scripts.load_mock_data import (
    direct_dated_csv,
    direct_source_file,
    format_cell,
    lake_extension,
    prepare_sources,
    render_parquet,
    shift_sources,
)
from services.datalake.reader import parse_file


def test_shift_aligns_latest_day_and_moves_related_dates():
    today = date(2026, 12, 17)
    crm = [
        {"Date": datetime(2026, 11, 1), "Invoice No.": "CRM-INV-2611000001", "Customer": "Aisha Khan"},
        {"Date": datetime(2026, 11, 30), "Invoice No.": "CRM-INV-2611009999"},
    ]
    erp = [
        {
            "CRM Invoice number": "CRM-INV-2611000001",
            "Invoice date": datetime(2026, 11, 1, 0, 0),
            "Created": datetime(2026, 11, 1, 0, 11, 22),
            "Period": "Nov-2026",
        },
        {
            "CRM Invoice number": "CRM-INV-2611009999",
            "Invoice date": datetime(2026, 11, 30),
            "Created": datetime(2026, 11, 30, 0, 14, 42),
            "Period": "Nov-2026",
        },
    ]

    offset, shifted_crm, shifted_erp = shift_sources(crm, erp, today)

    assert offset == timedelta(days=17)
    assert shifted_crm[0]["Date"] == date(2026, 11, 18)
    assert shifted_crm[0]["Invoice No."] == "CRM-INV-2611000001"
    assert shifted_crm[1]["Date"] == date(2026, 12, 17)
    assert shifted_erp[0]["Invoice date"] == date(2026, 11, 18)
    assert shifted_erp[0]["Created"] == datetime(2026, 11, 18, 0, 11, 22)
    assert shifted_erp[0]["Period"] == "Nov-2026"
    assert shifted_erp[0]["CRM Invoice number"] == "CRM-INV-2611000001"
    assert shifted_erp[1]["Invoice date"] == date(2026, 12, 17)
    assert shifted_erp[1]["Created"] == datetime(2026, 12, 17, 0, 14, 42)
    assert shifted_erp[1]["Period"] == "Dec-2026"
    assert crm[0]["Date"] == datetime(2026, 11, 1)
    assert erp[0]["Period"] == "Nov-2026"


def test_keep_dates_leaves_workbook_dates_unchanged():
    today = date(2026, 12, 28)
    crm = [
        {"Date": datetime(2026, 11, 1), "Invoice No.": "CRM-INV-2611000001"},
        {"Date": datetime(2026, 12, 31), "Invoice No.": "CRM-INV-2612009999"},
    ]
    erp = [
        {
            "CRM Invoice number": "CRM-INV-2611000001",
            "Invoice date": datetime(2026, 11, 1, 0, 0),
            "Created": datetime(2026, 11, 1, 0, 11, 22),
            "Period": "Nov-2026",
        },
        {
            "CRM Invoice number": "CRM-INV-2612009999",
            "Invoice date": datetime(2026, 12, 31),
            "Created": datetime(2026, 12, 31, 0, 14, 42),
            "Period": "Dec-2026",
        },
    ]

    offset, kept_crm, kept_erp = prepare_sources(crm, erp, today, keep_dates=True)

    assert offset == timedelta(0)
    assert kept_crm[0]["Date"] == datetime(2026, 11, 1)
    assert kept_crm[1]["Date"] == datetime(2026, 12, 31)
    assert kept_erp[0]["Invoice date"] == datetime(2026, 11, 1, 0, 0)
    assert kept_erp[0]["Created"] == datetime(2026, 11, 1, 0, 11, 22)
    assert kept_erp[0]["Period"] == "Nov-2026"
    assert kept_erp[1]["Invoice date"] == datetime(2026, 12, 31)
    assert kept_erp[1]["Created"] == datetime(2026, 12, 31, 0, 14, 42)
    assert kept_erp[1]["Period"] == "Dec-2026"
    assert crm[0]["Date"] == datetime(2026, 11, 1)
    kept_crm[0]["Date"] = date(2026, 1, 1)
    assert crm[0]["Date"] == datetime(2026, 11, 1)


def test_csv_dates_and_direct_file_names():
    assert format_cell(date(2026, 12, 17)) == "2026-12-17"
    assert format_cell(datetime(2026, 12, 17, 0, 11, 22)) == "2026-12-17T00:11:22"
    assert direct_dated_csv("crm", "crm/2026-12-17.csv")
    assert direct_dated_csv("erp", "erp/2026-11-18.csv")
    assert not direct_dated_csv("crm", "crm/archive/2026-12-17.csv")
    assert not direct_dated_csv("crm", "reports/2026-12-17.csv")
    assert not direct_dated_csv("crm", "crm/notes.csv")
    assert direct_source_file("crm", "crm/2026-12-17.csv")
    assert direct_source_file("crm", "crm/notes.csv")
    assert not direct_source_file("crm", "crm/archive/2026-12-17.csv")
    assert not direct_source_file("crm", "reports/latest/reconciliation-summary.xlsx")
    assert not direct_source_file("erp", "erp")


def test_parquet_round_trip_keeps_csv_string_cells():
    headers = ["Date", "Invoice No.", "Created", "Total Price"]
    rows = [
        {
            "Date": date(2026, 12, 17),
            "Invoice No.": "CRM-INV-2611000001",
            "Created": datetime(2026, 12, 17, 0, 11, 22),
            "Total Price": 105.5,
        },
        {
            "Date": date(2026, 12, 18),
            "Invoice No.": None,
            "Created": None,
            "Total Price": None,
        },
    ]

    parsed = parse_file(render_parquet(headers, rows), "parquet")

    assert lake_extension("parquet") == ".parquet"
    assert lake_extension("csv") == ".csv"
    assert parsed == [
        {
            "Date": "2026-12-17",
            "Invoice No.": "CRM-INV-2611000001",
            "Created": "2026-12-17T00:11:22",
            "Total Price": "105.5",
        },
        {
            "Date": "2026-12-18",
            "Invoice No.": "",
            "Created": "",
            "Total Price": "",
        },
    ]

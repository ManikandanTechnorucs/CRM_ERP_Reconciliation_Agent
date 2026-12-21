from datetime import date

from services.reporting.source import choose_data_source


def test_recent_dates_use_cosmos_and_older_dates_use_the_lake():
    today = date(2026, 12, 17)
    assert choose_data_source(date(2026, 12, 16), date(2026, 12, 16), today, 7) == "cosmos"
    assert choose_data_source(date(2026, 12, 11), date(2026, 12, 17), today, 7) == "cosmos"
    assert choose_data_source(date(2026, 12, 10), date(2026, 12, 16), today, 7) == "datalake"
    assert choose_data_source(date(2026, 11, 1), date(2026, 11, 30), today, 7) == "datalake"

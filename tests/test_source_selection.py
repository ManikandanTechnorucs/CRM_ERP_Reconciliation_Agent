from datetime import date

from config import Config
from services.reporting.source import choose_data_source, load_records


def test_recent_dates_use_cosmos_and_older_dates_use_the_lake():
    today = date(2026, 12, 17)
    assert choose_data_source(date(2026, 12, 16), date(2026, 12, 16), today, 7) == "cosmos"
    assert choose_data_source(date(2026, 12, 11), date(2026, 12, 17), today, 7) == "cosmos"
    assert choose_data_source(date(2026, 12, 10), date(2026, 12, 16), today, 7) == "datalake"
    assert choose_data_source(date(2026, 11, 1), date(2026, 11, 30), today, 7) == "datalake"


class _Lake:
    def __init__(self) -> None:
        self.calls: list[tuple[str, date, date]] = []

    def read_source(self, source: str, start: date, end: date):
        self.calls.append((source, start, end))
        return []


class _BrokenStore:
    def query(self, source: str, start: date, end: date):
        raise RuntimeError("cosmos unavailable")


def test_cosmos_read_failure_falls_back_to_the_lake():
    reader = _Lake()
    config = Config(retention_days=7, cross_date_past_days=1, cross_date_future_days=2)
    today = date(2026, 12, 17)
    _crm, _erp, source = load_records(reader, _BrokenStore(), config, date(2026, 12, 16), date(2026, 12, 16), today)
    assert source == "datalake"
    assert ("crm", date(2026, 12, 14), date(2026, 12, 17)) in reader.calls
    assert ("erp", date(2026, 12, 15), date(2026, 12, 18)) in reader.calls

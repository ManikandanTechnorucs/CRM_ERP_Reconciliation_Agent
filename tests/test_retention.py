from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from services.calendar_utils import business_today, retention_cutoff, scheduled_report_date
from services.cosmos.store import InMemoryTransactionStore
from services.reports.summary import build_summary
from services.reconciliation.models import Contribution
from services.sync.retention import run_retention
from tests.factories import make_record


def test_retention_boundary_uses_dubai_midnight():
    now = datetime(2026, 12, 16, 20, 30, tzinfo=timezone.utc)
    today = business_today("Asia/Dubai", now)
    assert today == date(2026, 12, 17)
    cutoff = retention_cutoff(today, 7)
    assert cutoff == date(2026, 12, 11)
    assert date(2026, 12, 10) < cutoff
    assert not date(2026, 12, 11) < cutoff
    assert scheduled_report_date(datetime(2026, 12, 17, 0, 5, tzinfo=timezone.utc), "Asia/Dubai") == date(2026, 12, 16)


def test_retention_deletes_only_cached_rows_older_than_the_window():
    store = InMemoryTransactionStore()
    today = date(2026, 12, 17)
    old = make_record("crm", date(2026, 12, 10), "OLD")
    kept = make_record("crm", date(2026, 12, 11), "KEEP")
    store.replace_window("crm", date(2026, 12, 10), today, [old, kept], layout="incremental")
    result = run_retention(store, today=today, retention_days=7)
    assert result.deleted == 1
    remaining = store.query("crm", date(2026, 1, 1), today)
    assert [record.invoice_number for record in remaining] == ["keep"]


def test_snapshot_sync_replaces_a_day_and_keeps_identical_rows():
    store = InMemoryTransactionStore()
    day = date(2026, 12, 16)
    first = make_record("crm", day, "INV-1", total="10.00")
    store.replace_window("crm", day, day, [first], layout="daily_snapshot")
    again = make_record("crm", day, "INV-1", total="10.00")
    written, deleted = store.replace_window("crm", day, day, [again], layout="daily_snapshot")
    assert written == 0
    assert deleted == 0
    changed = make_record("crm", day, "INV-2", total="12.00")
    written, deleted = store.replace_window("crm", day, day, [changed], layout="daily_snapshot")
    assert written == 1
    assert deleted == 1
    assert [record.invoice_number for record in store.query("crm", day, day)] == ["inv-2"]


def test_summary_variances_subtotals_and_grand_total():
    day = date(2026, 12, 16)
    lines = [
        Contribution(
            status="field_mismatch",
            invoice_number="a",
            group_date=day,
            description_key="credit report",
            description="Credit Report",
            channel_key="web",
            channel="Web",
            crm_count=2,
            crm_amount=Decimal("100.00"),
            erp_count=1,
            erp_amount=Decimal("80.00"),
            remark="Total Price differs",
        ),
        Contribution(
            status="same_day_match",
            invoice_number="b",
            group_date=day,
            description_key="score report",
            description="Score Report",
            channel_key="branch",
            channel="Branch",
            crm_count=1,
            crm_amount=Decimal("50.00"),
            erp_count=1,
            erp_amount=Decimal("50.00"),
            remark="Matched",
        ),
    ]
    summary = build_summary(lines)
    credit = next(line for line in summary.lines if line.kind == "detail" and line.description == "Credit Report")
    assert credit.channel == "Web"
    assert credit.date_label == ""
    assert credit.enquiry_variance == 1
    assert credit.amount_variance == Decimal("20.00")
    web = next(line for line in summary.lines if line.kind == "channel" and line.description == "Web")
    assert web.date_label == "16/Dec/2026"
    assert web.channel == ""
    assert web.crm_count == 2
    assert web.enquiry_variance == 1
    branch = next(line for line in summary.lines if line.kind == "channel" and line.description == "Branch")
    assert branch.remark == ""
    assert branch.crm_count == 1
    assert not any(line.kind == "subtotal" for line in summary.lines)
    assert summary.grand is not None
    assert summary.grand.description == "TOTAL"
    assert summary.grand.crm_count == 3
    assert summary.grand.erp_count == 2
    assert summary.grand.crm_amount == Decimal("150.00")
    assert summary.grand.erp_amount == Decimal("130.00")


def test_lock_blocks_a_second_acquire_until_release():
    store = InMemoryTransactionStore()
    assert store.try_acquire_lock("sync", 30) is True
    assert store.try_acquire_lock("sync", 30) is False
    store.release_lock("sync")
    assert store.try_acquire_lock("sync", 30) is True

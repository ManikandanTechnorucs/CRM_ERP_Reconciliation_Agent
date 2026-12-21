from datetime import date, timedelta
from decimal import Decimal

from services.reconciliation.engine import reconcile_date
from tests.factories import make_record

DAY = date(2026, 11, 15)


def _run(crm, erp, report_date=DAY, past=1, future=2):
    return reconcile_date(
        crm,
        erp,
        report_date,
        past_days=past,
        future_days=future,
        tolerance=Decimal("0.01"),
    )


def test_future_erp_is_a_cross_date_match():
    result = _run(
        [make_record("crm", DAY, "INV-6")],
        [make_record("erp", DAY + timedelta(days=2), "INV-6")],
    )
    line = result.lines[0]
    assert line.status == "cross_date_match"
    assert line.day_delta == 2
    assert line.remark == "Cross-date (+2 days)"
    assert line.erp_count == 1


def test_previous_erp_is_a_cross_date_match():
    result = _run(
        [make_record("crm", DAY, "INV-7")],
        [make_record("erp", DAY - timedelta(days=1), "INV-7")],
    )
    line = result.lines[0]
    assert line.status == "cross_date_match"
    assert line.day_delta == -1
    assert line.remark == "Cross-date (-1 day)"


def test_outside_the_window_is_missing_in_erp():
    result = _run(
        [make_record("crm", DAY, "INV-2")],
        [make_record("erp", DAY + timedelta(days=5), "INV-2")],
        future=2,
    )
    assert result.lines[0].status == "missing_in_erp"
    assert "Missing in ERP" in result.lines[0].remark


def test_erp_explained_by_another_crm_day_is_not_repeated():
    crm_day = DAY
    erp_day = DAY + timedelta(days=1)
    crm = [make_record("crm", crm_day, "INV-6")]
    erp = [make_record("erp", erp_day, "INV-6")]
    later = _run(crm, erp, report_date=erp_day)
    assert later.lines == []

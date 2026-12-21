from datetime import date
from decimal import Decimal

from services.reconciliation.engine import reconcile_date
from tests.factories import make_record

DAY = date(2026, 11, 15)
TOLERANCE = Decimal("0.01")


def _run(crm, erp, report_date=DAY, past=1, future=2):
    return reconcile_date(
        crm,
        erp,
        report_date,
        past_days=past,
        future_days=future,
        tolerance=TOLERANCE,
    )


def test_invoice_match_and_equal_amounts_do_not_match():
    crm = [
        make_record("crm", DAY, "A", total="50.00"),
        make_record("crm", DAY, "B", total="50.00"),
    ]
    erp = [make_record("erp", DAY, "C", total="50.00")]
    result = _run(crm, erp)
    assert [line for line in result.lines if line.crm_record_id and line.erp_record_id] == []
    statuses = {line.status for line in result.lines}
    assert "missing_in_erp" in statuses
    assert "missing_in_crm" in statuses


def test_same_day_field_match():
    result = _run(
        [make_record("crm", DAY, "INV-1", customer="  abc ")],
        [make_record("erp", DAY, "inv-1", customer="ABC")],
    )
    assert len(result.lines) == 1
    assert result.lines[0].status == "same_day_match"
    assert result.lines[0].remark == ""
    assert result.lines[0].erp_count == 1
    assert result.lines[0].crm_count == 1


def test_superapp_payment_number_is_not_a_mismatch():
    blank = _run(
        [make_record("crm", DAY, "INV-BLANK", superapp="")],
        [make_record("erp", DAY, "INV-BLANK", superapp="SAP-1")],
    )
    changed = _run(
        [make_record("crm", DAY, "INV-1010", superapp="SAP-1010")],
        [make_record("erp", DAY, "INV-1010", superapp="SAP-1010-ERP")],
    )
    for result in (blank, changed):
        line = result.lines[0]
        assert line.status == "same_day_match"
        assert line.differences == ()
        assert "SuperApp" not in line.remark


def test_field_mismatch_keeps_both_amounts():
    result = _run(
        [make_record("crm", DAY, "INV-3", total="210.00", unit_price="200.00")],
        [make_record("erp", DAY, "INV-3", total="190.00", unit_price="180.00")],
    )
    line = result.lines[0]
    assert line.status == "field_mismatch"
    assert line.remark == "Unit Price and Total Price differ"
    assert any("Total Price differs" in item for item in line.differences)
    assert line.crm_amount == Decimal("210.00")
    assert line.erp_amount == Decimal("190.00")
    assert line.amount_variance == Decimal("20.00")


def test_duplicates_are_not_paired():
    crm = [
        make_record("crm", DAY, "INV-5", payment_id="A"),
        make_record("crm", DAY, "INV-5", payment_id="B"),
    ]
    erp = [make_record("erp", DAY, "INV-5", payment_id="E")]
    result = _run(crm, erp)
    assert all(line.status == "duplicate" for line in result.lines)
    assert all(line.erp_record_id is None or line.crm_record_id is None for line in result.lines)
    assert sum(line.crm_count for line in result.lines) == 2
    assert sum(line.erp_count for line in result.lines) == 1
    assert {line.remark for line in result.lines} == {"Duplicate invoice in CRM (2 rows)"}


def test_amount_within_tolerance_matches():
    result = _run(
        [make_record("crm", DAY, "INV-9", total="10.00")],
        [make_record("erp", DAY, "INV-9", total="10.01")],
    )
    assert result.lines[0].status == "same_day_match"

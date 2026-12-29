"""Question understanding, answers, and workbooks on invented rows.

The questions are written for these rows. No question from the UAT Questions sheet is run.
"""

from datetime import date
from io import BytesIO

import pytest
from openpyxl import load_workbook

from services.ai.intent import merge_with_context, needs_date, parse_deterministic, plan_to_dict
from uat_fixture import AUGUST, make_context

TODAY = date(2026, 8, 12)
DAY = date(2026, 8, 11)


@pytest.fixture
def ask(monkeypatch):
    context = make_context(monkeypatch, AUGUST)

    def run(message: str, session: str = "s", language: str = "en"):
        return context.orchestrator.handle(session, message, language=language)

    run.context = context
    return run


def _book(ask, result):
    return load_workbook(BytesIO(ask.context.reports.get_xlsx(result.report_id)[0]))


def _parse(message: str, context: dict | None = None):
    return parse_deterministic(message, today=TODAY, day_first=True, pending=None, context=context)


@pytest.mark.parametrize(
    "written", ["11 Aug 2026", "11/08/2026", "11/8/26", "2026-08-11", "Aug 11th", "11th of August 2026", "August 11, 2026", "yesterday"]
)
def test_date_formats(written):
    intent = _parse(f"Reconciliation summary for {written}")
    assert (intent.date_from, intent.date_to, intent.question_kind) == (DAY, DAY, "summary")


@pytest.mark.parametrize(
    ("message", "kind"),
    [
        ("How many CRM transactions on 11 Aug 2026?", "count"),
        ("Total amounts for 11 Aug 2026", "amount"),
        ("How many matched on 11 Aug 2026?", "matched"),
        ("Break the differences on 11 Aug 2026 down by type", "by_type"),
        ("Which invoices are missing in ERP on 11 Aug 2026?", "missing_erp"),
        ("Which ERP entries are not in CRM on 11 Aug 2026?", "missing_crm"),
        ("Show invoices with a different amount on 11 Aug 2026", "amount_difference"),
        ("Duplicates on 11 Aug 2026", "duplicate"),
        ("Which ERP lines failed on 11 Aug 2026?", "excluded"),
        ("Which ERP lines have a blank channel on 11 Aug 2026?", "blank_channel"),
        ("CRM records without an invoice number on 11 Aug 2026", "no_invoice"),
        ("Compare by channel for 11 Aug 2026", "group"),
        ("Which channel has the biggest amount difference on 11 Aug 2026?", "rank"),
        ("Compare 10 Aug 2026 and 11 Aug 2026", "compare_days"),
        ("Status of INV-1013", "lookup"),
        ("Find application APP-1014", "application"),
    ],
)
def test_question_kinds(message, kind):
    assert _parse(message).question_kind == kind


def test_missing_date_is_asked_for_and_never_assumed(ask):
    assert needs_date(_parse("How many differences are there?"))
    first = ask("Which invoices are missing in ERP?")
    assert first.response_type == "clarification" and "date" in first.answer.lower()
    second = ask("11 Aug 2026")
    assert second.preview["question_kind"] == "missing_erp"


def test_impossible_and_unavailable_dates(ask):
    assert "31 Feb 2026 is not a valid date" in ask("Summary for 31 Feb 2026").answer
    assert "no CRM or ERP data for 1 May 2026" in ask("Summary for 1 May 2026").answer


def test_follow_ups_keep_the_question_and_replace_one_part(ask):
    ask("Which invoices are missing in ERP on 11 Aug 2026?")
    web = ask("Only the Web ones")
    assert web.preview["question_kind"] == "missing_erp" and "Web, 11 Aug 2026" in web.answer
    branch = ask("Only the Branch ones")
    assert branch.preview is None and "Web" not in branch.answer
    ask("Which invoices are missing in ERP on 11 Aug 2026?", "why")
    why = ask("why?", "why")
    assert "INV-1002" in why.answer and "reason is not in the CRM or ERP data" in why.answer
    assert "INV-1002" in ask("How many is that?", "why").answer


def test_the_day_before_moves_from_the_last_date():
    first = _parse("Reconciliation summary for 11 Aug 2026")
    prior = {"last_plan": plan_to_dict(first)}
    moved = merge_with_context(_parse("and the day before?", prior), prior)
    assert (moved.date_from, moved.question_kind) == (date(2026, 8, 10), "summary")


def test_different_questions_get_different_answers(ask):
    questions = [
        "Give me the reconciliation summary of 11 Aug 2026", "How many CRM transactions on 11 Aug 2026?", "Total amounts for 11 Aug 2026",
        "How many matched on 11 Aug 2026?", "Break the differences on 11 Aug 2026 down by type",
    ]
    results = [ask(question, question) for question in questions]
    assert len({result.answer for result in results}) == len(questions)
    assert len({str(result.preview["facts"]) for result in results}) == len(questions)
    assert "CRM has 14 records and ERP has 12 successful lines" in results[1].answer
    assert "AED" not in results[1].answer


def test_a_count_does_not_replace_the_stored_daily_report(ask):
    summary = ask("Give me the reconciliation summary of 11 Aug 2026")
    ask("How many CRM transactions on 11 Aug 2026?", "other")
    assert ask.context.reports.latest_for_date(DAY).report_id == summary.report_id


def test_amount_differences_show_both_sides_and_only_those_invoices(ask):
    result = ask("Show invoices with a different amount on 11 Aug 2026")
    assert "CRM AED 200.00, ERP AED 180.00, difference AED 20.00" in result.answer
    columns = result.preview["columns"]
    assert [row[0] for row in result.preview["rows"]] == ["INV-1003"]
    assert {"CRM Amount", "ERP Amount", "Difference"} <= set(columns)
    book = _book(ask, result)
    assert book.sheetnames == ["Variance"]
    cells = [str(cell.value).upper() for row in book["Variance"].iter_rows() for cell in row if cell.value]
    assert "INV-1003" in cells and "INV-1002" not in cells


def test_missing_list_has_customer_type_channel_and_amount(ask):
    result = ask("Which invoices are missing in ERP on 11 Aug 2026?")
    assert "INV-1002 (ABC, Credit Report, Web, CRM AED 70.00)" in result.answer
    assert {"Customer", "Report Type", "Channel", "CRM Amount"} <= set(result.preview["columns"])


def test_excluded_blank_channel_and_no_invoice_have_their_own_sheet(ask):
    for question, sheet, text in (
        ("Which ERP lines failed on 11 Aug 2026?", "Excluded ERP lines", "1 Failed"),
        ("Which ERP lines have a blank channel on 11 Aug 2026?", "Blank channel lines", "31003"),
        ("CRM records without an invoice number on 11 Aug 2026", "No invoice number", "APP-1014"),
    ):
        result = ask(question, question)
        assert text in result.answer
        assert _book(ask, result).sheetnames == [sheet]


def test_lookup_explains_the_failed_line_and_the_duplicate(ask):
    assert "status 1 Failed, which is not counted" in ask("Status of INV-1013").answer
    assert "posted 2 times" in ask("Status of INV-1012").answer
    assert "no invoice number" in ask("Find application APP-1014").answer


def test_two_days_are_compared_and_not_added(ask):
    result = ask("Compare 10 Aug 2026 and 11 Aug 2026")
    assert result.preview["fact_columns"][1:3] == ["10 Aug 2026", "11 Aug 2026"]
    assert result.preview["facts"][0][1:] == ["1", "10", "9"]
    assert "AED 2.00" in result.answer and "AED 105.00" in result.answer and "AED 107.00" not in result.answer
    assert _book(ask, result).sheetnames[0] == "Day comparison"
    assert "12 Aug 2026" in ask("Compare 11 Aug 2026 and 12 Aug 2026").answer


def test_ranking_and_group_workbooks(ask):
    ranked = ask("Which channel has the biggest amount difference on 11 Aug 2026?")
    assert ranked.answer.startswith("Web has the largest amount difference")
    assert _book(ask, ranked).sheetnames == ["Ranking", "Summary", "Variance"]
    grouped = _book(ask, ask("Compare by channel for 11 Aug 2026", "g"))["By Channel"]
    assert any(grouped.row_dimensions[index].outlineLevel == 1 for index in range(3, grouped.max_row + 1))
    assert isinstance(grouped["D3"].value, (int, float))


def test_source_text_is_never_written_as_a_formula():
    from openpyxl import Workbook

    from services.reports.excel_report import _put

    sheet = Workbook().active
    assert _put(sheet, 1, 1, "=HYPERLINK(1)").data_type == "s"


def test_api_accepts_the_new_preview_fields(ask):
    import api

    result = ask("Which invoices are missing in ERP on 11 Aug 2026?")
    model = api.PreviewModel(**result.preview)
    assert model.question_kind == "missing_erp" and model.show_rows is True
    old = api.PreviewModel(title="Old", columns=[], rows=[])
    assert old.question_kind is None and old.facts == []

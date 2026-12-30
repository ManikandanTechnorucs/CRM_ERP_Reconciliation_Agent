"""Question understanding, answers, and workbooks on invented rows.

The questions are written for these rows. No question from the UAT Questions sheet is run.
"""

import re
from datetime import date
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook

from services.ai.intent import merge_with_context, needs_date, parse_deterministic, plan_to_dict, quoted_amount
from services.reporting import figures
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
    assert result.preview["facts"][0][1:] == ["1", "10", "+9"]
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


# --- What the amount difference is made up of ------------------------------------------------------------------------

BREAKDOWN = """The AED 105.00 difference on 11 Aug 2026 (CRM higher) is made up of:

• Missing in ERP: 2 invoices, AED 105.00
• Duplicate in CRM: 1 invoice, AED 30.00
• Amount difference: 1 invoice, AED 20.00
• No invoice number: 1 sale, AED 20.00
• Not in CRM: 1 invoice, -AED 25.00 (ERP higher)
• Duplicate in ERP: 1 invoice, -AED 45.00 (ERP higher)

Amounts exclude VAT."""


@pytest.mark.parametrize(
    "question",
    [
        "Break down the 105.00 difference in 11 aug daily report", "Break down the difference on 11 Aug 2026", "Breakdown of the difference for 11 Aug",
        "What makes up the difference on 11 Aug?", "Break the AED 105 difference down for 11 aug",
    ],
)
def test_a_breakdown_is_the_whole_answer(ask, question):
    result = ask(question)
    assert result.answer == BREAKDOWN
    assert result.preview is None
    assert _book(ask, result).sheetnames == ["Summary", "Variance"]


def test_the_breakdown_lines_add_up_to_the_difference(ask):
    amounts = [Decimal(sign + value) for sign, value in re.findall(r"^•.*?, (-?)AED ([\d.]+)", ask("Break down the difference for 11 Aug 2026").answer, re.M)]
    assert sum(amounts) == Decimal("105.00")
    assert amounts == sorted(amounts, reverse=True)


def test_a_wrong_quoted_amount_is_corrected_first(ask):
    result = ask("Break down the 100.00 difference for 11 Aug 2026")
    assert result.answer == "The difference is AED 105.00, not AED 100.00.\n\n" + BREAKDOWN


def test_why_adds_that_the_cause_is_unknown(ask):
    result = ask("Why is there a 105.00 difference on 11 Aug 2026?")
    assert result.answer.startswith(BREAKDOWN) and "reason is not in the CRM or ERP data" in result.answer


def test_a_filtered_breakdown_has_no_table_but_has_the_file(ask):
    ask("Show Branch channel transactions for 11 Aug 2026")
    result = ask("break down the total difference for channel Web on 11 Aug 2026")
    assert "for Web, 11 Aug 2026 (CRM higher) is made up of:" in result.answer
    assert result.preview is None and result.download_url


def test_the_breakdown_in_arabic(ask):
    result = ask("اشرح الفرق ليوم 11/08/2026", language="ar")
    assert result.answer.startswith("يتكون الفرق AED 105.00 بتاريخ 11 Aug 2026 (CRM أعلى) من:")
    assert "• بدون رقم فاتورة: 1 عملية بيع، AED 20.00" in result.answer
    assert result.preview is None and result.download_url


def _view(kind: str, crm: str, erp: str):
    line = SimpleNamespace(crm_count=1, crm_amount=Decimal(crm), erp_count=1, erp_amount=Decimal(erp))
    return SimpleNamespace(kind=kind, line=line)


def test_breakdown_edge_cases():
    def answer(*views, quoted=None):
        return figures.variance_answer(list(views), "26 Dec 2026", "en", quoted)

    # A rounding amount inside the tolerance is listed, so the lines still add up.
    assert "• Rounding on matched invoices: 1 invoice, AED 0.01" in answer(_view("matched", "10.01", "10.00"), _view("amount", "9.00", "5.00"))
    assert answer(_view("amount", "5.00", "9.00")).startswith("The -AED 4.00 difference on 26 Dec 2026 (ERP higher)")
    level = answer(_view("missing_erp", "5.00", "0.00"), _view("missing_crm", "0.00", "5.00"))
    assert level.startswith("The CRM and ERP totals on 26 Dec 2026 are equal") and "AED 5.00" in level
    assert answer(_view("matched", "5.00", "5.00")) == "There is no amount difference between CRM and ERP on 26 Dec 2026."
    assert "do not change the amount: " in answer(_view("field", "5.00", "5.00"))
    assert "not AED" not in answer(_view("amount", "253.75", "0.00"), quoted="253")
    assert answer(_view("amount", "253.75", "0.00"), quoted="250").startswith("The difference is AED 253.75, not AED 250.00.")


@pytest.mark.parametrize(
    ("text", "amount"),
    [
        ("Break down the 253.75 difference", "253.75"), ("why AED 1,250?", "1250"), ("why 253.75?", "253.75"), ("the 1,250.50 gap", "1250.50"),
        ("why are there 14 differences?", None), ("show invoice INV-1002.50", None), ("difference for the last 7 days", None), ("99.5% matched", None),
    ],
)
def test_quoted_amounts(text, amount):
    assert quoted_amount(text) == amount


def test_decimals_are_not_read_as_a_claimed_count():
    assert "claimed" not in _parse("Why are there 253.75 differences for 11 Aug 2026?").extras


@pytest.mark.parametrize(
    ("question", "sentence", "first"),
    [
        ("List the invoices missing in ERP, highest first", "2 invoices are missing in ERP for 11 Aug 2026, total AED 105.00. The highest is INV-1002 at AED 70.00.", "INV-1002"),
        ("List the invoices missing in ERP, lowest first", "The lowest is INV-1013 at AED 35.00.", "INV-1013"),
        ("Show duplicates sorted by amount", "The highest difference is AED 45.00, on INV-1012.", "INV-1012"),
        ("List all transactions from high to low", "The highest is INV-1003 at AED 200.00.", "INV-1003"),
    ],
)
def test_sorted_lists_name_the_top_row(ask, question, sentence, first):
    result = ask(f"{question} for 11 Aug 2026")
    assert sentence in result.answer
    assert result.preview["rows"][0][0] == first


def test_a_list_can_be_sorted_afterwards(ask):
    ask("Which invoices are missing in ERP for 11 Aug 2026?")
    assert "The lowest is INV-1013" in ask("lowest first").answer
    assert "The highest is INV-1002" in ask("sort by amount").answer


# --- Duplicated invoices ---------------------------------------------------------------------------------------------


def test_a_duplicate_shows_both_erp_records_and_the_payment_id(ask):
    result = ask("Show me INV-1012")
    preview = result.preview
    assert preview["columns"] == ["Field", "CRM", "ERP record 1", "ERP record 2", "Result"]
    rows = {row[0]: row[1:] for row in preview["rows"]}
    assert rows["Payment Id"] == ["PAY-APP-1012", "PAY-APP-1012", "PAY-APP-1012", "Matches"]
    assert rows["Payment Gateway Transactions ID"] == ["-", "GW-1", "GW-2", "Different postings"]
    assert rows["Created"][1:3] == ["11/08/2026 21:47", "11/08/2026 22:04"]
    assert rows["Amount counted (excl. VAT)"] == ["45.00", "45.00", "45.00", "CRM 45.00, ERP 90.00, difference -45.00"]
    # The page draws the same rows, and Excel has the same columns.
    assert preview["facts"] == preview["rows"] and len(preview["fact_columns"]) == 5
    book = _book(ask, result)
    assert [cell.value for cell in book["Comparison"][2]] == preview["columns"]
    assert "ERP 2: GW-2" in str([cell.value for row in book["Variance"].iter_rows() for cell in row])


def test_a_crm_duplicate_shows_both_crm_records(ask):
    preview = ask("Show me INV-1005").preview
    assert preview["columns"] == ["Field", "CRM record 1", "CRM record 2", "ERP", "Result"]
    assert next(row for row in preview["rows"] if row[0] == "Payment Id")[1:3] == ["PAY-1005-A", "PAY-1005-B"]


def test_an_erp_payment_id_finds_the_invoice_and_both_postings(ask):
    assert len(ask("Show PAY-APP-1012").preview["columns"]) == 5


def test_duplicate_lists_and_the_daily_workbook_name_each_posting(ask):
    listed = ask("Show the duplicates for 11 Aug 2026")
    assert len(listed.preview["rows"]) == 2
    assert "ERP 1: GW-1, 11/08/2026 21:47; ERP 2: GW-2, 11/08/2026 22:04" in listed.preview["rows"][0][-1]
    daily = _book(ask, ask("Reconciliation summary for 11 Aug 2026"))
    assert "ERP 2: GW-2" in str([cell.value for row in daily["Variance"].iter_rows() for cell in row])

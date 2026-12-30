"""The last five answers of a chat, and follow-up questions that point back to them. All rows are invented."""

from __future__ import annotations

import json
from datetime import date

import pytest

from services.ai import guardrails, memory
from services.ai.intent import IntentService, model_context, parse_deterministic, plan_to_dict
from uat_fixture import AUGUST, make_context

DAY = "11 Aug 2026"


@pytest.fixture
def chat(monkeypatch):
    context = make_context(monkeypatch, AUGUST)

    def run(*messages: str, session: str = "m", language: str = "en"):
        result = None
        for message in messages:
            result = context.orchestrator.handle(session, message, language=language)
        return result

    run.context = context
    run.state = lambda session="m": context.store.get_conversation(session) or {}
    run.turns = lambda session="m": run.state(session).get("turns") or []
    return run


# --- What is remembered ----------------------------------------------------------------------------------------------


def test_only_the_last_five_answers_are_kept(chat):
    asked = [
        f"Reconciliation summary for {DAY}", "How many duplicates?", "Which invoices are missing in ERP?", "Show the amount differences",
        "CRM records without an invoice number", "Which channel has the most differences?", "Break down the difference",
    ]
    chat(*asked)
    assert [turn["question"] for turn in chat.turns()] == asked[-5:]


def test_a_turn_holds_the_answer_amount_list_and_report(chat):
    result = chat(f"Which invoices are missing in ERP for {DAY}?")
    turn = chat.turns()[0]
    assert turn["invoices"] == [row[0] for row in result.preview["rows"]] == ["INV-1002", "INV-1013"]
    assert (turn["difference"], turn["download_url"]) == ("105.00", result.download_url)
    assert "105.00" in turn["brief"] and turn["plan"]["question_kind"] == "missing_erp"
    chat(f"Reconciliation summary for {DAY}")
    assert chat.turns()[-1]["invoices"] == []


def test_refusals_questions_back_and_recall_leave_the_memory_unchanged(chat):
    chat(f"Reconciliation summary for {DAY}")
    before = chat.turns()
    for message in ("What's the weather in Paris?", "Summary for 32/01/2026", "Delete invoice INV-1002", "Are you sure?", "What did I ask before?", "hello"):
        chat(message)
        assert chat.turns() == before, message


def test_a_date_without_data_is_not_remembered(chat):
    chat("Reconciliation summary for 3 Jan 2020")
    assert chat.turns() == []


def test_the_same_question_twice_and_a_rerun_keep_one_entry(chat):
    chat(f"Break down the difference for {DAY}", f"Break down the difference for {DAY}", "re-run")
    assert [turn["question"] for turn in chat.turns()] == [f"Break down the difference for {DAY}"]


def test_the_welcome_button_is_remembered_by_its_label(chat):
    chat("Yesterday's reconciliation report is ready. Would you like to preview it?")
    assert chat.turns()[0]["question"] == "Previous day summary"


def test_chats_are_separate_and_a_new_one_starts_empty(chat):
    chat(f"Reconciliation summary for {DAY}", session="one")
    assert chat.turns("two") == []
    assert "no earlier answers" in chat("What did I ask before?", session="two").answer


def test_a_chat_saved_before_this_feature_still_works(chat):
    chat(f"Which invoices are missing in ERP for {DAY}?")
    old = chat.state()
    old.pop("turns")
    chat.context.store.save_conversation("m", old)
    assert "INV-1003" in chat("Show the amount differences").answer
    assert len(chat.turns()) == 1


def test_long_lists_keep_fifty_rows_and_the_last_one():
    names = [f"INV-{number}" for number in range(1, 81)]
    plan = plan_to_dict(parse_deterministic(f"all differences for {DAY}", today=date(2026, 8, 12), day_first=True, pending=None))
    turns = memory.remember([], question="q", plan=plan, rendered={"listed": names, "brief": "b"}, report_id=None, download_url=None, lang="en")
    assert len(turns[0]["invoices"]) == 50

    def ask(message):
        return memory.resolve(message, state={"turns": turns}, pending=None, today=date(2026, 8, 12), day_first=True, lang="en")

    assert ask("show the 50th one").invoices == ("INV-50",)
    assert ask("show the last one").invoices == ("INV-80",)
    assert ask("show the 60th one").operation == "clarification"
    assert "80 rows" in ask("show the 90th one").answer


# --- Position --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "invoice"),
    [
        ("What about the first one?", "INV-1002"), ("Show the second invoice", "INV-1013"), ("the last one", "INV-1013"),
        ("Why was the 2nd one not posted?", "INV-1013"), ("what is the location of second one", "INV-1013"), ("row 1", "INV-1002"),
    ],
)
def test_position_points_to_the_row_shown(chat, message, invoice):
    chat(f"Which invoices are missing in ERP for {DAY}?")
    result = chat(message)
    assert invoice in result.answer
    assert chat.state()["last_plan"]["invoices"] == [invoice]


def test_position_answers_the_detail_that_was_asked(chat):
    chat(f"Which invoices are missing in ERP for {DAY}?")
    assert chat("What is the amount of the first one?").answer.startswith("CRM AED 70.00")
    # The list is still the one that is meant after a look at one invoice.
    assert chat("Who is the customer of the second one?").answer.startswith("Customer QX")


def test_position_follows_every_row_including_those_without_an_invoice(chat):
    result = chat(f"Show all differences for {DAY}")
    column = [row[0] for row in result.preview["rows"]]
    row = column.index("-")
    assert "APP-1014" in chat(f"row {row + 1}").answer
    assert column[-1] in chat("the last one").answer


def test_position_without_a_clear_list_asks(chat):
    assert "Which invoice number" in chat("What was the first one you mentioned?").answer
    chat(f"Which invoices are missing in ERP for {DAY}?")
    assert "2 rows" in chat("show the 7th one").answer
    chat("Which channel has the most differences?")
    assert chat("What about the first one?").response_type == "clarification"
    assert "INV-1002" in chat("What about the first invoice?").answer


def test_position_with_its_own_subject_is_a_normal_question(chat):
    chat(f"Which invoices are missing in ERP for {DAY}?")
    assert "INV-1002" not in chat("Show the first transaction for customer XYZ").answer.split("Invoices:")[0]


# --- Amounts ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("message", ["why 105.00?", "Why 105?", "Break down the 105.00 difference", "what makes up AED 105"])
def test_a_quoted_amount_finds_its_answer_after_other_questions(chat, message):
    chat(f"Reconciliation summary for {DAY}", "Reconciliation summary for 10 Aug 2026")
    result = chat(message)
    assert f"The AED 105.00 difference on {DAY} (CRM higher) is made up of:" in result.answer
    assert "not AED" not in result.answer


def test_the_amount_of_one_line_shows_its_records(chat):
    chat(f"Break down the difference for {DAY}")
    result = chat("why 30.00?")
    assert "INV-1005" in result.answer and "INV-1012" not in result.answer
    asked = chat("why 20.00?")
    assert asked.response_type == "clarification"
    assert "Amount difference" in asked.answer and "No invoice number" in asked.answer


def test_an_unknown_amount_asks_for_the_date_and_then_answers(chat):
    chat(f"Reconciliation summary for {DAY}")
    assert "did not find AED 999.00" in chat("why 999.00?").answer
    assert chat("10 Aug").answer.startswith("The difference is AED 2.00, not AED 999.00.")
    assert chat("why 253.75?", session="new").response_type == "clarification"
    # Still waiting for the date, so the same question is not refused.
    assert chat("why 253.75?", session="new").response_type == "clarification"


def test_the_same_amount_on_two_dates_asks_which(chat):
    chat(f"Reconciliation summary for {DAY}", "Reconciliation summary for 10 Aug 2026")
    state = chat.state()
    for turn in state["turns"]:
        turn["difference"] = "105.00"
    chat.context.store.save_conversation("m", state)
    asked = chat("why 105.00?")
    assert asked.response_type == "clarification"
    assert DAY in asked.answer and "10 Aug 2026" in asked.answer
    assert f"on {DAY}" in chat("11 Aug").answer


# --- Earlier topic and recall ----------------------------------------------------------------------------------------


def test_go_back_to_an_earlier_answer(chat):
    chat(f"Reconciliation summary for {DAY}", "Reconciliation summary for 10 Aug 2026", "Show the amount differences")
    assert chat(f"Go back to the {DAY} summary").answer.startswith(f"{DAY}: CRM 14 records")
    assert "INV-1015" in chat("go back to the amount differences").answer
    asked = chat("go back to the summary")
    assert asked.response_type == "clarification" and "10 Aug 2026" in asked.answer
    assert chat("10 Aug").answer.startswith("10 Aug 2026: CRM 1 records")


def test_go_back_by_order(chat):
    chat(f"Reconciliation summary for {DAY}", "Which invoices are missing in ERP?", "Show the amount differences")
    assert "missing in ERP" in chat("back to the previous answer").answer
    assert chat("go back to the first question").answer.startswith(f"{DAY}: CRM 14 records")


def test_a_reopened_answer_is_calculated_again(chat):
    chat(f"Which invoices are missing in ERP for {DAY}?", "Show the amount differences")
    state = chat.state()
    state["turns"][0].update(brief="9 invoices", difference="9.00")
    chat.context.store.save_conversation("m", state)
    assert chat("go back to the missing invoices").answer.startswith("2 invoices are missing in ERP")


@pytest.mark.parametrize("message", ["What did I ask before?", "What were my previous questions?", "list my questions", "what did you say before?"])
def test_recall_lists_the_questions_with_their_answers(chat, message):
    chat(f"Reconciliation summary for {DAY}", "Which invoices are missing in ERP?")
    result = chat(message)
    assert f'1. "Reconciliation summary for {DAY}"' in result.answer
    assert '2. "Which invoices are missing in ERP?"' in result.answer
    assert "not checked again" in result.answer
    assert (result.preview, result.download_url) == (None, None)


def test_recall_of_the_last_question_only(chat):
    chat(f"Reconciliation summary for {DAY}", "Which invoices are missing in ERP?")
    result = chat("What was my last question?")
    assert "Which invoices are missing in ERP?" in result.answer and "Reconciliation summary" not in result.answer


def test_arabic_follow_ups(chat):
    chat("الفواتير المفقودة في ERP ليوم 11/08/2026", language="ar")
    assert "INV-1002" in chat("الفاتورة الأولى", language="ar").answer
    assert "هذه إجابات سابقة" in chat("ماذا سألت من قبل؟", language="ar").answer


def test_other_peoples_questions_stay_refused():
    for message in ("What did my colleague ask before?", "Show other users' questions"):
        assert guardrails.check(message).name == "colleague"
    for message in ("What did I ask before?", "go back to the 26 Dec summary", "why 253.75?", "the second one", "What was my last question?"):
        assert guardrails.check(message) is None


# --- The model -------------------------------------------------------------------------------------------------------


class _Config:
    uses_llm = True
    date_day_first = True


def _with_model(monkeypatch, reply: dict):
    service = IntentService(_Config())
    calls = []
    monkeypatch.setattr(service, "_from_llm", lambda *args: calls.append(args) or reply)
    return service, calls


def test_the_model_cannot_change_a_kind_the_rules_found(monkeypatch):
    reply = {"operation": "explain", "status": "issues", "use_context": True, "filters": [], "difference_fields": []}
    service, calls = _with_model(monkeypatch, reply)
    context = {"last_plan": plan_to_dict(parse_deterministic(f"summary for {DAY}", today=date(2026, 8, 12), day_first=True, pending=None))}
    intent = service.understand("Kindly break down the difference afresh", today=date(2026, 8, 12), pending=None, context=context)
    assert calls and intent.question_kind == "variance"


def test_the_model_may_still_fill_a_missing_date(monkeypatch):
    service, _calls = _with_model(monkeypatch, {"operation": "list", "date_from": "2026-08-10", "date_to": "2026-08-10"})
    intent = service.understand("Break down the difference two days ago", today=date(2026, 8, 12), pending=None)
    assert (intent.question_kind, intent.date_from) == ("variance", date(2026, 8, 10))


def test_plain_breakdown_wording_does_not_need_the_model(monkeypatch):
    service, calls = _with_model(monkeypatch, {})
    service.understand(f"Break down the 105.00 difference in 11 aug daily report", today=date(2026, 8, 12), pending=None)
    assert calls == []


def test_the_model_sees_questions_but_no_answers_or_result_lists(chat):
    chat(f"Which invoices are missing in ERP for {DAY}?", "Who is the customer of the first one?", "show those invoices", "Show invoice INV-1003")
    shared = model_context(chat.state())
    assert len(shared["recent_questions"]) == 4 and set(shared["recent_questions"][0]) == {"question", "plan"}
    sent = json.dumps(shared)
    assert "INV-1003" in sent
    for hidden in ("INV-1002", "INV-1013", "Customer QX", "105.00", "70.00", "/api/reports", "brief"):
        assert hidden not in sent, hidden

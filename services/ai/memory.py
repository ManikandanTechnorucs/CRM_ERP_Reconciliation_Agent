"""The last five answers of one chat, and the follow-up questions that point back to them.

A reopened question is always calculated again from the records. Only the recall list repeats stored text.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from services.ai.dates import DateReading, ascii_digits
from services.ai.intent import (
    CAUSE_WORDS,
    DIFFERENCE_WORDS,
    EXPLAIN_WORDS,
    IDENTIFY_FIELDS,
    SUMMARY_KINDS,
    WELCOME_YESTERDAY,
    WELCOME_YESTERDAY_AR,
    FieldFilter,
    QueryIntent,
    category_for,
    plan_from_dict,
    read_question,
    waiting_plan,
)
from services.i18n import t
from services.reconciliation.normalizer import comparison_text
from services.reporting.figures import aed, period_label, same_amount, type_label

MAX_TURNS = 5
MAX_LISTED = 50
_MAX_QUESTION = 200
_MAX_BRIEF = 220
# A row without an invoice number is remembered by its application.
APPLICATION = "application:"

_WORDS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")
_ARABIC = {
    "الأول": 1, "الأولى": 1, "الاول": 1, "الاولى": 1, "الثاني": 2, "الثانية": 2, "الثالث": 3, "الثالثة": 3,
    "الرابع": 4, "الرابعة": 4, "الخامس": 5, "الخامسة": 5, "الأخير": -1, "الأخيرة": -1, "الاخيرة": -1,
}
_ORDINAL = rf"(?:{'|'.join(_WORDS)}|last|\d{{1,2}}(?:st|nd|rd|th))"
_ITEM = r"(?:one|invoice|transaction|record|item|sale|entry|application|row)"
_POSITION = re.compile(
    rf"\b(?:the\s+)?(?P<word>{_ORDINAL})\s+(?:(?P<noun>{_ITEM})\b|of\s+(?:these|those|them)\b)|"
    r"\b(?:row|item)\s+(?:no\.?\s*|number\s+)?(?P<number>\d{1,2})\b|"
    rf"(?:الفاتورة|المعاملة|السجل|الطلب)\s+(?P<arabic>{'|'.join(sorted(_ARABIC, key=len, reverse=True))})(?!\w)",
    re.IGNORECASE,
)
_INVOICE_NOUNS = {"invoice", "transaction", "record", "sale", "entry", "application"}

_QUESTIONS = r"(?:questions?|conversations?|queries)"
_RECALL = re.compile(
    r"\bwhat (?:did|have|had) (?:i|we) (?:just |already |previously |earlier )?(?:ask|discuss|talk)\w*\b|"
    rf"\bwhat (?:was|were|is|are) (?:my|our) (?:\w+ ){{0,2}}{_QUESTIONS}\b|"
    rf"\b(?:list|show|recall|remind|summari[sz]e)\b[^.?!]{{0,20}}\b(?:my|our) (?:\w+ ){{0,2}}{_QUESTIONS}\b|"
    r"\bwhat did you (?:just )?(?:say|answer|tell me)(?: (?:before|earlier|previously|just now|last time))?\W*$|"
    r"(?:ماذا|ما الذي)\s+سألت|(?:أسئلتي|اسئلتي)\s+السابقة",
    re.IGNORECASE,
)
_LATEST_ONLY = re.compile(rf"\b(?:last|latest) (?:question|query)\b|\bjust (?:ask|say|answer|tell)\w*\b", re.IGNORECASE)

_ANSWER = r"(?:questions?|answers?|topic|results?|repl(?:y|ies))"
_BACK = re.compile(
    r"\b(?:go(?:ing)?|switch|come|take me) back\b|\bback to\b|\breturn to\b|\bre-?open\b|"
    rf"\b(?:the |my |your )(?:{_ORDINAL}|previous|earlier|prior|latest) {_ANSWER}\b|"
    r"(?:ارجع|عد|العودة|نعود)\s+إلى|(?:الإجابة|السؤال)\s+السابق",
    re.IGNORECASE,
)
_WHICH_ANSWER = re.compile(rf"\b(?P<word>{_ORDINAL}|latest) {_ANSWER}\b", re.IGNORECASE)
_LIST_WORD = re.compile(r"\blist\b|قائمة", re.IGNORECASE)
_ABOUT_AMOUNT = re.compile(r"\b(?:what|where|which)\b|(?:ما|ماذا|من أين)\s", re.IGNORECASE)
_BARE_REPORT = re.compile(r"\breports?\b(?!\s+(?:type|name))", re.IGNORECASE)

# Answers that belong to one topic, so "back to the breakdown" finds either form.
_FAMILY = {"variance": "difference", "by_type": "difference", "differences": "difference", "matched_list": "matched"}
# The question that shows the records behind one difference type.
_TYPE_PLANS: dict[str, dict] = {
    "missing_erp": {"status": "missing_in_erp", "question_kind": "missing_erp"},
    "missing_crm": {"status": "missing_in_crm", "question_kind": "missing_crm"},
    "no_invoice": {"status": "no_invoice", "question_kind": "no_invoice"},
    "amount": {"difference_fields": ("amount",), "question_kind": "amount_difference"},
    "duplicate_erp": {"status": "duplicate", "question_kind": "duplicate", "extras": {"side": "erp"}},
    "duplicate_crm": {"status": "duplicate", "question_kind": "duplicate", "extras": {"side": "crm"}},
    "cross_date": {"status": "cross_date_match", "question_kind": "differences"},
}


# --- What is kept ----------------------------------------------------------------------------------------------------


def recent(state: dict | None) -> list[dict]:
    """The remembered turns, oldest first. A chat saved before this feature has none."""
    turns = (state or {}).get("turns")
    return [turn for turn in turns if isinstance(turn, dict) and turn.get("plan")][-MAX_TURNS:] if isinstance(turns, list) else []


def _shorten(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def remember(turns: list[dict], *, question: str, plan: dict, rendered: dict, report_id: str | None, download_url: str | None, lang: str) -> list[dict]:
    """Add one answered question. Asking the same thing twice in a row keeps one entry."""
    if question.strip() in {WELCOME_YESTERDAY, WELCOME_YESTERDAY_AR}:
        # The button's own text was never shown to the person.
        question = t("suggestion_yesterday_label", lang)
    listed = [str(item) for item in rendered.get("listed") or []]
    turn = {
        "question": _shorten(question, _MAX_QUESTION),
        "plan": plan,
        "brief": _shorten(rendered.get("brief") or rendered.get("answer") or "", _MAX_BRIEF),
        "difference": rendered.get("difference"),
        "parts": dict(rendered.get("parts") or {}),
        "invoices": listed[:MAX_LISTED],
        "listed": len(listed),
        "last_listed": listed[-1] if listed else None,
        "report_id": report_id,
        "download_url": download_url,
    }
    kept = turns[:-1] if turns and turns[-1].get("plan") == plan else turns
    return [*kept, turn][-MAX_TURNS:]


# --- Reading a follow-up ---------------------------------------------------------------------------------------------


def _clarify(text: str, lang: str, plan: QueryIntent | None = None, *, wants_date: bool = False) -> QueryIntent:
    extras = {"pending_plan": waiting_plan(plan)} if plan else {}
    slot = "date" if wants_date else None
    return QueryIntent(intent="clarification", clarification=text, answer=text, pending_slot=slot, language=lang, extras=extras)


def _again(turn: dict, lang: str) -> QueryIntent:
    return plan_from_dict(turn["plan"], lang)


def _scope(turn: dict) -> tuple:
    """The dates, filters, and invoices of a turn. Turns with the same scope are about the same records."""
    plan = turn["plan"]
    filters = sorted((str(item.get("field")), str(item.get("operator")), comparison_text(str(item.get("value")))) for item in plan.get("filters") or [])
    names = ("date_from", "date_to", "compare_from", "compare_to")
    return (*(plan.get(name) for name in names), tuple(filters), tuple(plan.get("invoices") or []))


def _scope_label(turn: dict, lang: str) -> str:
    intent = _again(turn, lang)
    parts = [item.value for item in intent.filters]
    parts += [", ".join(intent.invoices)] if 0 < len(intent.invoices) <= 3 else []
    if intent.date_from and intent.date_to:
        parts.append(period_label(intent.date_from, intent.date_to))
    return ", ".join(parts) or f"\"{turn['question']}\""


def _distinct(turns: list[dict]) -> list[dict]:
    """The newest turn of each scope, newest first."""
    found: dict[tuple, dict] = {}
    for turn in reversed(turns):
        found.setdefault(_scope(turn), turn)
    return list(found.values())


def _which(turns: list[dict], plan: QueryIntent, lang: str) -> QueryIntent:
    """Two or more earlier answers fit, so ask instead of choosing one."""
    options = t("or_word", lang).join(_scope_label(turn, lang) for turn in turns[:3])
    only_dates = len({_scope(turn)[4:] for turn in turns}) == 1 and all(turn["plan"].get("date_from") for turn in turns)
    return _clarify(t("memory_which", lang, options=options), lang, plan if only_dates else None, wants_date=only_dates)


def _same_dates(turn: dict, reading: DateReading) -> bool:
    plan = turn["plan"]
    return (plan.get("date_from"), plan.get("date_to")) == (reading.start.isoformat(), reading.end.isoformat())


def resolve(message: str, *, state: dict | None, pending: str | None, today: date, day_first: bool, lang: str) -> QueryIntent | None:
    """The question a follow-up points back to, one short question when that is unclear, or None for a normal question."""
    text = ascii_digits(message or "").replace("\u2019", "'").strip()
    if not text or text in {WELCOME_YESTERDAY, WELCOME_YESTERDAY_AR}:
        return None
    turns = recent(state)
    reading, asked, rest = read_question(text, today=today, day_first=day_first, lang=lang, context=state)
    if reading.invalid or reading.choices or reading.compare:
        return None
    if _RECALL.search(text):
        return _recall(turns, text, reading, lang)
    if _BACK.search(text):
        found = _reopen(turns, text, reading, asked, rest, lang)
        if found is not None:
            return found
    if asked.invoices:
        return None
    # While a date is awaited, "the first one" is about the dates that were offered.
    if _POSITION.search(reading.masked) and not pending:
        return _by_position(turns, reading, asked, rest, lang)
    if asked.extras.get("quoted") and not reading.found and not asked.filters:
        return _by_amount(turns, state or {}, asked, rest, lang)
    return None


def _recall(turns: list[dict], text: str, reading: DateReading, lang: str) -> QueryIntent:
    if not turns:
        return _clarify(t("memory_empty", lang), lang, wants_date=True)
    chosen = [turn for turn in turns if _same_dates(turn, reading)] if reading.found else []
    chosen = chosen or (turns[-1:] if _LATEST_ONLY.search(text) else turns)
    lines = [f"{number}. \"{turn['question']}\"\n    {turn['brief']}" for number, turn in enumerate(chosen, start=1)]
    lead = t("memory_recall_one" if len(chosen) == 1 else "memory_recall", lang, n=len(chosen))
    answer = "\n".join([lead, "", *lines, "", t("memory_recall_note", lang)])
    return QueryIntent(intent="recall", operation="recall", answer=answer, language=lang)


def _reopen(turns: list[dict], text: str, reading: DateReading, asked: QueryIntent, rest: str, lang: str) -> QueryIntent | None:
    """ "Go back to the 26 Dec summary": every detail in the message must fit the earlier question."""
    kind = _FAMILY.get(asked.question_kind, asked.question_kind)
    kind = "" if kind == "list" else kind
    listed = bool(_LIST_WORD.search(rest)) and not kind
    if not turns:
        return None if reading.found or kind else _clarify(t("memory_empty", lang), lang, wants_date=True)
    if not (reading.found or kind or listed or asked.filters or asked.invoices):
        return _by_order(turns, text, lang)
    values = {comparison_text(item.value) for item in asked.filters}
    fits = []
    for turn in turns:
        plan = turn["plan"]
        used = " | ".join(comparison_text(str(item.get("value"))) for item in plan.get("filters") or [])
        if reading.found and not _same_dates(turn, reading):
            continue
        if kind and _FAMILY.get(plan.get("question_kind"), plan.get("question_kind")) != kind:
            continue
        if listed and not turn.get("invoices"):
            continue
        if not all(value in used for value in values) or not set(asked.invoices) <= set(plan.get("invoices") or []):
            continue
        fits.append(turn)
    options = _distinct(fits)
    if len(options) > 1:
        return _which(options, _again(options[0], lang), lang)
    if options:
        return _again(options[0], lang)
    if reading.found and not (kind or listed or asked.filters or asked.invoices):
        # That date was not asked about yet, so its summary is the useful answer.
        return QueryIntent(
            intent="reconciliation_report", date_from=reading.start, date_to=reading.end, question_kind="summary", category="overall", language=lang
        )
    return None


def _by_order(turns: list[dict], text: str, lang: str) -> QueryIntent:
    """ "The first question" counts from the oldest one. "The previous answer" is the one before the latest."""
    named = _WHICH_ANSWER.search(text)
    word = named["word"].lower() if named else "previous"
    if word in {"last", "latest"}:
        return _again(turns[-1], lang)
    if word == "previous":
        return _again(turns[-2] if len(turns) > 1 else turns[-1], lang)
    index = _number(word)
    if index > len(turns):
        return _clarify(t("memory_few_turns", lang, n=len(turns)), lang)
    return _again(turns[index - 1], lang)


def _number(word: str) -> int:
    word = word.lower()
    if word == "last":
        return -1
    return _WORDS.index(word) + 1 if word in _WORDS else int(re.match(r"\d+", word).group(0))


def _by_position(turns: list[dict], reading: DateReading, asked: QueryIntent, rest: str, lang: str) -> QueryIntent | None:
    """ "The second one" is that row of the latest list."""
    if any(not _POSITION.search(item.value) for item in asked.filters):
        # "The first transaction for customer BG" names its own records.
        return None
    matches = list(_POSITION.finditer(reading.masked))
    lists = [turn for turn in turns if turn.get("invoices")]
    if reading.found:
        lists = [turn for turn in lists if _same_dates(turn, reading)]
        if not lists:
            return None
    if not lists:
        # "The first one missing in ERP" is a question of its own.
        return None if asked.status or asked.difference_fields else _clarify(t("memory_no_list", lang), lang)
    turn = lists[-1]
    newer = turns[turns.index(turn) + 1 :]
    says_invoice = any((match["noun"] or "").lower() in _INVOICE_NOUNS or match["arabic"] for match in matches)
    if not says_invoice and any(later["plan"].get("question_kind") in {"rank", "group"} for later in newer):
        return _clarify(t("memory_which_row", lang), lang)

    names = []
    for match in matches:
        index = _ARABIC[match["arabic"]] if match["arabic"] else int(match["number"]) if match["number"] else _number(match["word"])
        total = int(turn.get("listed") or len(turn["invoices"]))
        if index > total or index == 0:
            return _clarify(t("memory_out_of_range", lang, n=total), lang)
        if index > len(turn["invoices"]):
            return _clarify(t("memory_too_far", lang, n=len(turn["invoices"])), lang)
        names.append(turn.get("last_listed") or turn["invoices"][-1] if index == -1 else turn["invoices"][index - 1])
    names = list(dict.fromkeys(names))
    applications = [name.removeprefix(APPLICATION) for name in names if name.startswith(APPLICATION)]
    if any(name in {"", "-"} for name in [*names, *applications]) or (applications and len(names) > 1):
        return _clarify(t("memory_which_row", lang), lang)

    plan = _again(turn, lang)
    intent = QueryIntent(
        intent="field_query",
        operation="compare",
        date_from=plan.date_from,
        date_to=plan.date_to,
        question_kind="lookup",
        status=asked.status,
        difference_fields=asked.difference_fields,
        language=lang,
    )
    if applications:
        intent.question_kind = "application"
        intent.filters = (FieldFilter("application_id", "equals", applications[0]),)
        intent.status, intent.difference_fields, intent.difference_field = None, (), None
    else:
        intent.invoices = tuple(names)
    intent.category = category_for(intent.status, intent.difference_fields, intent.operation)
    if CAUSE_WORDS.search(rest):
        intent.extras["cause"] = True
    elif len(names) == 1 and not applications and not intent.status and not intent.difference_fields:
        around = _BARE_REPORT.sub(" ", _POSITION.sub(" ", reading.masked))
        wanted = [name for pattern, name in IDENTIFY_FIELDS if re.search(pattern, around, re.IGNORECASE)]
        if re.search(r"\bhow much\b", around, re.IGNORECASE):
            wanted.append("amount")
        if wanted:
            intent.question_kind = "identify"
            intent.extras["identify"] = list(dict.fromkeys(wanted))
    return intent


def _shown_amount(value: object, quoted: str) -> bool:
    try:
        return value not in (None, "") and same_amount(quoted, Decimal(str(value).replace(",", "")))
    except InvalidOperation:
        return False


def _by_amount(turns: list[dict], state: dict, asked: QueryIntent, rest: str, lang: str) -> QueryIntent | None:
    """ "Why 253.75?" is about the answer that showed that amount, even when other questions came after it."""
    quoted = asked.extras["quoted"]
    named = bool(DIFFERENCE_WORDS.search(rest))
    if asked.status not in {None, "issues"} or asked.operation == "rank":
        return None
    if not (named or EXPLAIN_WORDS.search(rest) or _ABOUT_AMOUNT.search(rest)):
        return None
    cause = {"cause": True} if CAUSE_WORDS.search(rest) else {}
    breakdown = QueryIntent(
        intent="reconciliation_report", question_kind="variance", category="overall", language=lang, extras={**cause, "quoted": quoted}
    )

    totals = _distinct([turn for turn in turns if _shown_amount(turn.get("difference"), quoted)])
    if len(totals) > 1:
        return _which(totals, breakdown, lang)
    if totals:
        plan = _again(totals[0], lang)
        whole = plan.question_kind in SUMMARY_KINDS or (plan.question_kind in {"differences", "group"} and plan.status in {None, "issues"})
        if whole and plan.date_from:
            breakdown.date_from, breakdown.date_to = plan.date_from, plan.date_to
            breakdown.filters, breakdown.invoices = plan.filters, plan.invoices
            return breakdown
        plan.extras.update(cause)
        return plan

    # The amount of one line in a breakdown leads to the records behind that line.
    parts = {(_scope(turn), kind): turn for turn in turns for kind, value in (turn.get("parts") or {}).items() if _shown_amount(value, quoted)}
    known = [(turn, kind) for (_, kind), turn in parts.items() if kind in _TYPE_PLANS]
    if len(known) == 1:
        turn, kind = known[0]
        plan = _again(turn, lang)
        options = dict(_TYPE_PLANS[kind])
        extras = {**options.pop("extras", {}), **cause}
        intent = QueryIntent(
            intent="field_query", operation="explain", date_from=plan.date_from, date_to=plan.date_to, filters=plan.filters,
            invoices=plan.invoices, language=lang, extras=extras, **options,
        )
        intent.category = category_for(intent.status, intent.difference_fields, intent.operation)
        return intent
    if len(known) > 1:
        if len({_scope(turn) for turn, _kind in known}) > 1:
            return _which(_distinct([turn for turn, _kind in known]), breakdown, lang)
        options = t("or_word", lang).join(type_label(kind, lang) for _turn, kind in known)
        return _clarify(t("memory_which", lang, options=options), lang)

    if named and state.get("last_plan"):
        # A wrong amount for the current date. The answer states the right one first.
        return None
    return _clarify(t("memory_no_amount", lang, amount=aed(abs(Decimal(quoted)))), lang, breakdown, wants_date=True)

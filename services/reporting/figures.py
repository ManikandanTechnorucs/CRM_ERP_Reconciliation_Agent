"""Counts, amounts, and difference types shared by the answers, the summary table, and Excel."""

from __future__ import annotations

import re
from calendar import monthrange
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from services.i18n import t
from services.reconciliation.models import Contribution, SourceRecord
from services.reporting.prep import NO_INVOICE, Period, status_counts
from services.reports.summary import format_count, format_money

MATCHED = "matched"
MISSING_ERP = "missing_erp"
AMOUNT = "amount"
DUPLICATE_ERP = "duplicate_erp"
MISSING_CRM = "missing_crm"
DUPLICATE_CRM = "duplicate_crm"
FIELD = "field"
CROSS_DATE = "cross_date"

# The five agreed difference types are always listed. The others appear only when they occur.
MAIN_TYPES = (MISSING_ERP, AMOUNT, DUPLICATE_ERP, MISSING_CRM, NO_INVOICE)
EXTRA_TYPES = (DUPLICATE_CRM, FIELD, CROSS_DATE)

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_MONTH_NAMES = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
_ERP_ROWS = re.compile(r"\bERP \((\d+) rows\)")
_CRM_ROWS = re.compile(r"\bCRM \((\d+) rows\)")


@dataclass
class LineView:
    """One matched pair, one unmatched record, or one duplicated invoice."""

    line: Contribution
    crm: SourceRecord | None
    erp: SourceRecord | None
    kind: str = ""


@dataclass
class Tally:
    count: int = 0
    crm_count: int = 0
    crm_amount: Decimal = Decimal("0.00")
    erp_count: int = 0
    erp_amount: Decimal = Decimal("0.00")

    def add(self, line: Contribution) -> None:
        self.count += 1
        self.crm_count += line.crm_count
        self.crm_amount += line.crm_amount
        self.erp_count += line.erp_count
        self.erp_amount += line.erp_amount

    @property
    def difference(self) -> Decimal:
        return self.crm_amount - self.erp_amount


def posted_times(line: Contribution, source: str) -> int:
    match = (_ERP_ROWS if source == "erp" else _CRM_ROWS).search(line.remark)
    return int(match.group(1)) if match else 1


def difference_type(line: Contribution, tolerance: Decimal) -> str:
    if line.status == "same_day_match":
        return MATCHED
    if line.status == "missing_in_erp":
        return MISSING_ERP
    if line.status == "missing_in_crm":
        return MISSING_CRM
    if line.status == NO_INVOICE:
        return NO_INVOICE
    if line.status == "duplicate":
        return DUPLICATE_ERP if posted_times(line, "erp") > 1 else DUPLICATE_CRM
    if line.status == "cross_date_match":
        return CROSS_DATE
    return AMOUNT if abs(line.amount_variance) > tolerance else FIELD


def build_views(period: Period, lines: list[Contribution], tolerance: Decimal) -> list[LineView]:
    """Pair each line with its records. The rows of one duplicated invoice become one entry."""
    crm_index = {record.record_id: record for record in [*period.crm, *period.no_invoice]}
    erp_index = {record.record_id: record for record in period.erp}
    views: list[LineView] = []
    duplicates: dict[str, LineView] = {}
    for line in lines:
        crm = crm_index.get(line.crm_record_id or "")
        erp = erp_index.get(line.erp_record_id or "")
        if line.status == "duplicate" and line.invoice_number in duplicates:
            view = duplicates[line.invoice_number]
            view.line = replace(
                view.line,
                crm_count=view.line.crm_count + line.crm_count,
                crm_amount=view.line.crm_amount + line.crm_amount,
                erp_count=view.line.erp_count + line.erp_count,
                erp_amount=view.line.erp_amount + line.erp_amount,
                crm_date=view.line.crm_date or line.crm_date,
                erp_date=view.line.erp_date or line.erp_date,
            )
            view.crm = view.crm or crm
            view.erp = view.erp or erp
            continue
        view = LineView(line, crm, erp, difference_type(line, tolerance))
        if line.status == "duplicate":
            duplicates[line.invoice_number] = view
        views.append(view)
    return views


def tally(views: list[LineView]) -> Tally:
    total = Tally()
    for view in views:
        total.add(view.line)
    return total


def tally_by_type(views: list[LineView]) -> dict[str, Tally]:
    found = {kind: Tally() for kind in (MATCHED, *MAIN_TYPES, *EXTRA_TYPES)}
    for view in views:
        found[view.kind].add(view.line)
    return found


def shown_types(types: dict[str, Tally]) -> list[str]:
    return [*MAIN_TYPES, *(kind for kind in EXTRA_TYPES if types[kind].count)]


def difference_count(views: list[LineView]) -> int:
    return sum(1 for view in views if view.kind != MATCHED)


def type_label(kind: str, lang: str) -> str:
    return t(f"type_{kind}", lang)


def matched_percent(matched: int, total: int) -> str:
    if not total:
        return "0.00%"
    return f"{(Decimal(matched) * 100 / Decimal(total)).quantize(Decimal('0.01'))}%"


def aed(amount: Decimal) -> str:
    sign = "-" if amount < 0 else ""
    return f"{sign}AED {format_money(abs(amount))}"


def difference_text(amount: Decimal, lang: str) -> str:
    """The CRM minus ERP amount, naming the higher side."""
    if amount == 0:
        return aed(amount)
    return f"{aed(amount)} ({t('crm_higher' if amount > 0 else 'erp_higher', lang)})"


def long_date(value: date) -> str:
    return f"{value.day} {_MONTHS[value.month - 1]} {value.year}"


def period_label(start: date, end: date) -> str:
    """30 Dec 2026, December 2026, or 1 Dec 2026 to 7 Dec 2026."""
    if start == end:
        return long_date(start)
    if start.day == 1 and (start.year, start.month) == (end.year, end.month) and end.day == monthrange(end.year, end.month)[1]:
        return f"{_MONTH_NAMES[start.month - 1]} {start.year}"
    return f"{long_date(start)} to {long_date(end)}"


def counted(number: int, noun: str, lang: str) -> str:
    """1 invoice, 8 invoices."""
    form = "one" if number == 1 else "many"
    return f"{format_count(number)} {t('noun_' + noun + '_' + form, lang)}"


def type_list(types: dict[str, Tally], kinds: list[str], lang: str) -> str:
    return ", ".join(f"{type_label(kind, lang)} {format_count(types[kind].count)}" for kind in kinds)


def excluded_reasons(period: Period) -> str:
    return ", ".join(f"{format_count(number)} {status}" for status, number in status_counts(period.excluded))


FACT_COLUMNS = ("fact_metric", "fact_crm", "fact_erp", "fact_difference")


def fact_columns(lang: str) -> list[str]:
    return [t(key, lang) for key in FACT_COLUMNS]


def count_fact(total: Tally, lang: str) -> list[str]:
    return [
        t("fact_transactions", lang),
        format_count(total.crm_count),
        format_count(total.erp_count),
        format_count(total.crm_count - total.erp_count),
    ]


def amount_fact(total: Tally, lang: str) -> list[str]:
    return [
        t("fact_amount", lang),
        format_money(total.crm_amount),
        format_money(total.erp_amount),
        format_money(total.difference),
    ]


def type_fact(kind: str, part: Tally, lang: str) -> list[str]:
    """One difference type and the part of the amount difference it explains."""
    return [
        f"{type_label(kind, lang)} ({format_count(part.count)})",
        format_money(part.crm_amount) if part.crm_count else "-",
        format_money(part.erp_amount) if part.erp_count else "-",
        format_money(part.difference),
    ]


def summary_facts(views: list[LineView], period: Period, kind: str, lang: str) -> list[list[str]]:
    """Only the rows the question asked for."""
    total = tally(views)
    types = tally_by_type(views)
    excluded = [
        t("fact_excluded", lang),
        "-",
        format_count(len(period.excluded)),
        excluded_reasons(period) or "-",
    ]
    if kind == "count":
        return [count_fact(total, lang), *([excluded] if period.excluded else [])]
    if kind == "amount":
        return [amount_fact(total, lang)]
    if kind == "matched":
        matched = types[MATCHED]
        return [
            type_fact(MATCHED, matched, lang),
            [t("fact_match_rate", lang), matched_percent(matched.count, total.crm_count), "-", "-"],
        ]
    breakdown = [type_fact(name, types[name], lang) for name in shown_types(types)]
    if kind == "by_type":
        return [*breakdown, type_fact("total", tally([view for view in views if view.kind != MATCHED]), lang)]
    return [count_fact(total, lang), amount_fact(total, lang), type_fact(MATCHED, types[MATCHED], lang), *breakdown, excluded]


def excluded_note(period: Period, lang: str) -> str:
    if not period.excluded:
        return ""
    return " " + t("excluded_note", lang, items=counted(len(period.excluded), "erp_line", lang), reasons=excluded_reasons(period))


def unchecked_note(period: Period, lang: str) -> str:
    return "" if period.no_invoice_checked else " " + t("no_invoice_unchecked", lang)


def summary_brief(views: list[LineView], label: str, lang: str) -> str:
    """One short line that a later pushback reply can repeat."""
    total = tally(views)
    return t(
        "brief_summary",
        lang,
        label=label,
        crm_count=format_count(total.crm_count),
        crm_amount=aed(total.crm_amount),
        erp_count=format_count(total.erp_count),
        erp_amount=aed(total.erp_amount),
        matched=format_count(sum(1 for view in views if view.kind == MATCHED)),
        difference=aed(total.difference),
    )


def summary_answer(views: list[LineView], period: Period, label: str, kind: str, lang: str, claimed: int | None = None) -> str:
    total = tally(views)
    types = tally_by_type(views)
    matched = types[MATCHED].count
    if kind == "count":
        text = t(
            "answer_count",
            lang,
            label=label,
            crm=counted(total.crm_count, "record", lang),
            erp=counted(total.erp_count, "erp_success", lang),
        )
        return text + excluded_note(period, lang) + unchecked_note(period, lang)
    if kind == "amount":
        return t(
            "answer_amount",
            lang,
            label=label,
            crm=aed(total.crm_amount),
            erp=aed(total.erp_amount),
            difference=difference_text(total.difference, lang),
        ) + unchecked_note(period, lang)
    if kind == "matched":
        text = t(
            "answer_matched",
            lang,
            label=label,
            matched=format_count(matched),
            total=format_count(total.crm_count),
            percent=matched_percent(matched, total.crm_count),
        )
        return corrected(text, matched, claimed, lang) + unchecked_note(period, lang)
    differences = difference_count(views)
    listed = type_list(types, shown_types(types), lang)
    if kind == "by_type":
        text = t("answer_by_type", lang, label=label, n=counted(differences, "difference", lang), types=listed)
        return corrected(text, differences, claimed, lang) + unchecked_note(period, lang)
    text = t(
        "answer_summary",
        lang,
        label=label,
        crm_count=format_count(total.crm_count),
        crm_amount=aed(total.crm_amount),
        erp_count=format_count(total.erp_count),
        erp_amount=aed(total.erp_amount),
        difference=difference_text(total.difference, lang),
        matched=format_count(matched),
        percent=matched_percent(matched, total.crm_count),
        n=format_count(differences),
        types=listed,
        excluded=format_count(len(period.excluded)),
    )
    if kind == "variance":
        text += " " + variance_reason(types, total, lang)
    return text + unchecked_note(period, lang)


def variance_reason(types: dict[str, Tally], total: Tally, lang: str) -> str:
    """Which difference types add up to the amount difference."""
    parts = [
        f"{type_label(kind, lang)} {aed(types[kind].difference)}"
        for kind in shown_types(types)
        if types[kind].difference
    ]
    if not parts:
        return t("variance_none", lang)
    return t("variance_parts", lang, difference=aed(total.difference), parts=", ".join(parts))


def corrected(text: str, actual: int, claimed: int | None, lang: str) -> str:
    """Point out a wrong number in the question instead of accepting it."""
    if claimed is None or claimed == actual:
        return text
    return t("not_claimed", lang, actual=format_count(actual), claimed=format_count(claimed)) + " " + text

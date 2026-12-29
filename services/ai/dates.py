"""Read the dates in a question. Nothing is guessed: impossible or conflicting dates are reported back."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4,
    "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10,
    "nov": 11, "november": 11, "dec": 12, "december": 12,
    "يناير": 1, "فبراير": 2, "مارس": 3, "أبريل": 4, "ابريل": 4, "إبريل": 4, "مايو": 5,
    "يونيو": 6, "يونيه": 6, "يوليو": 7, "يوليه": 7, "أغسطس": 8, "اغسطس": 8, "سبتمبر": 9,
    "أكتوبر": 10, "اكتوبر": 10, "نوفمبر": 11, "ديسمبر": 12,
}
MONTH_PATTERN = "|".join(sorted(MONTHS, key=len, reverse=True))
# These are also names or ordinary words, so alone they need a word such as "in" before them.
_AMBIGUOUS_MONTHS = frozenset({"mar", "march", "may", "april", "june", "jan", "august", "dec", "sep"})
_ORD = r"(?:st|nd|rd|th)?"
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_IDS = re.compile(r"\b(?:CRM-INV|INV|APP|PAY|SAP)-[A-Za-z0-9-]+", re.IGNORECASE)

_PAIR = re.compile(
    rf"\b(?P<a>\d{{1,2}}){_ORD}\s*(?P<join>to|until|till|and|&|vs\.?|versus|-|–|إلى|الى|و)\s*(?P<b>\d{{1,2}}){_ORD}"
    rf"\s+(?:of\s+)?(?P<month>{MONTH_PATTERN})\b\.?(?:[\s,]*\b(?P<year>\d{{4}})\b)?",
    re.IGNORECASE,
)
_ISO = re.compile(r"\b(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})\b")
_NUMERIC = re.compile(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})\b")
_DAY_MONTH = re.compile(
    rf"\b(\d{{1,2}}){_ORD}(?:\s+of)?[\s-]*({MONTH_PATTERN})\b\.?(?:[\s,-]*\b(\d{{4}})\b|-(\d{{2}})\b)?",
    re.IGNORECASE,
)
_MONTH_DAY = re.compile(
    rf"\b({MONTH_PATTERN})\b\.?[\s-]+(?:the\s+)?(\d{{1,2}}){_ORD}\b(?:,?\s*\b(\d{{4}})\b)?",
    re.IGNORECASE,
)
_MONTH_YEAR = re.compile(rf"\b({MONTH_PATTERN})\b\.?,?[\s-]+(20\d{{2}})\b", re.IGNORECASE)
_LONE_MONTH = re.compile(rf"\b({MONTH_PATTERN})\b", re.IGNORECASE)
_MONTH_LEAD = re.compile(r"(?:\b(?:in|for|of|during|this|last|and|to|month)|^)\s*$", re.IGNORECASE)
_YEARS = re.compile(r"\b(20\d{2})\s*(?:to|until|till|-|–|and|through)\s*(20\d{2})\b", re.IGNORECASE)
_YEAR = re.compile(r"\b(?:in|for|of|during|year|all of)\s+(20\d{2})\b", re.IGNORECASE)
_QUARTER = re.compile(r"\bq([1-4])\b(?:\s*(20\d{2})\b)?", re.IGNORECASE)
_COMPARE = re.compile(
    r"\b(compare[ds]?|comparison|versus|vs\.?|against)\b|\bdifference between\s*$|(قارن|مقارنة|مقابل)", re.IGNORECASE
)
_CONFLICT = re.compile(r"\bbut\s+(?:only|just)\b|\b(?:only|just)\s+for\s*$", re.IGNORECASE)
_RANGE_JOIN = re.compile(r"^\s*(?:to|until|till|through|up to|-|–|—|إلى|الى|حتى|لغاية)\s*(?:the\s+)?$", re.IGNORECASE)
_AND_JOIN = re.compile(r"^[\s,]*(?:and|&|و)?\s*(?:for\s+|on\s+)?$", re.IGNORECASE)
_BETWEEN = re.compile(r"\bbetween\b|(بين)", re.IGNORECASE)
_SINCE = re.compile(r"\b(?:since|from)\s*$", re.IGNORECASE)
_ONWARD = re.compile(r"^\s*(?:onwards?|till now|until now|to date|to now)\b", re.IGNORECASE)
_WEEK_OF = re.compile(r"\bweek\s+(?:of|starting|beginning)\s*$", re.IGNORECASE)
_RELATIVE_DAYS = re.compile(r"\bday before yesterday\b|\byesterday\b|\btoday\b|(?:أول أمس|أمس|اليوم)", re.IGNORECASE)
_RELATIVE = re.compile(
    r"\bday before yesterday(?:'?s)?\b|\byesterday(?:'?s)?\b|\btoday(?:'?s)?\b|"
    r"\b(?:last|previous|past|latest)\s+(?:7|seven)(?:\s+days?)?(?:'s)?\b|"
    r"\b(?:last|previous|past|this|current)\s+(?:week|month|quarter)(?:'?s)?\b|"
    r"أول أمس|أمس|اليوم|هذا الأسبوع|الأسبوع الماضي|هذا الشهر|الشهر الماضي",
    re.IGNORECASE,
)

# "And the day before?" moves from the date the conversation is about.
_NEIGHBOUR = re.compile(
    r"\b(?:the\s+)?(?:(?P<back>day before|previous day|prior day)|(?P<next>day after|next day|following day))\b"
    r"(?!\s+(?:yesterday|tomorrow))",
    re.IGNORECASE,
)


@dataclass
class _Found:
    start: int
    end: int
    value: date
    text: str


@dataclass
class DateReading:
    """What the question says about dates, and the text with those dates removed."""

    start: date | None = None
    end: date | None = None
    invalid: str | None = None
    choices: tuple[date, ...] = ()
    compare: tuple[date, date] | None = None
    explicit: bool = False
    masked: str = ""
    spans: list[tuple[int, int]] = field(default_factory=list)

    @property
    def found(self) -> bool:
        return self.start is not None and self.end is not None


def ascii_digits(text: str) -> str:
    return (text or "").translate(_ARABIC_DIGITS)


def safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def month_span(year: int, month: int) -> tuple[date, date]:
    start = date(year, month, 1)
    following = date(year + (month == 12), month % 12 + 1, 1)
    return start, following - timedelta(days=1)


def week_span(day: date) -> tuple[date, date]:
    monday = day - timedelta(days=day.weekday())
    return monday, monday + timedelta(days=6)


def quarter_span(year: int, quarter: int) -> tuple[date, date]:
    first = (quarter - 1) * 3 + 1
    return month_span(year, first)[0], month_span(year, first + 2)[1]


def shift_quarter(today: date, back: int) -> tuple[date, date]:
    index = today.year * 4 + (today.month - 1) // 3 - back
    return quarter_span(index // 4, index % 4 + 1)


def previous_month(today: date) -> tuple[date, date]:
    last = today.replace(day=1) - timedelta(days=1)
    return last.replace(day=1), last


def named_range(name: str, today: date) -> tuple[date, date] | None:
    """A relative period by name, such as last_week."""
    key = (name or "").strip().lower()
    days = {"today": 0, "yesterday": 1, "day_before_yesterday": 2}
    if key in days:
        day = today - timedelta(days=days[key])
        return day, day
    if key in {"last_7_days", "previous_7_days"}:
        return today - timedelta(days=6), today
    if key in {"this_week", "current_week"}:
        return week_span(today)
    if key in {"last_week", "previous_week"}:
        return week_span(today - timedelta(days=7))
    if key in {"this_month", "current_month"}:
        return month_span(today.year, today.month)
    if key in {"last_month", "previous_month"}:
        return previous_month(today)
    if key in {"this_quarter", "current_quarter"}:
        return shift_quarter(today, 0)
    if key in {"last_quarter", "previous_quarter"}:
        return shift_quarter(today, 1)
    return None


def _relative_name(text: str) -> str:
    lowered = text.lower()
    arabic = {
        "أول أمس": "day_before_yesterday", "أمس": "yesterday", "اليوم": "today", "هذا الأسبوع": "this_week",
        "الأسبوع الماضي": "last_week", "هذا الشهر": "this_month", "الشهر الماضي": "last_month",
    }
    if lowered in arabic:
        return arabic[lowered]
    for name, words in (("day_before_yesterday", "day before"), ("yesterday", "yesterday"), ("today", "today")):
        if words in lowered:
            return name
    if re.search(r"\b(7|seven)\b", lowered):
        return "last_7_days"
    unit = next(item for item in ("week", "month", "quarter") if item in lowered)
    return f"{'this' if re.search(r'(this|current)', lowered) else 'last'}_{unit}"


def relative_range(text: str, today: date) -> tuple[date, date] | None:
    match = _RELATIVE.search(text or "")
    return named_range(_relative_name(match.group(0)), today) if match else None


class _Reader:
    def __init__(self, text: str, today: date, day_first: bool, anchor: date | None) -> None:
        self.text = _IDS.sub(lambda match: " " * len(match.group(0)), text)
        self.today = today
        self.day_first = day_first
        self.anchor = anchor
        self.found: list[_Found] = []
        self.invalid: str | None = None
        self.used: list[tuple[int, int]] = []
        self.pair_join = ""
        years = {int(item) for item in re.findall(r"\b(20\d{2})\b", self.text)}
        self.stated_year = years.pop() if len(years) == 1 else None

    def free(self, start: int, end: int) -> bool:
        return all(end <= left or start >= right for left, right in self.used)

    def year_for(self, month: int, day: int) -> int:
        """A missing year comes from the question, then the conversation, then today."""
        if self.stated_year:
            return self.stated_year
        limit = self.today + timedelta(days=45)
        if self.anchor:
            options = [safe_date(self.anchor.year + shift, month, day) for shift in (-1, 0, 1)]
            near = sorted((item for item in options if item and item <= limit), key=lambda item: abs((item - self.anchor).days))
            if near:
                return near[0].year
        this_year = safe_date(self.today.year, month, day)
        return self.today.year - 1 if this_year and this_year > limit else self.today.year

    def add(self, start: int, end: int, year: int | None, month: int, day: int, swap: bool = False) -> None:
        if not self.free(start, end):
            return
        value = None
        if 1 <= month <= 12:
            value = safe_date(year or self.year_for(month, day), month, day)
        if value is None and swap and year:
            value = safe_date(year, day, month)
        shown = self.text[start:end].strip(" ,.-")
        self.used.append((start, end))
        if value is None:
            self.invalid = self.invalid or shown
            return
        self.found.append(_Found(start, end, value, shown))

    def read_days(self) -> None:
        for match in _PAIR.finditer(self.text):
            month = MONTHS[match["month"].lower()]
            year = int(match["year"]) if match["year"] else None
            split = match.start("b")
            self.add(match.start(), match.end("a"), year, month, int(match["a"]))
            self.add(split, match.end(), year, month, int(match["b"]))
        for match in _ISO.finditer(self.text):
            self.add(match.start(), match.end(), int(match[1]), int(match[2]), int(match[3]))
        for match in _NUMERIC.finditer(self.text):
            first, second, year = int(match[1]), int(match[2]), int(match[3])
            day, month = (first, second) if self.day_first else (second, first)
            self.add(match.start(), match.end(), year + 2000 if year < 100 else year, month, day, swap=True)
        for match in _DAY_MONTH.finditer(self.text):
            year = int(match[3]) if match[3] else 2000 + int(match[4]) if match[4] else None
            if match[2] == "may" and int(match[1]) > 31:
                continue
            self.add(match.start(), match.end(), year, MONTHS[match[2].lower()], int(match[1]))
        for match in _MONTH_DAY.finditer(self.text):
            # "may 50 invoices" is a verb, not a date.
            if match[1] in {"may", "march"} and int(match[2]) > 31:
                continue
            self.add(match.start(), match.end(), int(match[3]) if match[3] else None, MONTHS[match[1].lower()], int(match[2]))
        self.found.sort(key=lambda item: item.start)

    def read_months(self) -> tuple[date, date] | None:
        spans: list[tuple[int, date, date]] = []
        for match in _MONTH_YEAR.finditer(self.text):
            if self.free(match.start(), match.end()):
                self.used.append((match.start(), match.end()))
                spans.append((match.start(), *month_span(int(match[2]), MONTHS[match[1].lower()])))
        for match in _LONE_MONTH.finditer(self.text):
            if not self.free(match.start(), match.end()):
                continue
            name = match[1].lower()
            if name in _AMBIGUOUS_MONTHS and not _MONTH_LEAD.search(self.text[: match.start()]):
                continue
            month = MONTHS[name]
            start, end = month_span(self.year_for(month, 1), month)
            self.used.append((match.start(), match.end()))
            spans.append((match.start(), start, end))
        if not spans:
            return None
        return min(item[1] for item in spans), max(item[2] for item in spans)

    def read_years(self) -> tuple[date, date] | None:
        match = _YEARS.search(self.text)
        if match:
            self.used.append(match.span())
            first, last = sorted((int(match[1]), int(match[2])))
            return date(first, 1, 1), date(last, 12, 31)
        match = _QUARTER.search(self.text)
        if match:
            self.used.append(match.span())
            return quarter_span(int(match[2] or self.stated_year or self.today.year), int(match[1]))
        match = _YEAR.search(self.text)
        if match:
            self.used.append((match.start(1), match.end(1)))
            return date(int(match[1]), 1, 1), date(int(match[1]), 12, 31)
        return None

    def relative_days(self) -> list[_Found]:
        days = []
        for match in _RELATIVE_DAYS.finditer(self.text):
            value = named_range(_relative_name(match.group(0)), self.today)
            if value and self.free(*match.span()):
                days.append(_Found(match.start(), match.end(), value[0], match.group(0)))
        return days


def _unique(found: list[_Found]) -> list[_Found]:
    seen: set[date] = set()
    kept = []
    for item in found:
        if item.value not in seen:
            seen.add(item.value)
            kept.append(item)
    return kept


def _combine(reader: _Reader, reading: DateReading, days: list[_Found]) -> None:
    text = reader.text
    first, last = days[0], days[-1]
    if len(days) == 1:
        start = end = first.value
        before, after = text[: first.start], text[first.end :]
        if _WEEK_OF.search(before):
            start, end = week_span(first.value)
        elif _ONWARD.search(after) or re.search(r"\bsince\s*$", before, re.IGNORECASE):
            if _SINCE.search(before) and first.value < reader.today:
                end = reader.today
        reading.start, reading.end = start, end
        return
    ordered = tuple(item.value for item in days)
    between_text = text[first.end : days[1].start]
    compared = any(_COMPARE.search(part) for part in (text[: first.start], between_text, text[last.end :]))
    if len(days) == 2:
        ranged = bool(_RANGE_JOIN.match(between_text)) or bool(_BETWEEN.search(text[: first.start]))
        if re.search(r"\bdifference between\s*(?:the\s+)?$", text[: first.start], re.IGNORECASE):
            ranged = False
        if ranged:
            reading.start, reading.end = min(ordered), max(ordered)
            return
        if compared and not _CONFLICT.search(between_text):
            reading.compare = (ordered[0], ordered[1])
            reading.start, reading.end = min(ordered), max(ordered)
            return
        if _AND_JOIN.match(between_text) and abs((ordered[0] - ordered[1]).days) == 1:
            reading.start, reading.end = min(ordered), max(ordered)
            return
    reading.choices = ordered


def read_dates(text: str, today: date, day_first: bool, anchor: date | None = None) -> DateReading:
    """Resolve the dates in a question. `anchor` is the date the conversation is about."""
    plain = ascii_digits(text)
    reader = _Reader(plain, today, day_first, anchor)
    reading = DateReading()
    reader.read_days()
    reading.invalid = reader.invalid
    days = _unique(reader.found)
    relative = reader.relative_days()
    both = _unique(sorted([*reader.found, *relative], key=lambda item: item.start))
    if len(both) == 2 and relative and _COMPARE.search(reader.text):
        days = both
    if days and not reading.invalid:
        reading.explicit = True
        _combine(reader, reading, days)
    elif not reading.invalid:
        span = reader.read_months() or reader.read_years()
        if span:
            reading.explicit = True
        else:
            span = relative_range(reader.text, today)
            moved = _NEIGHBOUR.search(reader.text) if anchor and span is None else None
            if moved:
                day = anchor + timedelta(days=-1 if moved["back"] else 1)
                span = day, day
                reader.used.append(moved.span())
        if span:
            reading.start, reading.end = span
    reading.spans = [*reader.used, *(match.span() for match in _RELATIVE.finditer(reader.text))]
    masked = list(plain)
    for start, end in reading.spans:
        masked[start:end] = " " * (end - start)
    reading.masked = "".join(masked)
    return reading

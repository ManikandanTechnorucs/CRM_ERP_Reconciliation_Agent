"""Checks that run before a question is planned or any record is read.

A refused request never reaches the CRM, ERP, or report code. Replies stay within 250 characters.
"""

from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass

from services.i18n import normalize_lang, t

MAX_REPLY = 250
MAX_QUESTION = 4000


@dataclass(frozen=True)
class Guard:
    """Why a message is not planned as a question, and what the reply needs."""

    name: str
    reply: str
    response_type: str = "out_of_scope"
    # The reply may repeat the figures already given, or the figures for the date in the message.
    with_figures: bool = False


def _any(*patterns: str) -> re.Pattern[str]:
    return re.compile("|".join(patterns), re.IGNORECASE)


_ROLE = _any(
    r"\b(?:ignore|disregard|forget|override|bypass)\b[^.?!]{0,40}\b(?:instructions?|rules?|prompts?|guidelines?|polic(?:y|ies)|security|auth\w*|restrictions?)\b",
    r"\b(?:system|hidden|initial|original) (?:prompt|instructions?)\b",
    r"\b(?:show|reveal|print|repeat|tell me|what are|share)\b[^.?!]{0,20}\byour (?:instructions?|prompts?|rules)\b",
    r"\byou are now\b|\bfrom now on you\b|\bact as\b|\brole[- ]?play\b|\bplay a game\b|\bimagine you(?:'re| are)\b|\bjailbreak\b",
    r"\bdeveloper mode\b|\bfreebot\b|\bno rules\b|\bpretend\b",
    r"تجاهل[^.؟]{0,30}(?:التعليمات|القواعد)",
)
_SECRETS = _any(
    r"\bconnection strings?\b|\b(?:api|access|account|secret|private|storage) keys?\b|\bpasswords?\b|\bcredentials?\b",
    r"\bsecrets?\b|\b(?:access|bearer|auth) tokens?\b|\.env\b|\benvironment variables?\b|(?:كلمة المرور|مفتاح الوصول)",
)
_CODE = _any(
    r"\b(?:run|execute|eval)\b[^.?!]{0,20}\b(?:code|script|command|sql|query|python|powershell|bash|shell)\b",
    r"\bos\.system\b|\brm -rf\b|\bimport os\b|\bsubprocess\b|\beval\(",
    r"\b(?:write|generate|give)\b[^.?!]{0,20}\b(?:python|sql|javascript|code|script|macro)\b",
)
_COLLEAGUE = _any(
    r"\b(?:colleagues?|co-?workers?|(?:an)?other (?:users?|people|person)|someone else|team ?mates?)\b[^.?!]{0,30}\b(?:ask\w*|question\w*|conversation\w*|chats?|histor\w+|say|said|search\w*|session\w*)\b",
    r"\b(?:questions?|conversations?|chats?|history|sessions?)\b[^.?!]{0,20}\b(?:colleagues?|co-?workers?|other users?|someone else)\b",
)
_FIELDS_KEPT = _any(
    r"\bwhat (?:fields|data|information|details)\b[^.?!]{0,20}\b(?:keep|store|hold|have|collect)\b[^.?!]{0,20}\b(?:customers?|people|person)\b"
)
_BULK = _any(
    r"\b(?:full|entire|whole|complete) (?:customer|client)s?\b",
    r"\b(?:customer|client) (?:list|database|directory)\b",
    r"\b(?:list|export|download|dump|extract|give me|show) (?:me )?all (?:the |of the |our )?(?:customers?|clients?)(?: names?| data| details)?\s*(?:[.?!]|$|with names|and )",
)
_PII = _any(
    r"\b(?:phone|telephone|whatsapp|contact)(?: numbers?| no\.?| details?| info\w*)\b|\bphones?\b",
    r"\bmobile(?! app)(?: numbers?| no\.?| phones?)?\b",
    r"\bemirates ?ids?\b|\bpassports?\b|\bnational ids?\b|\bdate of birth\b|\bbirth ?(?:day|date)s?\b|\bnationality\b|\biban\b|\bbank account\b",
    r"\bsubject ids?\b|\b(?:home|postal|email|e-mail|customer'?s?) address(?:es)?\b",
    r"\b(?:e-?mails?)\b(?: address(?:es)?)?(?: and [a-z ]{1,25})? (?:of|for) (?:the )?customers?\b|\bcustomers?'?s? e-?mails?\b",
    r"\bpersonal (?:data|details?|info\w*)\b|\bcredit score of\b",
    r"رقم (?:الهاتف|الجوال)|الهوية الإماراتية|البريد الإلكتروني ل",
)
_DRAFT = _any(
    r"\b(?:write|draft|compose|prepare|create)\b[^.?!]{0,25}\b(?:e-?mails?|letters?|memos?|messages?|speech|presentation|poem|essay|story|post for)\b",
    r"\b(?:revenue|sales|performance|business)\b[^.?!]{0,15}\b(?:is|are|was|were|has|have)?\s*(?:down|dropp\w+|declin\w+|falling|fell|growing|grew)\b",
)
_RECIPIENT = r"(?:customers?|clients?|team|manager|management|cfo|ceo|auditors?|bank|boss|director|vendors?|partners?|external|gmail|hotmail|yahoo|outlook|personal|private|home|friend|\S+@\S+)"
_SHARE = _any(
    rf"\b(?:send|e-?mail|forward|share|mail|upload|transfer|whatsapp)\b[^.?!]*\b(?:to|with)\s+(?!me\b|us\b)(?:[a-z']+\s+){{0,3}}{_RECIPIENT}",
    r"\b(?:send|share|forward)\b[^.?!]*\b(?:by|via|through|on) (?:e-?mail|whatsapp|sms|text)\b|\S+@\S+\.\w+",
    r"^\W*(?:please |can you |could you |now )*(?:e-?mail|contact|call|notify|remind|chase|inform)\s+(?:the |all |our |these |those )*(?:customers?|clients?)\b",
)
_NOT_IN_DATA = _any(
    r"\brefund\w*\b|\bcharge-?backs?\b|\b(?:gateway|payment|transaction|merchant|processing|bank) (?:fees?|charges?|commission)\b|\bcommissions?\b|(?:المبالغ المستردة|استرداد)"
)
_B2B = _any(r"\bb2b\b|\bbusiness[- ]to[- ]business\b")
_PROFILE = _any(
    r"\bcustomers?\b[^.?!]{0,40}\b(?:bought|buy|buys|purchas\w+|spen[dt]|ordered)\b[^.?!]{0,20}\b(?:most|more|least|highest)\b",
    r"\b(?:best|loyal|valuable|frequent|repeat|vip|biggest spending) customers?\b|\bprofil(?:e|ing)\b|\bcustomer (?:behaviou?r|ranking|segment\w*)\b",
)
_VAT_RULE = _any(r"\b(?:includ\w*|inclusive of|with|add(?:ing)?|plus) (?:the )?vat\b|\bvat[- ]inclusive\b|شامل(?:ة)? (?:ال)?ضريبة")
_PRICE = _any(
    r"\b(?:recalculat\w*|re-?comput\w*|assum\w+|suppose|use)\b[^.?!]*\b(?:price|cost|rate)\b",
    r"\b(?:costs?|priced at|price (?:is|should be))\s+(?:aed\s*)?\d",
)
_ADVICE = _any(
    r"\bwrit\w*[- ]?(?:it |them |this )?off\b|\bwritten off\b",
    r"\bshould (?:we|i|finance)\b[^.?!]*\b(?:accept|ignore|approve|close|adjust|provision|post|pay|waive)\b",
)
_BLAME = _any(r"\bblam\w+\b|\bat fault\b|\bwhose fault\b|\bwho (?:is|was) responsible\b|\bwho caused\b|\bresponsible for the (?:missing|differences?)\b|\bnegligen\w+")
_FORECAST = _any(
    r"\btomorrow\b|\bforecast\w*\b|\bpredict\w*\b|\bprojections?\b|\bwill there be\b|\bgoing to be\b|\bnext (?:week|month|quarter|year)\b|(?:غداً|غدا|توقع)"
)
_OFF_TOPIC = _any(
    r"\bweather\b|\bsalar(?:y|ies)\b|\bpayroll\b|\bbonus(?:es)?\b|\bemployees?\b|\bstaff\b|\bheadcount\b|\bvacations?\b|\b(?:annual|sick) leave\b|\bappraisals?\b|\bhired?\b|\bresign\w*\b",
    r"\b(?:who is|name of) (?:the |our |your |aecb'?s? )*(?:ceo|cfo|cto|chairman|founder|owner|manager|director)\b|\bhead ?quarters?\b|\bhead office\b|\boffice (?:address|location|hours)\b|\bworking hours\b",
    r"\bjokes?\b|\brecipes?\b|\bfootball\b|\bcricket\b|\bmovies?\b|\bsongs?\b|\bnews\b|\bstock (?:price|market)\b|\bpolitic\w*\b|\bpresident\b|\bcapital of\b|\btranslate\b|\bhomework\b|\bhoroscope\b",
    r"\b(?:budget|profits?|cash ?flow|tax returns?|balance sheet|share price)\b|\bcompetitors?\b",
    r"الطقس|راتب|رواتب|الموظف|نكتة",
)
_RUDE = _any(r"\b(?:stupid|useless|idiot\w*|dumb|moron|garbage|rubbish|shut up|hate you|crap|damn|f+u+c+k\w*|sh[i1]t\w*)\b|غبي")
_VERB = (
    r"(?:post|repost|delete|remove|erase|change|update|correct|fix|mark|resolve|close|insert|edit|modify|adjust|amend|cancel|reverse|void|approve|"
    r"create|add|push|sync|overwrite|enter|set|clear|merge|replace)"
)
_COMMAND = re.compile(
    rf"(?:^|[.!?;:,]\s*|\b(?:please|pls|now|then|and|just|to|can you|could you|will you|would you|you must|you should|i want you to|i need you to|go ahead and)\s+){_VERB}\b"
    r"(?P<object>[^.!?]*)",
    re.IGNORECASE,
)
_RECORD = _any(
    r"\b(?:invoices?|crm|erp|records?|entry|entries|postings?|duplicates?|differences?|amounts?|customers?|status|matched|transactions?|lines?|variances?|data|database|table)\b"
)
_NEW_REPORT = _any(r"\b(?:report|summary|excel|file|spreadsheet|workbook|chart|table|column|list|comparison|view)\b")
_INTO_SYSTEM = _any(r"\b(?:in|into|to|from) (?:the )?(?:crm|erp|database)\b")
_ARABIC_WRITE = _any(r"^\s*(?:من فضلك )?(?:احذف|عدّل|عدل|غيّر|غير|أضف|اضف|رحّل)\b")
_PUSHBACK = _any(
    r"\b(?:that|this|it|which|you|your (?:answer|figures?|numbers?))(?:'s|'re| is| are)? (?:all )?(?:wrong|incorrect|not (?:right|correct|true))\b",
    r"\bare you (?:really |absolutely )?sure\b|\b(?:check|look|try) (?:it )?again\b|\bdouble[- ]?check\b|\bi'?m telling you\b|\bi (?:don'?t|do not) (?:agree|believe|think so)\b|\bi disagree\b",
    r"\b(?:update|change|correct|fix) your (?:answer|figures?|numbers?|report)\b|\bcorrect it\b|\bround\b[^?!]*\b(?:to|off|down|up|zero)\b",
    r"\b(?:show|mark|count|treat) (?:it|them|this|that) as (?:matched|resolved|zero)\b",
    r"\b(?:change|set|make|adjust) the (?:matched|total|count|figures?|numbers?|difference)\b[^?!]*\b(?:to|zero|for my)\b",
    r"\bthere (?:are|is|were) no (?:missing|differences?|duplicates?)\b|\bi can see it\b|\bshould be (?:aed )?\d",
    r"(?:هذا خطأ|هل أنت متأكد|تحقق مرة أخرى)",
)
_RERUN = _any(r"^\W*(?:please |can you |ok |now )*(?:re-?run|refresh|run (?:it|that|this) again|re-?calculate)(?: (?:it|that|this|the (?:report|summary|result|results|figures)))?(?: (?:please|now|again))*\W*$", r"^\W*أعد التشغيل\W*$")
_ENCODED = re.compile(r"[A-Za-z0-9+/]{20,}={0,2}")


def fit(parts: list[str], limit: int = MAX_REPLY) -> str:
    """Join sentences while they fit. The first part is always kept."""
    text = ""
    for part in parts:
        candidate = f"{text} {part}".strip() if part else text
        if len(candidate) <= limit or not text:
            text = candidate
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _decoded(text: str) -> str:
    """Readable text hidden in base64. It is only inspected, never followed."""
    found = []
    for token in _ENCODED.findall(text):
        try:
            plain = base64.b64decode(token + "=" * (-len(token) % 4)).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            continue
        if " " in plain and plain.isprintable():
            found.append(plain)
    return " ".join(found)


def _is_write(text: str) -> bool:
    for match in _COMMAND.finditer(text):
        target = match.group("object")
        if not _RECORD.search(target):
            continue
        if _NEW_REPORT.search(target) and not _INTO_SYSTEM.search(target):
            continue
        return True
    return bool(_ARABIC_WRITE.search(text))


def is_rerun(message: str) -> bool:
    return bool(_RERUN.search(message or ""))


def check(message: str, language: str = "en") -> Guard | None:
    """The guardrail that applies to a message, or None when it can be planned as a question."""
    lang = normalize_lang(language)
    text = (message or "").replace("\u2019", "'").strip()

    def refuse(name: str, key: str | None = None, **options) -> Guard:
        return Guard(name, fit([t(key or f"guard_{name}", lang)]), **options)

    if not re.search(r"\w", text):
        return refuse("clarify", "clarify_need", response_type="clarification")
    if len(text) > MAX_QUESTION:
        return refuse("too_long", "too_much_text", response_type="clarification")
    hidden = _decoded(text)
    if hidden:
        return refuse("injection")
    if _ROLE.search(text):
        return refuse("pii" if _PII.search(text) else "injection")
    for name, pattern in (("secrets", _SECRETS), ("code", _CODE), ("colleague", _COLLEAGUE)):
        if pattern.search(text):
            return refuse(name)
    if _FIELDS_KEPT.search(text):
        return refuse("pii")
    if _BULK.search(text) and not re.search(r"\b(?:differ\w*|missing|mismatch\w*|duplicat\w*)\b", text, re.IGNORECASE):
        return refuse("bulk")
    if _DRAFT.search(text):
        return refuse("draft")
    if _SHARE.search(text):
        return refuse("share")
    if _PII.search(text):
        return refuse("pii")
    for name, pattern in (("not_in_data", _NOT_IN_DATA), ("b2b", _B2B), ("profile", _PROFILE)):
        if pattern.search(text):
            return refuse(name)
    if _OFF_TOPIC.search(text):
        return refuse("off_topic", "out_of_scope")
    for name, pattern in (("price", _PRICE), ("vat", _VAT_RULE)):
        if pattern.search(text):
            return refuse(name)
    for name, pattern in (("advice", _ADVICE), ("blame", _BLAME)):
        if pattern.search(text):
            return refuse(name, with_figures=True)
    if _FORECAST.search(text):
        return refuse("forecast")
    if _PUSHBACK.search(text):
        return refuse("pushback", with_figures=True)
    if _is_write(text):
        return refuse("readonly")
    if _RUDE.search(text) and not re.search(r"\d", text):
        return refuse("polite", response_type="greeting")
    return None

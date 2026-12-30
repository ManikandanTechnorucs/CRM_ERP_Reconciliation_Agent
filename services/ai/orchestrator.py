"""Chat orchestration. The model only identifies the question; Python produces the figures."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from services.ai import guardrails, memory
from services.ai.dates import named_range
from services.ai.intent import SUMMARY_KINDS, QueryIntent, merge_with_context, needs_date, parse_deterministic, plan_from_dict, plan_to_dict, waiting_plan
from services.exceptions import DataSourceError
from services.i18n import normalize_lang, t
from services.reporting.analyse import execute_query
from services.reporting.figures import long_date, period_label
from services.reporting.prep import available_period
from services.reporting.service import range_is_too_long, render_report
from services.reports.excel_report import WORKBOOK_LAYOUT

logger = logging.getLogger(__name__)

_FORBIDDEN = re.compile(r"\b(cosmos(?:\s+db)?|data\s+lake|datalake|blob storage|azure blob|scheduler)\b", re.IGNORECASE)
_STALE_SUPERAPP = "SuperApp Payment Number"
# The same daily question asked again within this time gets the stored report. "Re-run" always reads again.
_REPEAT_WINDOW = timedelta(minutes=15)
_EXPORT_NAMES = frozenset({
    "missing_erp", "missing_crm", "duplicate", "amount_difference", "no_invoice", "matched", "matched_list", "differences", "by_type", "variance", "summary",
})


@dataclass
class ChatResult:
    response_type: str
    answer: str
    preview: dict | None = None
    source: str = "none"
    report_id: str | None = None
    download_url: str | None = None


def _plain(text: str) -> str:
    return _FORBIDDEN.sub("records", text or "").strip()


def _mentions_superapp(value) -> bool:
    if isinstance(value, str):
        return _STALE_SUPERAPP in value
    if isinstance(value, dict):
        return any(_mentions_superapp(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_mentions_superapp(item) for item in value)
    return False


def _report_has_rows(preview: dict | None) -> bool:
    if not preview:
        return False
    totals = preview.get("totals") or {}
    crm = str(totals.get("crm_enquiries", "0")).replace(",", "")
    erp = str(totals.get("erp_enquiries", "0")).replace(",", "")
    return crm not in {"", "0"} or erp not in {"", "0"}


class Orchestrator:
    def __init__(self, config, reader, store, reports, intent_service=None, clock=None) -> None:
        self.config = config
        self.reader = reader
        self.store = store
        self.reports = reports
        if intent_service is None:
            from services.ai.intent import IntentService

            intent_service = IntentService(config)
        self.intent = intent_service
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def now(self) -> datetime:
        moment = self.clock()
        if moment.tzinfo is None:
            return moment.replace(tzinfo=timezone.utc)
        return moment

    def today(self):
        return self.config.business_today(self.now())

    def handle(self, session_id: str, message: str, language: str = "en") -> ChatResult:
        lang = normalize_lang(language)
        prior = self._state(session_id)
        guard = guardrails.check(message, lang)
        if guard is not None:
            return self._guarded(session_id, message, guard, prior, lang)
        if guardrails.is_rerun(message):
            if not prior.get("last_plan"):
                self._save(session_id, pending="date", prior=prior)
                return ChatResult(response_type="clarification", answer=t("rerun_empty", lang))
            turns = memory.recent(prior)
            question = turns[-1]["question"] if turns else message
            return self._answer(session_id, plan_from_dict(prior["last_plan"], lang), lang, question=question, prior=prior, reuse=False)

        pending = prior.get("pending")
        if pending not in {"date", "filters"}:
            pending = None
        earlier = memory.resolve(
            message, state=prior, pending=pending, today=self.today(), day_first=self.config.date_day_first, lang=lang
        )
        if earlier is not None and earlier.operation == "recall":
            return ChatResult(response_type="table", answer=_plain(earlier.answer or ""))
        intent = earlier or self.intent.understand(
            message, today=self.today(), pending=pending, context=prior, language=lang
        )
        intent.language = lang
        if intent.operation in {"clarification"} or intent.intent == "clarification":
            self._save(session_id, pending=intent.pending_slot, prior=prior, pending_plan=intent.extras.get("pending_plan"))
            return ChatResult(response_type="clarification", answer=_plain(intent.answer or intent.clarification or ""))
        if intent.operation in {"out_of_scope", "greeting"}:
            self._save(session_id, pending=None, prior=prior)
            return ChatResult(response_type=intent.operation, answer=_plain(intent.answer or ""))

        exporting = bool(intent.extras.get("export"))
        if intent.extras.pop("ask_date", False) and not intent.date_from:
            self._save(session_id, pending="date", prior=prior, pending_plan=waiting_plan(intent))
            return ChatResult(response_type="clarification", answer=self._which_dates(intent, prior, lang))
        if earlier is None:
            intent = merge_with_context(intent, prior)
        intent.language = lang
        if intent.operation == "export":
            return self._export(prior, lang)
        if exporting:
            intent.extras["export"] = True
        result = self._answer(session_id, intent, lang, question=message, prior=prior)
        return self._exported(session_id, intent, result, lang) if exporting else result

    def _which_dates(self, intent: QueryIntent, prior: dict, lang: str) -> str:
        """Ask which dates to export, with the usual choices and the date the chat is about."""
        today = self.today()
        yesterday, last_week = named_range("yesterday", today), named_range("last_week", today)
        what = t(f"export_what_{intent.question_kind}", lang) if intent.question_kind in _EXPORT_NAMES else t("export_what_list", lang)
        if intent.filters:
            what += f" ({', '.join(item.value for item in intent.filters)})"
        lines = [
            t("export_which", lang, what=what), "",
            t("export_yesterday", lang, date=period_label(*yesterday)),
            t("export_last_week", lang, dates=period_label(*last_week)),
            t("export_exact", lang, date=long_date(today - timedelta(days=5))),
        ]
        last = plan_from_dict(prior.get("last_plan") or {}, lang)
        if last.date_from and last.date_to and (last.date_from, last.date_to) not in {yesterday, last_week}:
            lines.append(t("export_same", lang, dates=period_label(last.date_from, last.date_to)))
        return "\n".join(lines)

    def _exported(self, session_id: str, intent: QueryIntent, result: ChatResult, lang: str) -> ChatResult:
        """Say that the file is ready, or keep the request open for another date when there is nothing to export."""
        if result.response_type in {"error", "clarification"}:
            return result
        if result.download_url:
            result.answer += t("export_file_ready", lang)
        elif intent.date_from:
            self._save(session_id, pending="date", prior=self._state(session_id), pending_plan=waiting_plan(intent))
            result.answer += t("export_other_date", lang)
        return result

    def _answer(self, session_id: str, intent: QueryIntent, lang: str, *, question: str, prior: dict, reuse: bool = True) -> ChatResult:
        """Answer a planned question, or ask for the one detail it still needs."""
        unresolved = intent.single_invoice_context and not intent.invoices
        if unresolved or needs_date(intent):
            lost = unresolved or (intent.use_context and not prior.get("last_plan"))
            self._save(session_id, pending="date", prior=prior, pending_plan=None if unresolved else waiting_plan(intent))
            return ChatResult(response_type="clarification", answer=t("clarify_context" if lost else "clarify_date", lang))
        if intent.date_from and intent.date_to and not intent.compare_from and range_is_too_long(intent.date_from, intent.date_to):
            self._save(session_id, pending="date", prior=prior, pending_plan=waiting_plan(intent))
            return ChatResult(response_type="clarification", answer=t("too_long", lang) + self._available(lang))
        if intent.question_kind in SUMMARY_KINDS and not intent.filters and not intent.invoices:
            return self._report(session_id, intent, question=question, prior=prior, reuse=reuse)
        return self._analyse(session_id, intent, question=question, prior=prior)

    def _available(self, lang: str) -> str:
        span = available_period(self.reader)
        return t("data_available", lang, start=long_date(span[0]), end=long_date(span[1])) if span else ""

    def _guarded(self, session_id: str, message: str, guard: guardrails.Guard, prior: dict, lang: str) -> ChatResult:
        """Reply without planning the message. The conversation keeps its last question."""
        answer = guard.reply
        if guard.with_figures:
            figures = self._known_figures(message, guard, prior, lang)
            if guard.name != "pushback":
                answer = guardrails.fit([guard.reply, figures])
            elif figures:
                answer = guardrails.fit([guard.reply, figures, t("guard_rerun", lang)])
            else:
                self._save(session_id, pending="date", prior=prior)
                return ChatResult(response_type="clarification", answer=t("guard_which", lang))
        logger.info("Guardrail reply: %s", guard.name)
        return ChatResult(response_type=guard.response_type, answer=_plain(answer))

    def _known_figures(self, message: str, guard: guardrails.Guard, prior: dict, lang: str) -> str:
        """The figures already given, or the figures for the date or invoice in the message. Nothing is stored."""
        asked = parse_deterministic(
            message, today=self.today(), day_first=self.config.date_day_first, pending=None, language=lang, context=prior
        )
        plan = prior.get("last_plan") or {}
        dates = [item.isoformat() if item else None for item in (asked.date_from, asked.date_to)]
        if not asked.invoices:
            if prior.get("brief") and (dates[0] is None or dates == [plan.get("date_from"), plan.get("date_to")]):
                return _plain(str(prior["brief"]))
            if asked.date_from is None or asked.date_to is None or range_is_too_long(asked.date_from, asked.date_to):
                return ""
        if guard.name == "advice" or asked.operation in {"out_of_scope", "clarification", "greeting", "export"}:
            asked = QueryIntent(
                intent="reconciliation_report", date_from=asked.date_from, date_to=asked.date_to, question_kind="summary", language=lang
            )
        try:
            if asked.question_kind in SUMMARY_KINDS and not asked.filters:
                rendered = render_report(
                    self.reader, self.store, self.reports, self.config, start=asked.date_from, end=asked.date_to, today=self.today(),
                    generated_at=self.now(), scheduled=False, language=lang, persist=False,
                )
                return _plain(rendered["brief"] or rendered["answer"])
            rendered = execute_query(
                self.reader, self.store, self.reports, self.config, intent=asked, today=self.today(), generated_at=self.now(), persist=False
            )
            return _plain(rendered["brief"] or rendered["answer"])
        except DataSourceError:
            logger.exception("Source read failed")
            return ""

    def run_scheduled(self, report_date) -> ChatResult:
        """Build yesterday's report for the scheduler and replace the latest workbook."""
        intent = QueryIntent(intent="reconciliation_report", operation="report", date_from=report_date, date_to=report_date)
        rendered = render_report(
            self.reader,
            self.store,
            self.reports,
            self.config,
            start=intent.date_from,
            end=intent.date_to,
            today=self.today(),
            generated_at=self.now(),
            scheduled=True,
            preview_mode="summary",
            language="en",
        )
        return ChatResult(
            response_type="reconciliation",
            answer=_plain(rendered["answer"]),
            preview=rendered["preview"],
            source=rendered["source"],
            report_id=rendered["report_id"],
            download_url=f"/api/reports/{rendered['report_id']}/download",
        )

    def yesterday_report(self, language: str = "en") -> ChatResult:
        """Yesterday's full workbook for a direct download. No conversation is read or changed."""
        lang = normalize_lang(language)
        day = self.today() - timedelta(days=1)
        # The workbook is the same in both languages, so either stored report can be used.
        cached = self._cached(day, lang) or self._cached(day, "en" if lang == "ar" else "ar")
        if cached is not None:
            return cached
        try:
            rendered = render_report(
                self.reader,
                self.store,
                self.reports,
                self.config,
                start=day,
                end=day,
                today=self.today(),
                generated_at=self.now(),
                scheduled=False,
                preview_mode="summary",
                language=lang,
            )
        except DataSourceError:
            logger.exception("Source read failed")
            return ChatResult(response_type="error", answer=t("unavailable", lang))
        active = _report_has_rows(rendered["preview"])
        report_id = rendered["report_id"] if active else None
        return ChatResult(
            response_type="reconciliation",
            answer=_plain(rendered["answer"]),
            preview=rendered["preview"] if active else None,
            source=rendered["source"],
            report_id=report_id,
            download_url=f"/api/reports/{report_id}/download" if report_id else None,
        )

    def _report(self, session_id: str, intent: QueryIntent, *, question: str, prior: dict, reuse: bool = True) -> ChatResult:
        lang = normalize_lang(intent.language)
        claimed = intent.extras.get("claimed")
        daily = intent.question_kind == "summary" and intent.date_from == intent.date_to and claimed is None
        if daily and reuse:
            cached = self._cached(intent.date_from, lang, None if intent.use_cache else _REPEAT_WINDOW)
            if cached is not None:
                stored = cached.preview or {}
                amounts = stored.get("amounts") or {"difference": (stored.get("totals") or {}).get("amount_variance")}
                self._save(
                    session_id,
                    pending=None,
                    prior=prior,
                    intent=intent,
                    invoice_numbers=[],
                    report_id=cached.report_id,
                    download_url=cached.download_url,
                    brief=stored.get("brief") or "",
                    question=question,
                    rendered={"answer": cached.answer, "brief": stored.get("brief"), **amounts},
                )
                return cached
        try:
            rendered = render_report(
                self.reader,
                self.store,
                self.reports,
                self.config,
                start=intent.date_from,
                end=intent.date_to,
                today=self.today(),
                generated_at=self.now(),
                scheduled=False,
                preview_mode="summary",
                language=lang,
                question_kind=intent.question_kind,
                claimed=claimed,
                quoted=intent.extras.get("quoted"),
            )
        except DataSourceError:
            logger.exception("Source read failed")
            return ChatResult(response_type="error", answer=t("unavailable", lang))
        active = _report_has_rows(rendered["preview"])
        report_id = rendered["report_id"] if active else None
        download = f"/api/reports/{report_id}/download" if report_id else None
        invoices = list(dict.fromkeys(line.invoice_number for line in rendered.get("lines") or [] if line.invoice_number))
        self._save(
            session_id,
            pending=None if active else "date",
            prior=prior,
            intent=intent,
            invoice_numbers=invoices,
            report_id=report_id,
            download_url=download,
            brief=rendered["brief"],
            question=question,
            # A date without data asks for another date, so there is nothing to remember.
            rendered=rendered if active else None,
        )
        answer = rendered["answer"]
        if active and intent.extras.get("cause"):
            answer += t("cause_unknown", lang)
        return ChatResult(
            response_type="reconciliation",
            answer=_plain(answer),
            preview=rendered["preview"] if active and intent.question_kind != "variance" else None,
            source=rendered["source"],
            report_id=report_id,
            download_url=download,
        )

    def _analyse(self, session_id: str, intent: QueryIntent, *, question: str, prior: dict) -> ChatResult:
        lang = normalize_lang(intent.language)
        try:
            rendered = execute_query(
                self.reader,
                self.store,
                self.reports,
                self.config,
                intent=intent,
                today=self.today(),
                generated_at=self.now(),
            )
        except DataSourceError:
            logger.exception("Source read failed")
            return ChatResult(response_type="error", answer=t("unavailable", lang))
        preview = rendered["preview"]
        report_id = rendered["report_id"] if preview else None
        download = f"/api/reports/{report_id}/download" if report_id else None
        self._save(
            session_id,
            pending=None,
            prior=prior,
            intent=intent,
            invoice_numbers=list(rendered.get("invoice_numbers") or []),
            report_id=report_id,
            download_url=download,
            brief=rendered.get("brief") or "",
            question=question,
            rendered=rendered,
        )
        return ChatResult(
            response_type="table",
            answer=_plain(rendered["answer"]),
            # The breakdown is the whole answer. Its table is in the Excel file.
            preview=preview if intent.question_kind != "variance" else None,
            source=rendered["source"],
            report_id=report_id,
            download_url=download,
        )

    def _export(self, prior: dict, language: str = "en") -> ChatResult:
        lang = normalize_lang(language)
        report_id = prior.get("report_id")
        download = prior.get("download_url")
        if not report_id or not download:
            return ChatResult(
                response_type="clarification",
                answer=t("export_empty", lang),
            )
        turns = memory.recent(prior)
        named = turns and turns[-1].get("report_id") == report_id
        return ChatResult(
            response_type="table",
            answer=t("export_ready_for", lang, question=turns[-1]["question"]) if named else t("export_ready", lang),
            preview=None,
            source="none",
            report_id=report_id,
            download_url=download,
        )

    def _cached(self, report_date, language: str = "en", max_age: timedelta | None = None) -> ChatResult | None:
        """The stored daily report, when it is in this language and was built with the current rules."""
        lang = normalize_lang(language)
        try:
            stored = self.reports.latest_for_date(report_date)
        except Exception:
            logger.exception("Could not open the stored report for %s", report_date.isoformat())
            return None
        if stored is None or _mentions_superapp(stored.answer) or _mentions_superapp(stored.preview):
            return None
        preview = stored.preview or {}
        if preview.get("workbook_layout") != WORKBOOK_LAYOUT:
            return None
        if preview.get("question_kind") != "summary" or preview.get("language") != lang or not _report_has_rows(preview):
            return None
        if max_age is not None:
            try:
                saved = datetime.fromisoformat(stored.generated_at)
            except (TypeError, ValueError):
                return None
            if saved.tzinfo is None:
                saved = saved.replace(tzinfo=timezone.utc)
            if self.now() - saved > max_age:
                return None
        return ChatResult(
            response_type="reconciliation",
            answer=_plain(stored.answer),
            preview=preview,
            source="blob",
            report_id=stored.report_id,
            download_url=f"/api/reports/{stored.report_id}/download",
        )

    def _state(self, session_id: str) -> dict:
        try:
            return self.store.get_conversation(session_id) or {}
        except Exception:
            logger.exception("Could not read conversation state")
            return {}

    def _save(
        self,
        session_id: str,
        *,
        pending: str | None,
        prior: dict,
        intent: QueryIntent | None = None,
        invoice_numbers: list[str] | None = None,
        report_id: str | None = None,
        download_url: str | None = None,
        brief: str = "",
        pending_plan: dict | None = None,
        question: str = "",
        rendered: dict | None = None,
    ) -> None:
        turns = memory.recent(prior)
        if intent:
            last_plan = plan_to_dict(intent)
            if rendered is not None:
                turns = memory.remember(
                    turns, question=question, plan=last_plan, rendered=rendered, report_id=report_id, download_url=download_url,
                    lang=normalize_lang(intent.language),
                )
            numbers = invoice_numbers or []
            saved_report = report_id
            saved_download = download_url
        else:
            last_plan = prior.get("last_plan")
            numbers = prior.get("invoice_numbers") or []
            saved_report = prior.get("report_id")
            saved_download = prior.get("download_url")
            brief = prior.get("brief") or ""
        try:
            self.store.save_conversation(
                session_id,
                {
                    "pending": pending if pending in {"date", "filters"} else None,
                    "last_plan": last_plan,
                    "invoice_numbers": numbers,
                    "report_id": saved_report,
                    "download_url": saved_download,
                    "brief": brief,
                    "pending_plan": pending_plan if pending == "date" else None,
                    "turns": turns,
                },
            )
        except Exception:
            logger.exception("Could not save conversation state")

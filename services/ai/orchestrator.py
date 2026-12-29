"""Chat orchestration. The model only identifies the question; Python produces the figures."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from services.ai import guardrails
from services.ai.intent import SUMMARY_KINDS, QueryIntent, merge_with_context, needs_date, parse_deterministic, plan_from_dict, plan_to_dict
from services.exceptions import DataSourceError
from services.i18n import normalize_lang, t
from services.reporting.analyse import execute_query
from services.reporting.figures import long_date
from services.reporting.prep import available_period
from services.reporting.service import range_is_too_long, render_report

logger = logging.getLogger(__name__)

_FORBIDDEN = re.compile(r"\b(cosmos(?:\s+db)?|data\s+lake|datalake|blob storage|azure blob|scheduler)\b", re.IGNORECASE)
_STALE_SUPERAPP = "SuperApp Payment Number"
# The same daily question asked again within this time gets the stored report. "Re-run" always reads again.
_REPEAT_WINDOW = timedelta(minutes=15)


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
            return self._answer(session_id, plan_from_dict(prior["last_plan"], lang), lang, reuse=False)

        pending = prior.get("pending")
        if pending not in {"date", "filters"}:
            pending = None
        intent = self.intent.understand(
            message, today=self.today(), pending=pending, context=prior, language=lang
        )
        intent.language = lang
        if intent.operation in {"clarification"} or intent.intent == "clarification":
            self._save(session_id, pending=intent.pending_slot, prior=prior, pending_plan=intent.extras.get("pending_plan"))
            return ChatResult(response_type="clarification", answer=_plain(intent.answer or intent.clarification or ""))
        if intent.operation in {"out_of_scope", "greeting"}:
            self._save(session_id, pending=None, prior=prior)
            return ChatResult(response_type=intent.operation, answer=_plain(intent.answer or ""))

        intent = merge_with_context(intent, prior)
        intent.language = lang
        if intent.operation == "export":
            return self._export(prior, lang)
        return self._answer(session_id, intent, lang, prior=prior)

    def _answer(self, session_id: str, intent: QueryIntent, lang: str, *, prior: dict | None = None, reuse: bool = True) -> ChatResult:
        """Answer a planned question, or ask for the one detail it still needs."""
        prior = prior or {}
        unresolved = intent.single_invoice_context and not intent.invoices
        if unresolved or needs_date(intent):
            lost = unresolved or (intent.use_context and not prior.get("last_plan"))
            self._save(session_id, pending="date", prior=prior, pending_plan=None if unresolved else plan_to_dict(intent))
            return ChatResult(response_type="clarification", answer=t("clarify_context" if lost else "clarify_date", lang))
        if intent.date_from and intent.date_to and not intent.compare_from and range_is_too_long(intent.date_from, intent.date_to):
            self._save(session_id, pending="date", prior=prior, pending_plan=plan_to_dict(intent))
            return ChatResult(response_type="clarification", answer=t("too_long", lang) + self._available(lang))
        if intent.question_kind in SUMMARY_KINDS and not intent.filters and not intent.invoices:
            return self._report(session_id, intent, reuse=reuse)
        return self._analyse(session_id, intent)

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

    def _report(self, session_id: str, intent: QueryIntent, *, reuse: bool = True) -> ChatResult:
        lang = normalize_lang(intent.language)
        claimed = intent.extras.get("claimed")
        daily = intent.question_kind == "summary" and intent.date_from == intent.date_to and claimed is None
        if daily and reuse:
            cached = self._cached(intent.date_from, lang, None if intent.use_cache else _REPEAT_WINDOW)
            if cached is not None:
                self._save(
                    session_id,
                    pending=None,
                    prior={},
                    intent=intent,
                    invoice_numbers=[],
                    report_id=cached.report_id,
                    download_url=cached.download_url,
                    brief=(cached.preview or {}).get("brief") or "",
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
            prior={},
            intent=intent,
            invoice_numbers=invoices,
            report_id=report_id,
            download_url=download,
            brief=rendered["brief"],
        )
        answer = rendered["answer"]
        if active and intent.extras.get("cause"):
            answer += t("cause_unknown", lang)
        return ChatResult(
            response_type="reconciliation",
            answer=_plain(answer),
            preview=rendered["preview"] if active else None,
            source=rendered["source"],
            report_id=report_id,
            download_url=download,
        )

    def _analyse(self, session_id: str, intent: QueryIntent) -> ChatResult:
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
            prior={},
            intent=intent,
            invoice_numbers=list(rendered.get("invoice_numbers") or []),
            report_id=report_id,
            download_url=download,
            brief=rendered.get("brief") or "",
        )
        return ChatResult(
            response_type="table",
            answer=_plain(rendered["answer"]),
            preview=preview,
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
        return ChatResult(
            response_type="table",
            answer=t("export_ready", lang),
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
    ) -> None:
        if intent:
            last_plan = plan_to_dict(intent)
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
                },
            )
        except Exception:
            logger.exception("Could not save conversation state")

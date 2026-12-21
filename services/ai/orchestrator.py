"""Chat orchestration. The model only identifies the question; Python produces the figures."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from services.ai.intent import QueryIntent, merge_with_context, plan_to_dict
from services.exceptions import DataSourceError
from services.i18n import normalize_lang, t
from services.reporting.analyse import execute_query
from services.reporting.service import default_recent_range, range_is_too_long, render_report

logger = logging.getLogger(__name__)

_FORBIDDEN = re.compile(r"\b(cosmos(?:\s+db)?|data\s+lake|datalake|blob storage|azure blob|scheduler)\b", re.IGNORECASE)
_STALE_SUPERAPP = "SuperApp Payment Number"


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
        pending = prior.get("pending")
        if pending not in {"date", "filters"}:
            pending = None
        intent = self.intent.understand(
            message, today=self.today(), pending=pending, context=prior, language=lang
        )
        intent.language = lang
        if intent.operation in {"clarification"} or intent.intent == "clarification":
            self._save(session_id, pending=intent.pending_slot, prior=prior)
            return ChatResult(response_type="clarification", answer=_plain(intent.answer or intent.clarification or ""))
        if intent.operation in {"out_of_scope", "greeting"}:
            self._save(session_id, pending=None, prior=prior)
            return ChatResult(response_type=intent.operation, answer=_plain(intent.answer or ""))

        intent = merge_with_context(intent, prior)
        intent.language = lang
        if intent.operation == "export":
            return self._export(prior, lang)
        if (
            intent.use_context
            and not prior.get("last_plan")
            and not intent.filters
            and not intent.invoices
            and intent.date_from is None
        ):
            question = t("clarify_context", lang)
            self._save(session_id, pending="filters", prior=prior)
            return ChatResult(response_type="clarification", answer=question)
        if intent.date_from is None or intent.date_to is None:
            if intent.operation == "report":
                self._save(session_id, pending="date", prior=prior)
                return ChatResult(
                    response_type="clarification",
                    answer=t("clarify_date", lang),
                )
            start, end = default_recent_range(self.today(), self.config.retention_days)
            intent.date_from = start
            intent.date_to = end
        if range_is_too_long(intent.date_from, intent.date_to):
            return ChatResult(response_type="clarification", answer=t("too_long", lang))

        if self._plain_report(intent):
            return self._report(session_id, intent)
        return self._analyse(session_id, intent)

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

    def _plain_report(self, intent: QueryIntent) -> bool:
        return (
            intent.operation == "report"
            and not intent.filters
            and not intent.invoices
            and not intent.status
            and not intent.difference_fields
        )

    def _report(self, session_id: str, intent: QueryIntent) -> ChatResult:
        lang = normalize_lang(intent.language)
        if intent.use_cache and intent.date_from == intent.date_to:
            cached = self._cached(intent.date_from, lang)
            if cached is not None:
                self._save(
                    session_id,
                    pending=None,
                    prior={},
                    intent=intent,
                    invoice_numbers=[],
                    report_id=cached.report_id,
                    download_url=cached.download_url,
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
            )
        except DataSourceError:
            logger.exception("Source read failed")
            return ChatResult(response_type="error", answer=t("unavailable", lang))
        active = _report_has_rows(rendered["preview"])
        report_id = rendered["report_id"] if active else None
        download = f"/api/reports/{rendered['report_id']}/download" if active else None
        invoices = list(dict.fromkeys(line.invoice_number for line in rendered.get("lines") or []))
        self._save(
            session_id,
            pending=None,
            prior={},
            intent=intent,
            invoice_numbers=invoices,
            report_id=report_id,
            download_url=download,
        )
        return ChatResult(
            response_type="reconciliation",
            answer=_plain(rendered["answer"]),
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

    def _cached(self, report_date, language: str = "en") -> ChatResult | None:
        lang = normalize_lang(language)
        try:
            stored = self.reports.latest_for_date(report_date)
        except Exception:
            logger.exception("Could not open the stored report for %s", report_date.isoformat())
            return None
        if stored is None or _mentions_superapp(stored.answer) or _mentions_superapp(stored.preview):
            return None
        # Cached English narrations: rebuild answer for Arabic sessions.
        preview = stored.preview if _report_has_rows(stored.preview) else None
        report_id = stored.report_id if preview else None
        answer = stored.answer
        if lang == "ar" and preview is not None:
            # Prefer a fresh localized narration when possible by re-running render without cache.
            return None
        return ChatResult(
            response_type="reconciliation",
            answer=_plain(answer),
            preview=preview,
            source="blob",
            report_id=report_id,
            download_url=f"/api/reports/{stored.report_id}/download" if report_id else None,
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
    ) -> None:
        if intent and intent.date_from:
            last_plan = plan_to_dict(intent)
            numbers = invoice_numbers or []
            saved_report = report_id
            saved_download = download_url
        else:
            last_plan = prior.get("last_plan")
            numbers = prior.get("invoice_numbers") or []
            saved_report = prior.get("report_id")
            saved_download = prior.get("download_url")
        try:
            self.store.save_conversation(
                session_id,
                {
                    "pending": pending if pending in {"date", "filters"} else None,
                    "last_plan": last_plan,
                    "invoice_numbers": numbers,
                    "report_id": saved_report,
                    "download_url": saved_download,
                },
            )
        except Exception:
            logger.exception("Could not save conversation state")

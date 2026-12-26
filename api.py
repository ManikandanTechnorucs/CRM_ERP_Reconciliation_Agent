"""FastAPI entry point for the CRM-ERP reconciliation agent."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from config import Config
from services.bootstrap import AppContext, build_context
from services.exceptions import StorageError
from services.i18n import normalize_lang, t
from services.jobs import start_scheduler, stop_scheduler
from services.logging_config import configure_logging

logger = logging.getLogger(__name__)
BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"
FRONTEND_ASSETS = FRONTEND_DIST / "assets"

_config = Config.from_env()
configure_logging(_config.log_level)
_context: AppContext | None = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _context
    _context = build_context(_config, warm=True)
    if _config.enable_scheduler:
        start_scheduler(_context)
    logger.info("CRM-ERP reconciliation agent ready (%s)", _config.resolved_backend)
    yield
    stop_scheduler()


app = FastAPI(title="CRM-ERP Reconciliation Agent", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    session_id: str = Field(default="default-session", max_length=128)
    language: Literal["en", "ar"] = "en"


class PreviewModel(BaseModel):
    title: str
    columns: list[str]
    rows: list[list[str]]
    totals: dict[str, str] = Field(default_factory=dict)
    truncated: bool = False
    focus: str | None = None
    show_details: bool = False


class ChatResponse(BaseModel):
    response_type: Literal["reconciliation", "table", "clarification", "out_of_scope", "greeting", "error"]
    answer: str
    preview: PreviewModel | None = None
    source: Literal["cosmos", "datalake", "blob", "none"] = "none"
    report_id: str | None = None
    download_url: str | None = None


def _ctx() -> AppContext:
    if _context is None:
        raise HTTPException(status_code=503, detail="The reconciliation service is starting.")
    return _context


@app.get("/api/health")
def health() -> dict[str, object]:
    settings = _config
    return {
        "status": "ok" if _context is not None else "starting",
        "data_backend": settings.resolved_backend,
        "cosmos": settings.uses_cosmos,
        "llm": settings.uses_llm,
        "blob_reports": settings.uses_blob and settings.resolved_backend != "fixture",
        "business_timezone": settings.business_timezone,
        "retention_days": settings.retention_days,
        "reconcile_times": [f"{hour:02d}:{minute:02d}" for hour, minute in settings.reconcile_clock_times],
        "cross_date_past_days": settings.cross_date_past_days,
        "cross_date_future_days": settings.cross_date_future_days,
    }


@app.get("/api/suggestions")
def suggestions(lang: str = "en") -> dict[str, object]:
    language = normalize_lang(lang)
    return {
        "questions": [
            {
                "id": "yesterday",
                "label": t("suggestion_yesterday_label", language),
                "query": t("suggestion_yesterday_query", language),
            },
            {
                "id": "custom-date",
                "label": t("suggestion_date_label", language),
                "query": t("suggestion_date_query", language),
            },
            {
                "id": "custom-compare",
                "label": t("suggestion_compare_label", language),
                "query": t("suggestion_compare_query", language),
            },
        ]
    }


@app.post("/api/chat", response_model=ChatResponse)
def chat(body: ChatRequest) -> ChatResponse:
    language = normalize_lang(body.language)
    try:
        result = _ctx().orchestrator.handle(body.session_id, body.message, language=body.language)
    except HTTPException:
        raise
    except Exception:
        logger.exception("Chat request failed")
        return ChatResponse(response_type="error", answer=t("unavailable", language))
    preview = None
    if result.preview:
        try:
            preview = PreviewModel(**result.preview)
        except Exception:
            logger.exception("Chat preview could not be serialized")
    source = result.source if result.source in {"cosmos", "datalake", "blob", "none"} else "none"
    try:
        return ChatResponse(
            response_type=result.response_type,
            answer=result.answer,
            preview=preview,
            source=source,
            report_id=result.report_id,
            download_url=result.download_url,
        )
    except Exception:
        logger.exception("Chat response could not be serialized")
        return ChatResponse(response_type="error", answer=t("unavailable", language))


@app.get("/api/reports/{report_id}/download")
def download_report(report_id: str) -> Response:
    try:
        content, filename = _ctx().reports.get_xlsx(report_id)
    except StorageError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


if FRONTEND_ASSETS.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_ASSETS), name="assets")


@app.get("/")
def spa_index():
    index = FRONTEND_DIST / "index.html"
    if index.exists():
        return FileResponse(index)
    return {
        "service": "CRM-ERP Reconciliation Agent",
        "message": "Build the frontend with npm run build, or call /api/health and /api/chat.",
    }


@app.get("/{full_path:path}")
def spa_fallback(full_path: str):
    if full_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="Not found")
    index = FRONTEND_DIST / "index.html"
    if index.exists():
        return FileResponse(index)
    raise HTTPException(status_code=404, detail="Not found")

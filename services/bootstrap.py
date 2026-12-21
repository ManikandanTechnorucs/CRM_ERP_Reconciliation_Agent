"""Wire readers, the transaction cache, report storage, and the orchestrator."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from config import Config
from services.cosmos.store import CosmosTransactionStore, InMemoryTransactionStore
from services.datalake.reader import build_lake_reader
from services.exceptions import ConfigurationError
from services.logging_config import configure_logging
from services.ai.orchestrator import Orchestrator
from services.storage.blob_reports import BlobReportStorage, MemoryReportStorage
from services.sync.synchronizer import run_sync

logger = logging.getLogger(__name__)


@dataclass
class AppContext:
    config: Config
    reader: object
    store: object
    reports: object
    orchestrator: Orchestrator


def build_context(config: Config | None = None, *, warm: bool = True, clock=None) -> AppContext:
    """Create the process context. A failed startup sync does not block the API."""
    settings = config or Config.from_env()
    configure_logging(settings.log_level)
    reader = build_lake_reader(settings, clock=clock)
    if settings.uses_cosmos and settings.resolved_backend != "fixture":
        try:
            store = CosmosTransactionStore(settings)
        except Exception:
            logger.exception("Cosmos DB is unavailable. Using an in-memory 7-day cache for this process.")
            store = InMemoryTransactionStore()
    else:
        if settings.resolved_backend != "fixture" and not settings.uses_cosmos:
            logger.warning("COSMOS_ENDPOINT is not set. The 7-day cache will live in this process only.")
        store = InMemoryTransactionStore()
    if settings.uses_blob and settings.resolved_backend != "fixture":
        try:
            reports = BlobReportStorage(settings)
        except Exception:
            logger.exception("Blob Storage is unavailable. Reports will be kept in memory for this process.")
            reports = MemoryReportStorage(settings.reports_prefix)
    else:
        reports = MemoryReportStorage(settings.reports_prefix)
    orchestrator = Orchestrator(settings, reader, store, reports, clock=clock)
    context = AppContext(settings, reader, store, reports, orchestrator)
    if warm:
        try:
            today = settings.business_today(clock() if clock else None)
            result = run_sync(reader, store, settings, today=today)
            logger.info("Startup sync: %s", result.message)
        except (ConfigurationError, Exception):
            logger.exception("Startup sync failed")
    return context

"""Environment configuration for the CRM-ERP reconciliation agent."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _as_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "y", "on"}


def _openai_endpoint(raw: str) -> str:
    """Keep the Azure OpenAI resource root. SDK paths must not include /openai/v1."""
    endpoint = raw.strip().rstrip("/")
    lowered = endpoint.lower()
    for suffix in ("/openai/v1", "/openai"):
        if lowered.endswith(suffix):
            endpoint = endpoint[: -len(suffix)]
            break
    return endpoint.rstrip("/")


def _as_int(name: str, default: int, minimum: int | None = None) -> int:
    raw = os.getenv(name, "").strip()
    try:
        value = int(raw) if raw else default
    except ValueError:
        value = default
    if minimum is not None:
        return max(minimum, value)
    return value


@dataclass(frozen=True)
class Config:
    """Application settings loaded from environment variables."""

    data_backend: str = "auto"
    enable_scheduler: bool = True
    log_level: str = "INFO"
    business_timezone: str = "Asia/Dubai"
    reconcile_times: str = "00:00,07:00"
    sync_minute: int = 10
    retention_time: str = "00:30"
    retention_days: int = 7
    cross_date_past_days: int = 1
    cross_date_future_days: int = 2
    amount_tolerance: str = "0.01"
    date_day_first: bool = True
    superapp_erp_field: str = "Payment Reference Id"
    lake_access_mode: str = "adls"
    lake_file_format: str = "csv"
    lake_file_layout: str = "daily_snapshot"
    lake_max_files: int = 200
    data_lake_account_url: str = ""
    data_lake_container: str = "synapsecontainer"
    azure_storage_connection_string: str = ""
    crm_lake_path: str = "crm"
    erp_lake_path: str = "erp"
    reports_container: str = ""
    reports_prefix: str = "reports"
    synapse_server: str = ""
    synapse_database: str = "master"
    synapse_user: str = ""
    synapse_password: str = ""
    cosmos_endpoint: str = ""
    cosmos_key: str = ""
    cosmos_database_name: str = "crm-erp-reconciliation"
    cosmos_transactions_container: str = "transactions"
    cosmos_sync_state_container: str = "sync_state"
    cosmos_job_locks_container: str = "job_locks"
    cosmos_match_audit_container: str = "match_audit"
    cosmos_report_runs_container: str = "report_runs"
    cosmos_conversations_container: str = "conversations"
    use_managed_identity: bool = False
    azure_openai_endpoint: str = ""
    azure_openai_api_key: str = ""
    azure_openai_api_version: str = "2024-10-21"
    azure_openai_chat_deployment: str = ""

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.business_timezone)

    @property
    def tolerance(self) -> Decimal:
        try:
            return Decimal(self.amount_tolerance)
        except Exception:
            return Decimal("0.01")

    @property
    def uses_cosmos(self) -> bool:
        return bool(self.cosmos_endpoint.strip() and (self.cosmos_key.strip() or self.use_managed_identity))

    @property
    def uses_llm(self) -> bool:
        return bool(self.azure_openai_endpoint.strip() and self.azure_openai_chat_deployment.strip())

    @property
    def uses_blob(self) -> bool:
        return bool(self.azure_storage_connection_string.strip() or (self.use_managed_identity and self.data_lake_account_url.strip()))

    @property
    def resolved_reports_container(self) -> str:
        return (self.reports_container or self.data_lake_container or "reconciliation-reports").strip()

    @property
    def resolved_backend(self) -> str:
        choice = self.data_backend.strip().lower()
        if choice in {"fixture", "adls", "synapse"}:
            return choice
        if self.lake_access_mode.strip().lower() == "synapse" and self.synapse_server.strip():
            return "synapse"
        if self.azure_storage_connection_string.strip() or (self.use_managed_identity and self.data_lake_account_url.strip()):
            return "adls"
        return "fixture"

    @property
    def reconcile_clock_times(self) -> tuple[tuple[int, int], ...]:
        parsed: list[tuple[int, int]] = []
        for part in self.reconcile_times.split(","):
            piece = part.strip()
            if not piece or ":" not in piece:
                continue
            hour_text, minute_text = piece.split(":", 1)
            try:
                hour = int(hour_text)
                minute = int(minute_text)
            except ValueError:
                continue
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                parsed.append((hour, minute))
        return tuple(parsed) or ((0, 0), (7, 0))

    @property
    def retention_clock(self) -> tuple[int, int]:
        piece = self.retention_time.strip() or "00:30"
        hour_text, minute_text = piece.split(":", 1)
        return int(hour_text), int(minute_text)

    def business_today(self, now: datetime | None = None) -> date:
        moment = now or datetime.now(self.zone)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=self.zone)
        return moment.astimezone(self.zone).date()

    def retention_start(self, today: date | None = None) -> date:
        anchor = today or self.business_today()
        return anchor - timedelta(days=self.retention_days - 1)

    def path_for_source(self, source: str) -> str:
        if source == "crm":
            return self.crm_lake_path.strip().strip("/")
        if source == "erp":
            return self.erp_lake_path.strip().strip("/")
        raise ValueError(f"Unknown source '{source}'")

    @classmethod
    def from_env(cls) -> Config:
        return cls(
            data_backend=os.getenv("DATA_BACKEND", "auto").strip().lower() or "auto",
            enable_scheduler=_as_bool("ENABLE_SCHEDULER", True),
            log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
            business_timezone=os.getenv("BUSINESS_TIMEZONE", "Asia/Dubai").strip() or "Asia/Dubai",
            reconcile_times=os.getenv("RECONCILE_TIMES", "00:00,07:00").strip() or "00:00,07:00",
            sync_minute=_as_int("SYNC_MINUTE", 10, 0),
            retention_time=os.getenv("RETENTION_TIME", "00:30").strip() or "00:30",
            retention_days=_as_int("RETENTION_DAYS", 7, 1),
            cross_date_past_days=_as_int("CROSS_DATE_PAST_DAYS", 1, 0),
            cross_date_future_days=_as_int("CROSS_DATE_FUTURE_DAYS", 2, 0),
            amount_tolerance=os.getenv("AMOUNT_TOLERANCE", "0.01").strip() or "0.01",
            date_day_first=_as_bool("DATE_DAY_FIRST", True),
            superapp_erp_field=os.getenv("SUPERAPP_ERP_FIELD", "Payment Reference Id").strip() or "Payment Reference Id",
            lake_access_mode=os.getenv("LAKE_ACCESS_MODE", "adls").strip().lower() or "adls",
            lake_file_format=os.getenv("LAKE_FILE_FORMAT", "csv").strip().lower() or "csv",
            lake_file_layout=os.getenv("LAKE_FILE_LAYOUT", "daily_snapshot").strip().lower() or "daily_snapshot",
            lake_max_files=_as_int("LAKE_MAX_FILES", 200, 1),
            data_lake_account_url=os.getenv("DATA_LAKE_ACCOUNT_URL", "").strip().rstrip("/"),
            data_lake_container=os.getenv("DATA_LAKE_CONTAINER", "synapsecontainer").strip() or "synapsecontainer",
            azure_storage_connection_string=os.getenv("AZURE_STORAGE_CONNECTION_STRING", "").strip(),
            crm_lake_path=os.getenv("CRM_LAKE_PATH", "crm").strip() or "crm",
            erp_lake_path=os.getenv("ERP_LAKE_PATH", "erp").strip() or "erp",
            reports_container=os.getenv("REPORTS_CONTAINER", "").strip(),
            reports_prefix=os.getenv("REPORTS_PREFIX", "reports").strip().strip("/") or "reports",
            synapse_server=os.getenv("SYNAPSE_SERVER", "").strip(),
            synapse_database=os.getenv("SYNAPSE_DATABASE", "master").strip() or "master",
            synapse_user=os.getenv("SYNAPSE_USER", "").strip(),
            synapse_password=os.getenv("SYNAPSE_PASSWORD", ""),
            cosmos_endpoint=os.getenv("COSMOS_ENDPOINT", "").strip(),
            cosmos_key=os.getenv("COSMOS_KEY", "").strip(),
            cosmos_database_name=os.getenv("COSMOS_DATABASE_NAME", "crm-erp-reconciliation").strip() or "crm-erp-reconciliation",
            cosmos_transactions_container=os.getenv("COSMOS_TRANSACTIONS_CONTAINER", "transactions").strip() or "transactions",
            cosmos_sync_state_container=os.getenv("COSMOS_SYNC_STATE_CONTAINER", "sync_state").strip() or "sync_state",
            cosmos_job_locks_container=os.getenv("COSMOS_JOB_LOCKS_CONTAINER", "job_locks").strip() or "job_locks",
            cosmos_match_audit_container=os.getenv("COSMOS_MATCH_AUDIT_CONTAINER", "match_audit").strip() or "match_audit",
            cosmos_report_runs_container=os.getenv("COSMOS_REPORT_RUNS_CONTAINER", "report_runs").strip() or "report_runs",
            cosmos_conversations_container=os.getenv("COSMOS_CONVERSATIONS_CONTAINER", "conversations").strip() or "conversations",
            use_managed_identity=_as_bool("USE_MANAGED_IDENTITY", False),
            azure_openai_endpoint=_openai_endpoint(os.getenv("AZURE_OPENAI_ENDPOINT", "")),
            azure_openai_api_key=os.getenv("AZURE_OPENAI_API_KEY", "").strip(),
            azure_openai_api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21").strip() or "2024-10-21",
            azure_openai_chat_deployment=os.getenv("AZURE_OPENAI_CHAT_DEPLOYMENT", "").strip(),
        )

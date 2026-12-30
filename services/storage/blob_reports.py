"""Excel report storage. Scheduled runs replace the latest file and keep history."""

from __future__ import annotations

import base64
import json
import logging
from dataclasses import dataclass
from datetime import date, datetime

from services.exceptions import StorageError

logger = logging.getLogger(__name__)


@dataclass
class StoredReport:
    report_id: str
    xlsx_path: str
    report_date: str | None
    generated_at: str
    answer: str
    source: str
    preview: dict
    scheduled: bool


def encode_report_id(path: str) -> str:
    return base64.urlsafe_b64encode(path.encode("utf-8")).decode("ascii").rstrip("=")


def decode_report_id(report_id: str) -> str:
    padding = "=" * (-len(report_id) % 4)
    try:
        path = base64.urlsafe_b64decode(report_id + padding).decode("utf-8")
    except Exception as exc:
        raise StorageError("Unknown report.") from exc
    if not path.startswith("reports/") or ".." in path:
        raise StorageError("Unknown report.")
    return path


def _location(prefix: str, report_date: date | None, generated_at: datetime, period: tuple[date, date] | None) -> str:
    """The stored path without its extension. The dates in it give the download its name."""
    stamp = generated_at.strftime("%Y%m%d-%H%M%S")
    if report_date is not None:
        return f"{prefix}/history/{report_date:%Y/%m/%d}/reconciliation-summary-{report_date:%Y%m%d}-{stamp}"
    dates = f"-{period[0]:%Y%m%d}-{period[1]:%Y%m%d}" if period else ""
    return f"{prefix}/custom/{generated_at:%Y/%m/%d}/custom-{stamp}{dates}"


class MemoryReportStorage:
    def __init__(self, prefix: str = "reports") -> None:
        self.prefix = prefix.strip("/") or "reports"
        self.files: dict[str, bytes] = {}

    def save(
        self,
        content: bytes,
        *,
        report_date: date | None,
        generated_at: datetime,
        answer: str,
        source: str,
        preview: dict,
        scheduled: bool,
        period: tuple[date, date] | None = None,
    ) -> StoredReport:
        location = _location(self.prefix, report_date, generated_at, period)
        xlsx_path = f"{location}.xlsx"
        json_path = f"{location}.json"
        meta = {
            "report_id": encode_report_id(xlsx_path),
            "xlsx_path": xlsx_path,
            "report_date": report_date.isoformat() if report_date else None,
            "generated_at": generated_at.isoformat(),
            "answer": answer,
            "source": source,
            "preview": preview,
            "scheduled": scheduled,
        }
        self.files[xlsx_path] = content
        self.files[json_path] = json.dumps(meta).encode("utf-8")
        if scheduled:
            self.files[f"{self.prefix}/latest/reconciliation-summary.xlsx"] = content
            self.files[f"{self.prefix}/latest/reconciliation-summary.json"] = json.dumps(meta).encode("utf-8")
        return StoredReport(
            report_id=meta["report_id"],
            xlsx_path=xlsx_path,
            report_date=meta["report_date"],
            generated_at=meta["generated_at"],
            answer=answer,
            source=source,
            preview=preview,
            scheduled=scheduled,
        )

    def latest_for_date(self, report_date: date) -> StoredReport | None:
        prefix = f"{self.prefix}/history/{report_date:%Y/%m/%d}/"
        candidates = [path for path in self.files if path.startswith(prefix) and path.endswith(".json")]
        if not candidates:
            return None
        payload = json.loads(self.files[max(candidates)].decode("utf-8"))
        return _from_payload(payload)

    def get_xlsx(self, report_id: str) -> tuple[bytes, str]:
        path = decode_report_id(report_id)
        content = self.files.get(path)
        if content is None:
            raise StorageError("That report is no longer available.")
        name = path.rsplit("/", 1)[-1]
        return content, name


class BlobReportStorage:
    def __init__(self, config) -> None:
        self.config = config
        self.prefix = config.reports_prefix
        try:
            from azure.storage.blob import BlobServiceClient
        except ImportError as exc:
            raise StorageError("azure-storage-blob is not installed.") from exc
        if config.use_managed_identity and not config.azure_storage_connection_string:
            from azure.identity import DefaultAzureCredential

            account = config.data_lake_account_url.replace(".dfs.", ".blob.")
            service = BlobServiceClient(account_url=account, credential=DefaultAzureCredential())
        else:
            service = BlobServiceClient.from_connection_string(config.azure_storage_connection_string)
        self.container = service.get_container_client(config.resolved_reports_container)
        self._memory = MemoryReportStorage(self.prefix)
        try:
            self.container.create_container()
        except Exception as exc:
            code = getattr(exc, "error_code", None)
            if code == "ContainerAlreadyExists" or "ContainerAlreadyExists" in str(exc):
                logger.info("Using existing reports container '%s'", config.resolved_reports_container)
            else:
                logger.exception("Could not create reports container '%s'", config.resolved_reports_container)

    def save(
        self,
        content: bytes,
        *,
        report_date: date | None,
        generated_at: datetime,
        answer: str,
        source: str,
        preview: dict,
        scheduled: bool,
        period: tuple[date, date] | None = None,
    ) -> StoredReport:
        location = _location(self.prefix, report_date, generated_at, period)
        xlsx_path = f"{location}.xlsx"
        json_path = f"{location}.json"
        meta = {
            "report_id": encode_report_id(xlsx_path),
            "xlsx_path": xlsx_path,
            "report_date": report_date.isoformat() if report_date else None,
            "generated_at": generated_at.isoformat(),
            "answer": answer,
            "source": source,
            "preview": preview,
            "scheduled": scheduled,
        }
        encoded = json.dumps(meta).encode("utf-8")
        try:
            self._upload(xlsx_path, content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            self._upload(json_path, encoded, "application/json")
            if scheduled:
                self._upload(f"{self.prefix}/latest/reconciliation-summary.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                self._upload(f"{self.prefix}/latest/reconciliation-summary.json", encoded, "application/json")
        except Exception:
            logger.exception("Blob upload failed for '%s'; keeping this workbook in memory", xlsx_path)
            return self._memory.save(
                content,
                report_date=report_date,
                generated_at=generated_at,
                answer=answer,
                source=source,
                preview=preview,
                scheduled=scheduled,
                period=period,
            )
        return _from_payload(meta)

    def latest_for_date(self, report_date: date) -> StoredReport | None:
        prefix = f"{self.prefix}/history/{report_date:%Y/%m/%d}/"
        try:
            names = [
                blob.name
                for blob in self.container.list_blobs(name_starts_with=prefix)
                if str(blob.name).endswith(".json")
            ]
        except Exception:
            logger.exception("Could not list stored reports for %s", report_date.isoformat())
            return self._memory.latest_for_date(report_date)
        if not names:
            return self._memory.latest_for_date(report_date)
        payload = json.loads(self.container.download_blob(max(names)).readall().decode("utf-8"))
        return _from_payload(payload)

    def get_xlsx(self, report_id: str) -> tuple[bytes, str]:
        path = decode_report_id(report_id)
        try:
            content = self.container.download_blob(path).readall()
        except Exception:
            logger.info("Blob download missed '%s'; checking the in-memory copy", path)
            return self._memory.get_xlsx(report_id)
        return content, path.rsplit("/", 1)[-1]

    def _upload(self, path: str, content: bytes, content_type: str) -> None:
        from azure.storage.blob import ContentSettings

        self.container.upload_blob(
            name=path,
            data=content,
            overwrite=True,
            content_settings=ContentSettings(content_type=content_type),
        )


def _from_payload(payload: dict) -> StoredReport:
    return StoredReport(
        report_id=payload["report_id"],
        xlsx_path=payload["xlsx_path"],
        report_date=payload.get("report_date"),
        generated_at=payload.get("generated_at", ""),
        answer=payload.get("answer", ""),
        source=payload.get("source", ""),
        preview=payload.get("preview") or {},
        scheduled=bool(payload.get("scheduled")),
    )

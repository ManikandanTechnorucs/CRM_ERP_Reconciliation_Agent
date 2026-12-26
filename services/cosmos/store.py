"""Transaction cache, job leases, and match audit.

The Data Lake stays the source of truth. This store only keeps the rolling
window needed for recent reconciliation.
"""

from __future__ import annotations

import logging
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Protocol

from services.calendar_utils import iter_dates
from services.exceptions import StorageError
from services.reconciliation.models import SourceRecord

logger = logging.getLogger(__name__)


def record_to_document(record: SourceRecord) -> dict:
    return {
        "id": record.record_id,
        "source": record.source,
        "businessDate": record.business_date.isoformat() if record.business_date else "",
        "invoiceNumber": record.invoice_number,
        "customerNormalized": record.normalized.get("customer", ""),
        "channel": record.normalized.get("channel", ""),
        "contentHash": record.content_hash,
        "normalized": record.normalized,
        "display": record.display,
        "raw": record.raw,
        "sourceFile": record.source_file,
        "syncedAt": datetime.now(timezone.utc).isoformat(),
    }


def document_to_record(document: dict) -> SourceRecord:
    raw_date = document.get("businessDate") or ""
    return SourceRecord(
        source=document.get("source", ""),
        business_date=date.fromisoformat(raw_date) if raw_date else None,
        invoice_number=document.get("invoiceNumber", ""),
        invoice_display=(document.get("display") or {}).get("invoice_number") or document.get("invoiceNumber", ""),
        normalized=dict(document.get("normalized") or {}),
        display=dict(document.get("display") or {}),
        raw=dict(document.get("raw") or {}),
        record_id=document["id"],
        content_hash=document.get("contentHash", ""),
        source_file=document.get("sourceFile", ""),
    )


class TransactionStore(Protocol):
    def replace_window(
        self,
        source: str,
        start: date,
        end: date,
        records: list[SourceRecord],
        *,
        layout: str,
    ) -> tuple[int, int]:
        """Upsert records in the window. Snapshot layout also deletes rows missing from the extract."""

    def query(self, source: str, start: date, end: date) -> list[SourceRecord]:
        """Return records for one source inside the inclusive date range."""

    def query_all(self, source: str) -> list[SourceRecord]:
        """Return every stored record for one source."""

    def delete_before(self, cutoff: date) -> int:
        """Delete transactions whose business date is strictly older than cutoff."""

    def try_acquire_lock(self, job_name: str, ttl_seconds: int) -> bool:
        """Return False when another run still holds the lease."""

    def release_lock(self, job_name: str) -> None:
        """Release a lease held by this process."""

    def write_audit(self, entries: list[dict]) -> None:
        """Persist cross-date and matching decisions."""


class InMemoryTransactionStore:
    """Process-local store with the same rules as Cosmos DB."""

    def __init__(self) -> None:
        self._documents: dict[str, dict] = {}
        self._locks: dict[str, tuple[str, datetime]] = {}
        self._audit: list[dict] = []
        self._conversations: dict[str, dict] = {}
        self._guard = threading.Lock()
        self.owner = uuid.uuid4().hex

    def replace_window(
        self,
        source: str,
        start: date,
        end: date,
        records: list[SourceRecord],
        *,
        layout: str,
    ) -> tuple[int, int]:
        with self._guard:
            incoming = [
                record
                for record in records
                if record.source == source and record.business_date is not None and start <= record.business_date <= end
            ]
            if layout == "incremental":
                written = sum(1 for record in incoming if self._upsert_locked(record))
                return written, 0
            by_date: dict[date, list[SourceRecord]] = {}
            for record in incoming:
                assert record.business_date is not None
                by_date.setdefault(record.business_date, []).append(record)
            written = 0
            deleted = 0
            for day in iter_dates(start, end):
                day_written, day_deleted = self._replace_day_locked(source, day, by_date.get(day, []))
                written += day_written
                deleted += day_deleted
            return written, deleted

    def _upsert_locked(self, record: SourceRecord) -> bool:
        current = self._documents.get(record.record_id)
        if current and current.get("contentHash") == record.content_hash:
            return False
        self._documents[record.record_id] = record_to_document(record)
        return True

    def _replace_day_locked(self, source: str, day: date, records: list[SourceRecord]) -> tuple[int, int]:
        day_key = day.isoformat()
        existing = {
            document["id"]: document
            for document in self._documents.values()
            if document.get("source") == source and document.get("businessDate") == day_key
        }
        written = 0
        seen: set[str] = set()
        for record in records:
            seen.add(record.record_id)
            if self._upsert_locked(record):
                written += 1
        deleted = 0
        for old_id in existing:
            if old_id not in seen:
                self._documents.pop(old_id, None)
                deleted += 1
        return written, deleted

    def query(self, source: str, start: date, end: date) -> list[SourceRecord]:
        with self._guard:
            found: list[SourceRecord] = []
            for document in self._documents.values():
                if document.get("source") != source:
                    continue
                raw_date = document.get("businessDate") or ""
                if not raw_date:
                    continue
                business_date = date.fromisoformat(raw_date)
                if start <= business_date <= end:
                    found.append(document_to_record(document))
            return found

    def query_all(self, source: str) -> list[SourceRecord]:
        with self._guard:
            return [
                document_to_record(document)
                for document in self._documents.values()
                if document.get("source") == source
            ]

    def delete_before(self, cutoff: date) -> int:
        with self._guard:
            stale = []
            for document_id, document in self._documents.items():
                raw_date = document.get("businessDate") or ""
                if raw_date and date.fromisoformat(raw_date) < cutoff:
                    stale.append(document_id)
            for document_id in stale:
                self._documents.pop(document_id, None)
            return len(stale)

    def try_acquire_lock(self, job_name: str, ttl_seconds: int) -> bool:
        with self._guard:
            now = datetime.now(timezone.utc)
            current = self._locks.get(job_name)
            if current and current[1] > now:
                return False
            self._locks[job_name] = (self.owner, now + timedelta(seconds=ttl_seconds))
            return True

    def release_lock(self, job_name: str) -> None:
        with self._guard:
            current = self._locks.get(job_name)
            if current and current[0] == self.owner:
                self._locks.pop(job_name, None)

    def write_audit(self, entries: list[dict]) -> None:
        with self._guard:
            self._audit.extend(entries)

    def save_conversation(self, session_id: str, state: dict) -> None:
        with self._guard:
            self._conversations[session_id] = dict(state)

    def get_conversation(self, session_id: str) -> dict | None:
        with self._guard:
            state = self._conversations.get(session_id)
            return dict(state) if state else None


class CosmosTransactionStore:
    """Azure Cosmos DB implementation partitioned by business date."""

    def __init__(self, config) -> None:
        self.config = config
        self.owner = uuid.uuid4().hex
        try:
            from azure.cosmos import CosmosClient, PartitionKey
            from azure.identity import DefaultAzureCredential
        except ImportError as exc:
            raise StorageError("azure-cosmos is not installed.") from exc
        if config.use_managed_identity and not config.cosmos_key:
            client = CosmosClient(config.cosmos_endpoint, credential=DefaultAzureCredential())
        else:
            client = CosmosClient(config.cosmos_endpoint, credential=config.cosmos_key)
        database = client.create_database_if_not_exists(id=config.cosmos_database_name)
        indexing = {
            "indexingMode": "consistent",
            "automatic": True,
            "includedPaths": [{"path": "/*"}],
            "excludedPaths": [{"path": "/raw/*"}, {"path": "/display/*"}, {"path": "/_etag/?"}],
            "compositeIndexes": [
                [
                    {"path": "/source", "order": "ascending"},
                    {"path": "/businessDate", "order": "ascending"},
                ],
                [
                    {"path": "/invoiceNumber", "order": "ascending"},
                    {"path": "/businessDate", "order": "ascending"},
                ],
            ],
        }
        self.transactions = database.create_container_if_not_exists(
            id=config.cosmos_transactions_container,
            partition_key=PartitionKey(path="/businessDate"),
            indexing_policy=indexing,
        )
        self.locks = database.create_container_if_not_exists(
            id=config.cosmos_job_locks_container,
            partition_key=PartitionKey(path="/id"),
        )
        self.audit = database.create_container_if_not_exists(
            id=config.cosmos_match_audit_container,
            partition_key=PartitionKey(path="/reportDate"),
        )
        self.conversations = database.create_container_if_not_exists(
            id=config.cosmos_conversations_container,
            partition_key=PartitionKey(path="/id"),
        )

    def replace_window(
        self,
        source: str,
        start: date,
        end: date,
        records: list[SourceRecord],
        *,
        layout: str,
    ) -> tuple[int, int]:
        incoming = [
            record
            for record in records
            if record.source == source and record.business_date is not None and start <= record.business_date <= end
        ]
        if layout == "incremental":
            return sum(1 for record in incoming if self._upsert(record)), 0
        by_date: dict[date, list[SourceRecord]] = {}
        for record in incoming:
            assert record.business_date is not None
            by_date.setdefault(record.business_date, []).append(record)
        written = 0
        deleted = 0
        for day in iter_dates(start, end):
            day_written, day_deleted = self._replace_day(source, day, by_date.get(day, []))
            written += day_written
            deleted += day_deleted
        return written, deleted

    def _upsert(self, record: SourceRecord) -> bool:
        document = record_to_document(record)
        if not document["businessDate"]:
            return False
        try:
            existing = self.transactions.read_item(item=record.record_id, partition_key=document["businessDate"])
            if existing.get("contentHash") == record.content_hash:
                return False
        except Exception:
            existing = None
        self.transactions.upsert_item(document)
        return True

    def _replace_day(self, source: str, day: date, records: list[SourceRecord]) -> tuple[int, int]:
        day_key = day.isoformat()
        existing = list(
            self.transactions.query_items(
                query="SELECT c.id, c.contentHash FROM c WHERE c.source = @source AND c.businessDate = @day",
                parameters=[{"name": "@source", "value": source}, {"name": "@day", "value": day_key}],
                partition_key=day_key,
            )
        )
        existing_hash = {item["id"]: item.get("contentHash") for item in existing}
        written = 0
        seen: set[str] = set()
        for record in records:
            seen.add(record.record_id)
            if existing_hash.get(record.record_id) == record.content_hash:
                continue
            self.transactions.upsert_item(record_to_document(record))
            written += 1
        deleted = 0
        for old_id in existing_hash:
            if old_id not in seen:
                self.transactions.delete_item(old_id, partition_key=day_key)
                deleted += 1
        return written, deleted

    def query(self, source: str, start: date, end: date) -> list[SourceRecord]:
        items = self.transactions.query_items(
            query=(
                "SELECT * FROM c WHERE c.source = @source "
                "AND c.businessDate >= @start AND c.businessDate <= @end"
            ),
            parameters=[
                {"name": "@source", "value": source},
                {"name": "@start", "value": start.isoformat()},
                {"name": "@end", "value": end.isoformat()},
            ],
            enable_cross_partition_query=True,
        )
        return [document_to_record(item) for item in items]

    def query_all(self, source: str) -> list[SourceRecord]:
        items = self.transactions.query_items(
            query="SELECT * FROM c WHERE c.source = @source",
            parameters=[{"name": "@source", "value": source}],
            enable_cross_partition_query=True,
        )
        return [document_to_record(item) for item in items]

    def delete_before(self, cutoff: date) -> int:
        items = list(
            self.transactions.query_items(
                query="SELECT c.id, c.businessDate FROM c WHERE c.businessDate < @cutoff",
                parameters=[{"name": "@cutoff", "value": cutoff.isoformat()}],
                enable_cross_partition_query=True,
            )
        )
        for item in items:
            self.transactions.delete_item(item["id"], partition_key=item["businessDate"])
        return len(items)

    def try_acquire_lock(self, job_name: str, ttl_seconds: int) -> bool:
        now = datetime.now(timezone.utc)
        try:
            existing = self.locks.read_item(item=job_name, partition_key=job_name)
            expires = datetime.fromisoformat(existing.get("expiresAt"))
            if expires > now:
                return False
        except Exception:
            existing = None
        self.locks.upsert_item(
            {
                "id": job_name,
                "owner": self.owner,
                "expiresAt": (now + timedelta(seconds=ttl_seconds)).isoformat(),
            }
        )
        return True

    def release_lock(self, job_name: str) -> None:
        try:
            existing = self.locks.read_item(item=job_name, partition_key=job_name)
        except Exception:
            return
        if existing.get("owner") == self.owner:
            self.locks.delete_item(job_name, partition_key=job_name)

    def write_audit(self, entries: list[dict]) -> None:
        for entry in entries:
            if not entry.get("reportDate"):
                continue
            self.audit.upsert_item(entry)

    def save_conversation(self, session_id: str, state: dict) -> None:
        self.conversations.upsert_item({"id": session_id, "state": state, "updatedAt": datetime.now(timezone.utc).isoformat()})

    def get_conversation(self, session_id: str) -> dict | None:
        try:
            document = self.conversations.read_item(item=session_id, partition_key=session_id)
        except Exception:
            return None
        state = document.get("state")
        return dict(state) if isinstance(state, dict) else None

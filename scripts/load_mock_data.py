"""Shift the mock workbook onto business today and load it.

The latest sample day becomes business today. Daily CSV or Parquet files are
written under the CRM and ERP lake prefixes, then the existing sync fills the
7-day Cosmos window. Invoice numbers are left unchanged.
"""

from __future__ import annotations

import argparse
import csv
import io
import logging
import re
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

logger = logging.getLogger(__name__)

_DATED_CSV = re.compile(r"^\d{4}-\d{2}-\d{2}\.csv$", re.IGNORECASE)
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

CRM_SHEET = "CRM"
ERP_SHEET = "ERP"
CRM_DATE = "Date"
ERP_INVOICE_DATE = "Invoice date"
ERP_CREATED = "Created"
ERP_PERIOD = "Period"


def format_period(value: date) -> str:
    """English month label, matching the workbook's Nov-2026 style."""
    return f"{_MONTHS[value.month - 1]}-{value.year}"


def calendar_day(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return None


def shift_day(value: object, offset: timedelta) -> date | None:
    """Move a calendar date and drop any time component."""
    day = calendar_day(value)
    if day is None:
        return None
    return day + offset


def shift_clock(value: object, offset: timedelta) -> datetime | date | None:
    """Move a timestamp by whole days and keep the clock time."""
    if isinstance(value, datetime):
        return value + offset
    if isinstance(value, date):
        return value + offset
    return None


def latest_business_day(crm_rows: list[dict[str, object]], erp_rows: list[dict[str, object]]) -> date:
    found: list[date] = []
    for row in crm_rows:
        day = calendar_day(row.get(CRM_DATE))
        if day is not None:
            found.append(day)
    for row in erp_rows:
        day = calendar_day(row.get(ERP_INVOICE_DATE))
        if day is not None:
            found.append(day)
    if not found:
        raise ValueError("The workbook has no CRM or ERP business dates.")
    return max(found)


def shift_offset(latest: date, today: date) -> timedelta:
    """Days to add so the latest sample day lands on business today."""
    return timedelta(days=(today - latest).days)


def shift_row(source: str, row: dict[str, object], offset: timedelta) -> dict[str, object]:
    """Return a copy with business dates, Created, and Period moved by offset."""
    shifted = dict(row)
    if source == "crm":
        if CRM_DATE in row:
            shifted[CRM_DATE] = shift_day(row.get(CRM_DATE), offset)
        return shifted
    invoice_day = shift_day(row.get(ERP_INVOICE_DATE), offset) if ERP_INVOICE_DATE in row else None
    if ERP_INVOICE_DATE in row:
        shifted[ERP_INVOICE_DATE] = invoice_day
    if ERP_CREATED in row:
        shifted[ERP_CREATED] = shift_clock(row.get(ERP_CREATED), offset)
    if invoice_day is not None and ERP_PERIOD in row:
        shifted[ERP_PERIOD] = format_period(invoice_day)
    return shifted


def shift_sources(
    crm_rows: list[dict[str, object]],
    erp_rows: list[dict[str, object]],
    today: date,
) -> tuple[timedelta, list[dict[str, object]], list[dict[str, object]]]:
    latest = latest_business_day(crm_rows, erp_rows)
    offset = shift_offset(latest, today)
    shifted_crm = [shift_row("crm", row, offset) for row in crm_rows]
    shifted_erp = [shift_row("erp", row, offset) for row in erp_rows]
    return offset, shifted_crm, shifted_erp


def prepare_sources(
    crm_rows: list[dict[str, object]],
    erp_rows: list[dict[str, object]],
    today: date,
    *,
    keep_dates: bool = False,
) -> tuple[timedelta, list[dict[str, object]], list[dict[str, object]]]:
    """Shift dates onto business today, or keep the workbook dates unchanged."""
    if keep_dates:
        return timedelta(0), [dict(row) for row in crm_rows], [dict(row) for row in erp_rows]
    return shift_sources(crm_rows, erp_rows, today)


def group_by_business_day(source: str, rows: list[dict[str, object]]) -> tuple[dict[date, list[dict[str, object]]], int]:
    key = CRM_DATE if source == "crm" else ERP_INVOICE_DATE
    grouped: dict[date, list[dict[str, object]]] = {}
    skipped = 0
    for row in rows:
        day = calendar_day(row.get(key))
        if day is None:
            skipped += 1
            continue
        grouped.setdefault(day, []).append(row)
    return grouped, skipped


def format_cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        if value.microsecond:
            return value.strftime("%Y-%m-%dT%H:%M:%S.%f").rstrip("0").rstrip(".")
        return value.strftime("%Y-%m-%dT%H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return format(Decimal(str(value)), "f")
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def render_csv(headers: list[str], rows: list[dict[str, object]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=headers, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({header: format_cell(row.get(header)) for header in headers})
    return buffer.getvalue().encode("utf-8")


def render_parquet(headers: list[str], rows: list[dict[str, object]]) -> bytes:
    """Write the same string cells as the CSV loader so the lake reader stays unchanged."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    arrays = [
        pa.array([format_cell(row.get(header)) for row in rows], type=pa.string())
        for header in headers
    ]
    table = pa.Table.from_arrays(arrays, names=headers)
    buffer = io.BytesIO()
    pq.write_table(table, buffer)
    return buffer.getvalue()


def lake_extension(file_format: str) -> str:
    return ".parquet" if file_format.strip().lower() == "parquet" else ".csv"


def render_daily_file(headers: list[str], rows: list[dict[str, object]], file_format: str) -> bytes:
    if file_format.strip().lower() == "parquet":
        return render_parquet(headers, rows)
    return render_csv(headers, rows)


def _relative_to_prefix(prefix: str, path: str) -> str | None:
    """Path relative to prefix, or None when path is outside that prefix."""
    normalized = path.replace("\\", "/").strip("/")
    root = prefix.strip("/")
    if root:
        head = f"{root}/"
        if not normalized.startswith(head):
            return None
        return normalized[len(head):]
    return normalized


def direct_dated_csv(prefix: str, path: str) -> bool:
    """True only for YYYY-MM-DD.csv sitting directly under the source prefix."""
    relative = _relative_to_prefix(prefix, path)
    if relative is None:
        return False
    return "/" not in relative and _DATED_CSV.fullmatch(relative) is not None


def direct_source_file(prefix: str, path: str) -> bool:
    """True for a file sitting directly under the source prefix. Nested paths stay."""
    relative = _relative_to_prefix(prefix, path)
    return relative is not None and "/" not in relative and bool(relative)


def read_sheet(workbook_path: Path, sheet_name: str) -> tuple[list[str], list[dict[str, object]]]:
    import openpyxl

    workbook = openpyxl.load_workbook(workbook_path, read_only=True, data_only=True)
    try:
        if sheet_name not in workbook.sheetnames:
            found = ", ".join(workbook.sheetnames)
            raise ValueError(f"Workbook is missing sheet '{sheet_name}'. Found: {found}")
        worksheet = workbook[sheet_name]
        iterator = worksheet.iter_rows(values_only=True)
        try:
            header_row = next(iterator)
        except StopIteration as exc:
            raise ValueError(f"Sheet '{sheet_name}' is empty.") from exc
        columns = [
            (index, str(name).strip())
            for index, name in enumerate(header_row)
            if name is not None and str(name).strip()
        ]
        headers = [name for _, name in columns]
        rows: list[dict[str, object]] = []
        for raw in iterator:
            if raw is None or all(cell is None or str(cell).strip() == "" for cell in raw):
                continue
            rows.append({name: raw[index] if index < len(raw) else None for index, name in columns})
        return headers, rows
    finally:
        workbook.close()


def _filesystem(config):
    from azure.storage.filedatalake import DataLakeServiceClient

    from services.exceptions import ConfigurationError

    if config.use_managed_identity:
        from azure.identity import DefaultAzureCredential

        service = DataLakeServiceClient(
            account_url=config.data_lake_account_url,
            credential=DefaultAzureCredential(),
        )
    elif config.azure_storage_connection_string:
        service = DataLakeServiceClient.from_connection_string(config.azure_storage_connection_string)
    else:
        raise ConfigurationError("Set AZURE_STORAGE_CONNECTION_STRING or USE_MANAGED_IDENTITY to write the Data Lake.")
    return service.get_file_system_client(config.data_lake_container)


def delete_direct_files(filesystem, prefix: str) -> int:
    """Remove every file directly under the prefix. Nested paths and other prefixes stay."""
    root = prefix.strip("/")
    try:
        paths = list(filesystem.get_paths(path=root or None, recursive=False))
    except Exception:
        logger.info("No existing files under '%s'", root or "/")
        return 0
    removed = 0
    for item in paths:
        if getattr(item, "is_directory", False):
            continue
        name = str(item.name)
        if not direct_source_file(root, name):
            continue
        filesystem.get_file_client(name).delete_file()
        removed += 1
    return removed


def delete_all_transactions(store) -> int:
    """Delete every cached transaction. Other Cosmos containers stay."""
    items = list(
        store.transactions.query_items(
            query="SELECT c.id, c.businessDate FROM c",
            enable_cross_partition_query=True,
        )
    )
    removed = 0
    for item in items:
        partition = item.get("businessDate")
        if not partition:
            continue
        store.transactions.delete_item(item["id"], partition_key=partition)
        removed += 1
    return removed


def delete_report_blobs(config) -> int:
    """Delete stored workbooks under the reports prefix. Lake extracts stay."""
    prefix = (config.reports_prefix or "reports").strip("/") or "reports"
    if config.resolved_reports_container != config.data_lake_container:
        return _delete_blob_tree(config, prefix)
    return _delete_lake_tree(_filesystem(config), prefix)


def _delete_lake_tree(filesystem, prefix: str) -> int:
    """Delete files under a lake prefix, then the empty directories."""
    root = prefix.strip("/")
    if not root:
        raise ValueError("Refusing to clear the container root.")
    try:
        paths = list(filesystem.get_paths(path=root, recursive=True))
    except Exception:
        logger.info("No stored reports under '%s'", root)
        return 0
    files: list[str] = []
    directories: list[str] = []
    for item in paths:
        name = str(item.name).replace("\\", "/").strip("/")
        if name != root and not name.startswith(f"{root}/"):
            continue
        if getattr(item, "is_directory", False):
            directories.append(name)
        else:
            files.append(name)
    for name in files:
        filesystem.get_file_client(name).delete_file()
    for name in sorted(directories, key=len, reverse=True):
        filesystem.get_directory_client(name).delete_directory()
    return len(files)


def _delete_blob_tree(config, prefix: str) -> int:
    from azure.storage.blob import BlobServiceClient

    from services.exceptions import ConfigurationError

    if config.use_managed_identity and not config.azure_storage_connection_string:
        from azure.identity import DefaultAzureCredential

        account = config.data_lake_account_url.replace(".dfs.", ".blob.")
        if not account:
            raise ConfigurationError("DATA_LAKE_ACCOUNT_URL is required to clear reports.")
        service = BlobServiceClient(account_url=account, credential=DefaultAzureCredential())
    elif config.azure_storage_connection_string:
        service = BlobServiceClient.from_connection_string(config.azure_storage_connection_string)
    else:
        raise ConfigurationError("Set AZURE_STORAGE_CONNECTION_STRING or USE_MANAGED_IDENTITY to clear reports.")
    container = service.get_container_client(config.resolved_reports_container)
    try:
        blobs = list(container.list_blobs(name_starts_with=f"{prefix}/"))
    except Exception:
        logger.info("No stored reports under '%s'", prefix)
        return 0
    files = []
    directories = []
    for blob in blobs:
        name = str(blob.name)
        if not name.startswith(f"{prefix}/"):
            continue
        metadata = getattr(blob, "metadata", None) or {}
        if str(metadata.get("hdi_isfolder", "")).lower() == "true":
            directories.append(name)
        else:
            files.append(name)
    removed = 0
    for name in files:
        container.delete_blob(name)
        removed += 1
    for name in sorted(directories, key=len, reverse=True):
        container.delete_blob(name)
    return removed


def upload_daily_files(
    filesystem,
    prefix: str,
    headers: list[str],
    grouped: dict[date, list[dict[str, object]]],
    file_format: str,
) -> int:
    root = prefix.strip("/")
    extension = lake_extension(file_format)
    written = 0
    for day in sorted(grouped):
        name = f"{day.isoformat()}{extension}"
        path = f"{root}/{name}" if root else name
        content = render_daily_file(headers, grouped[day], file_format)
        filesystem.get_file_client(path).upload_data(content, overwrite=True)
        written += 1
        logger.info("Uploaded %s (%s rows)", path, len(grouped[day]))
    return written


def cached_count(store, source: str, start: date, end: date) -> int:
    rows = list(
        store.transactions.query_items(
            query=(
                "SELECT VALUE COUNT(1) FROM c WHERE c.source = @source "
                "AND c.businessDate >= @start AND c.businessDate <= @end"
            ),
            parameters=[
                {"name": "@source", "value": source},
                {"name": "@start", "value": start.isoformat()},
                {"name": "@end", "value": end.isoformat()},
            ],
            enable_cross_partition_query=True,
        )
    )
    return int(rows[0]) if rows else 0


def _firewall_exit(exc: Exception) -> None:
    text = str(exc)
    if "firewall" not in text.lower():
        return
    match = re.search(r"IP (\d+\.\d+\.\d+\.\d+)", text)
    address = f" ({match.group(1)})" if match else ""
    print(
        f"Cosmos DB blocked this machine{address}. "
        "Allow that public IP on the Cosmos DB firewall, then rerun: "
        "python scripts/load_mock_data.py --sync-only"
    )
    raise SystemExit(1) from exc


def sync_cached_window(settings, today: date) -> None:
    from services.cosmos.store import CosmosTransactionStore
    from services.datalake.reader import AdlsLakeReader
    from services.sync.synchronizer import run_sync

    try:
        reader = AdlsLakeReader(settings)
        store = CosmosTransactionStore(settings)
        result = run_sync(reader, store, settings, today=today)
    except Exception as exc:
        _firewall_exit(exc)
        raise
    print(result.message)
    window_start = settings.retention_start(today)
    try:
        crm_cached = cached_count(store, "crm", window_start, today)
        erp_cached = cached_count(store, "erp", window_start, today)
    except Exception as exc:
        _firewall_exit(exc)
        raise
    print(
        f"Cosmos {window_start.isoformat()} to {today.isoformat()}: "
        f"CRM {crm_cached}, ERP {erp_cached}."
    )
    if result.status == "skipped":
        raise SystemExit(1)


def load_workbook(
    workbook_path: Path | None,
    *,
    today: date | None = None,
    sync_only: bool = False,
    keep_dates: bool = False,
) -> None:
    from config import Config
    from services.logging_config import configure_logging

    settings = Config.from_env()
    configure_logging(settings.log_level)
    logging.getLogger("azure").setLevel(logging.WARNING)
    anchor = today or settings.business_today()
    if sync_only:
        print(f"Sync only. Business today {anchor.isoformat()}. Lake files are left as they are.")
        sync_cached_window(settings, anchor)
        return
    if workbook_path is None:
        raise SystemExit("Pass the workbook path, or use --sync-only.")
    crm_headers, crm_rows = read_sheet(workbook_path, CRM_SHEET)
    erp_headers, erp_rows = read_sheet(workbook_path, ERP_SHEET)
    offset, shifted_crm, shifted_erp = prepare_sources(
        crm_rows, erp_rows, anchor, keep_dates=keep_dates
    )
    latest = latest_business_day(crm_rows, erp_rows)
    crm_days, crm_skipped = group_by_business_day("crm", shifted_crm)
    erp_days, erp_skipped = group_by_business_day("erp", shifted_erp)
    if keep_dates:
        print(
            f"Dates kept as in the workbook (latest {latest.isoformat()}). "
            f"CRM rows {len(shifted_crm)} across {len(crm_days)} days, "
            f"ERP rows {len(shifted_erp)} across {len(erp_days)} days."
        )
    else:
        print(
            f"Offset: {offset.days} days ({latest.isoformat()} -> {anchor.isoformat()}). "
            f"CRM rows {len(shifted_crm)} across {len(crm_days)} days, "
            f"ERP rows {len(shifted_erp)} across {len(erp_days)} days."
        )
    if crm_skipped or erp_skipped:
        print(f"Skipped rows with no business date: CRM {crm_skipped}, ERP {erp_skipped}.")

    filesystem = _filesystem(settings)
    crm_prefix = settings.path_for_source("crm")
    erp_prefix = settings.path_for_source("erp")
    removed_crm = delete_direct_files(filesystem, crm_prefix)
    removed_erp = delete_direct_files(filesystem, erp_prefix)
    print(f"Removed previous lake files: {crm_prefix} {removed_crm}, {erp_prefix} {removed_erp}.")
    file_format = settings.lake_file_format
    crm_files = upload_daily_files(filesystem, crm_prefix, crm_headers, crm_days, file_format)
    erp_files = upload_daily_files(filesystem, erp_prefix, erp_headers, erp_days, file_format)
    print(f"Lake files written ({file_format}): {crm_prefix} {crm_files}, {erp_prefix} {erp_files}.")
    removed_reports = delete_report_blobs(settings)
    print(f"Removed stored reports: {removed_reports}.")

    try:
        from services.cosmos.store import CosmosTransactionStore

        store = CosmosTransactionStore(settings)
        removed_transactions = delete_all_transactions(store)
    except Exception as exc:
        _firewall_exit(exc)
        raise
    print(f"Removed Cosmos transactions: {removed_transactions}.")
    sync_cached_window(settings, anchor)


def main(argv: list[str] | None = None) -> None:
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    parser = argparse.ArgumentParser(description="Load shifted mock CRM and ERP data into the Data Lake and Cosmos DB.")
    parser.add_argument(
        "workbook",
        nargs="?",
        default=r"c:\Users\asa88\Downloads\Mock_data.xlsx",
        help="Path to the mock workbook (CRM and ERP sheets).",
    )
    parser.add_argument(
        "--sync-only",
        action="store_true",
        help="Skip the workbook upload and sync the daily files already in the Data Lake.",
    )
    parser.add_argument(
        "--keep-dates",
        action="store_true",
        help="Write the workbook business dates unchanged instead of shifting the latest day onto today.",
    )
    args = parser.parse_args(argv)
    if args.sync_only:
        load_workbook(None, sync_only=True)
        return
    workbook_path = Path(args.workbook)
    if not workbook_path.is_file():
        raise SystemExit(f"Workbook not found: {workbook_path}")
    load_workbook(workbook_path, keep_dates=args.keep_dates)


if __name__ == "__main__":
    main()

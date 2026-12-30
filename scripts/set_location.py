"""Set Location to one value on every CRM and ERP transaction, in place.

Covers the mock workbook, the daily Data Lake files, and the Cosmos DB cache.
Nothing is written without --apply. Originals are saved locally first, and
every other field is compared with its original after the change.
"""

from __future__ import annotations

import argparse
import copy
import io
import json
import logging
import os
import shutil
import sys
import time
from collections import Counter
from datetime import date, datetime
from itertools import zip_longest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

LOCATION = "Location"
SOURCES = ("crm", "erp")
SHEETS = {"crm": "CRM", "erp": "ERP"}
TARGETS = ("workbook", "lake", "cosmos")
DEFAULT_WORKBOOK = r"c:\Users\asa88\Downloads\Mock_data_Nov_Dec_2026.xlsx"
LEASES = ("sync", "retention", "reconcile")
LEASE_SECONDS = 3500
BATCH_SIZE = 50
RETRY_STATUS = {429, 449, 503}


def _blank(row) -> bool:
    return all(cell is None or str(cell).strip() == "" for cell in row)


def _location_index(header) -> int:
    found = [index for index, name in enumerate(header) if name is not None and str(name).strip() == LOCATION]
    if len(found) != 1:
        raise ValueError(f"Expected one '{LOCATION}' column, found {len(found)}.")
    return found[0]


def _report(label: str, counts: Counter, value: str) -> None:
    total = sum(counts.values())
    print(f"{label}: {total} rows, {total - counts[value]} not {value}.")


# Workbook


def workbook_counts(path: Path) -> dict[str, Counter]:
    import openpyxl

    workbook = openpyxl.load_workbook(path, read_only=True)
    try:
        result = {}
        for source, sheet in SHEETS.items():
            rows = workbook[sheet].iter_rows(values_only=True)
            index = _location_index(next(rows))
            result[source] = Counter(row[index] for row in rows if not _blank(row))
        return result
    finally:
        workbook.close()


def compare_workbooks(before: Path, after: Path, value: str) -> None:
    """Raise unless the only difference is the Location cells, which must all hold value."""
    import openpyxl

    old = openpyxl.load_workbook(before, read_only=True)
    new = openpyxl.load_workbook(after, read_only=True)
    try:
        if old.sheetnames != new.sheetnames:
            raise RuntimeError("Workbook sheets changed.")
        for sheet in old.sheetnames:
            index = None
            pairs = zip_longest(old[sheet].iter_rows(values_only=True), new[sheet].iter_rows(values_only=True))
            for number, (left, right) in enumerate(pairs, start=1):
                if left is None or right is None:
                    raise RuntimeError(f"{sheet}: row count changed at row {number}.")
                if number == 1 and sheet in SHEETS.values():
                    index = _location_index(left)
                expected = list(left)
                if index is not None and number > 1 and not _blank(left):
                    expected[index] = value
                if expected != list(right):
                    raise RuntimeError(f"{sheet}: unexpected change in row {number}.")
    finally:
        old.close()
        new.close()


def update_workbook(path: Path, value: str) -> None:
    import openpyxl

    # Opening for append fails here, before any work, when Excel holds the file.
    with path.open("ab"):
        pass
    backup = path.with_name(f"{path.stem}.backup{path.suffix}")
    if backup.exists():
        raise SystemExit(f"Backup already exists, so the workbook was left alone: {backup}")
    shutil.copy2(path, backup)
    workbook = openpyxl.load_workbook(path)
    changed = 0
    for sheet in SHEETS.values():
        rows = workbook[sheet].iter_rows()
        index = _location_index([cell.value for cell in next(rows)])
        for row in rows:
            if row[index].value != value and not _blank(cell.value for cell in row):
                row[index].value = value
                changed += 1
    pending = path.with_name(f"{path.stem}.pending{path.suffix}")
    workbook.save(pending)
    workbook.close()
    compare_workbooks(backup, pending, value)
    os.replace(pending, path)
    print(f"Workbook: {changed} Location cells updated, all other cells verified. Backup: {backup}")


# Data Lake


def lake_files(filesystem, settings, source: str) -> list[str]:
    extension = ".parquet" if settings.lake_file_format == "parquet" else ".csv"
    paths = filesystem.get_paths(path=settings.path_for_source(source), recursive=True)
    return sorted(str(item.name) for item in paths if not item.is_directory and str(item.name).lower().endswith(extension))


def download(filesystem, name: str) -> bytes:
    return filesystem.get_file_client(name).download_file().readall()


def read_table(content: bytes):
    import pyarrow.parquet as pq

    return pq.read_table(io.BytesIO(content))


def with_location(table, value: str):
    """Copy of the table with only the Location column replaced."""
    import pyarrow as pa

    index = _location_index(table.column_names)
    field = table.schema.field(index)
    return table.set_column(index, field, pa.array([value] * table.num_rows, type=field.type))


def lake_counts(filesystem, settings) -> dict[str, Counter]:
    result = {}
    for source in SOURCES:
        counts: Counter = Counter()
        for name in lake_files(filesystem, settings, source):
            counts.update(read_table(download(filesystem, name)).column(LOCATION).to_pylist())
        result[source] = counts
    return result


def update_lake(filesystem, settings, value: str, backup_dir: Path) -> None:
    import pyarrow.parquet as pq

    names = [name for source in SOURCES for name in lake_files(filesystem, settings, source)]
    originals = {}
    # Every file is backed up before the first one is overwritten.
    for name in names:
        content = download(filesystem, name)
        target = backup_dir / "lake" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        originals[name] = read_table(content)
    print(f"Data Lake: {len(names)} files backed up to {backup_dir / 'lake'}")
    changed = 0
    for name in names:
        expected = with_location(originals[name], value)
        if expected.equals(originals[name]):
            continue
        buffer = io.BytesIO()
        pq.write_table(expected, buffer)
        filesystem.get_file_client(name).upload_data(buffer.getvalue(), overwrite=True)
        if not read_table(download(filesystem, name)).equals(expected, check_metadata=True):
            raise RuntimeError(f"{name} does not match the expected content after the upload.")
        changed += 1
    print(f"Data Lake: {changed} files updated, all other columns verified.")


# Cosmos DB


def read_transactions(store) -> list[dict]:
    return list(store.transactions.query_items(query="SELECT * FROM c", enable_cross_partition_query=True))


def cosmos_counts(documents: list[dict]) -> dict[str, Counter]:
    result = {source: Counter() for source in SOURCES}
    for document in documents:
        result[document["source"]][document["display"].get("location")] += 1
    return result


def expected_document(document: dict, value: str) -> dict:
    from services.reconciliation.normalizer import _content_hash, comparison_text

    changed = copy.deepcopy(document)
    changed["normalized"]["location"] = comparison_text(value)
    changed["display"]["location"] = value
    changed["raw"][LOCATION] = value
    changed["contentHash"] = _content_hash(changed["normalized"], changed["raw"])
    return changed


def without_system_fields(document: dict) -> dict:
    return {key: item for key, item in document.items() if not key.startswith("_")}


def patch_batch(store, day: str, operations: list[tuple]) -> None:
    from azure.core.exceptions import HttpResponseError

    for attempt in range(8):
        try:
            # The SDK empties the options dict, so each attempt gets its own copy.
            batch = [(kind, args, dict(options)) for kind, args, options in operations]
            store.transactions.execute_item_batch(batch, partition_key=day)
            return
        except HttpResponseError as exc:
            if exc.status_code not in RETRY_STATUS or attempt == 7:
                raise
            time.sleep(min(2**attempt, 20))


def update_cosmos(store, settings, value: str, backup_dir: Path) -> None:
    before = read_transactions(store)
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / "cosmos_transactions.jsonl"
    with backup.open("w", encoding="utf-8") as handle:
        for document in before:
            handle.write(json.dumps(document, ensure_ascii=False) + "\n")
    print(f"Cosmos DB: {len(before)} records backed up to {backup}")

    expected = {document["id"]: expected_document(document, value) for document in before}
    by_day: dict[str, list[tuple]] = {}
    for document in before:
        target = expected[document["id"]]
        if target == document:
            continue
        operations = [
            {"op": "set", "path": "/normalized/location", "value": target["normalized"]["location"]},
            {"op": "set", "path": "/display/location", "value": target["display"]["location"]},
            {"op": "set", "path": f"/raw/{LOCATION}", "value": target["raw"][LOCATION]},
            {"op": "set", "path": "/contentHash", "value": target["contentHash"]},
        ]
        by_day.setdefault(document["businessDate"], []).append(
            ("patch", (document["id"], operations), {"if_match_etag": document["_etag"]})
        )
    changed = 0
    for day in sorted(by_day):
        operations = by_day[day]
        for start in range(0, len(operations), BATCH_SIZE):
            patch_batch(store, day, operations[start : start + BATCH_SIZE])
        changed += len(operations)
        print(f"Cosmos DB: {day} {len(operations)} records updated", flush=True)

    after = {document["id"]: document for document in read_transactions(store)}
    if after.keys() != expected.keys():
        raise RuntimeError("The set of Cosmos records changed during the update.")
    wrong = [key for key in after if without_system_fields(after[key]) != without_system_fields(expected[key])]
    if wrong:
        raise RuntimeError(f"{len(wrong)} Cosmos records do not match the expected content.")
    print(f"Cosmos DB: {changed} records updated, all other fields verified.")
    compare_with_lake(settings, list(after.values()))


def compare_with_lake(settings, documents: list[dict]) -> None:
    """Report cached records whose hash differs from the lake. The next sync would rewrite those."""
    from services.datalake.reader import AdlsLakeReader

    reader = AdlsLakeReader(settings)
    for source in SOURCES:
        cached = {item["id"]: item for item in documents if item["source"] == source}
        if not cached:
            continue
        days = [date.fromisoformat(item["businessDate"]) for item in cached.values()]
        lake: dict[str, set[str]] = {}
        for record in reader.read_source(source, min(days), max(days)):
            lake.setdefault(record.record_id, set()).add(record.content_hash)
        differs = sum(1 for key, item in cached.items() if item["contentHash"] not in lake.get(key, set()))
        missing = len(lake.keys() - cached.keys())
        print(f"Cosmos DB vs lake, {source.upper()}: {len(cached)} cached, {differs} differ, {missing} lake records not cached.")


def main(argv: list[str] | None = None) -> None:
    from config import Config
    from scripts.load_mock_data import _filesystem
    from services.cosmos.store import CosmosTransactionStore

    parser = argparse.ArgumentParser(description="Set Location on every CRM and ERP transaction.")
    parser.add_argument("workbook", nargs="?", default=DEFAULT_WORKBOOK, help="Workbook with CRM and ERP sheets.")
    parser.add_argument("--value", default="Dubai", help="Location to set. Default: Dubai.")
    parser.add_argument("--only", nargs="+", choices=TARGETS, default=list(TARGETS), help="Limit the run to these targets.")
    parser.add_argument("--apply", action="store_true", help="Write the change. Without it, only counts are printed.")
    parser.add_argument("--backup-dir", type=Path, help="Folder for the lake and Cosmos backups.")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.WARNING)
    settings = Config.from_env()
    path = Path(args.workbook)
    cloud = [target for target in args.only if target != "workbook"]
    if "lake" in cloud and settings.lake_file_format != "parquet":
        raise SystemExit("Only Parquet lake files are supported.")
    if "workbook" in args.only and not path.is_file():
        raise SystemExit(f"Workbook not found: {path}")

    if not args.apply:
        print("Dry run. Nothing is written.")
        if "workbook" in args.only:
            for source, counts in workbook_counts(path).items():
                _report(f"Workbook {source.upper()}", counts, args.value)
        if "lake" in cloud:
            for source, counts in lake_counts(_filesystem(settings), settings).items():
                _report(f"Data Lake {source.upper()}", counts, args.value)
        if "cosmos" in cloud:
            for source, counts in cosmos_counts(read_transactions(CosmosTransactionStore(settings))).items():
                _report(f"Cosmos DB {source.upper()}", counts, args.value)
        return

    if "workbook" in args.only:
        update_workbook(path, args.value)
    if not cloud:
        return
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = args.backup_dir or path.parent / f"location_backup_{stamp}"
    if backup_dir.resolve().is_relative_to(ROOT):
        raise SystemExit("Choose a backup folder outside the repository.")
    store = CosmosTransactionStore(settings)
    held: list[str] = []
    try:
        for name in LEASES:
            if not store.try_acquire_lock(name, LEASE_SECONDS):
                raise SystemExit(f"The '{name}' job is running. Try again when it has finished.")
            held.append(name)
        if "lake" in cloud:
            update_lake(_filesystem(settings), settings, args.value, backup_dir)
        if "cosmos" in cloud:
            update_cosmos(store, settings, args.value, backup_dir)
    finally:
        for name in held:
            store.release_lock(name)


if __name__ == "__main__":
    main()

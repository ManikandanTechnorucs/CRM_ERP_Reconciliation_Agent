"""Data Lake readers. CRM and ERP applications are never called."""

from __future__ import annotations

import csv
import io
import logging
import re
from datetime import date, datetime, timedelta
from typing import Protocol

from services.exceptions import ConfigurationError, DataSourceError
from services.reconciliation.models import SourceRecord
from services.reconciliation.normalizer import normalize_row

logger = logging.getLogger(__name__)

_PATH_DATE = re.compile(r"(20\d{2})[-_/](\d{2})[-_/](\d{2})")


class LakeReader(Protocol):
    def read_source(self, source: str, start: date, end: date) -> list[SourceRecord]:
        """Return source rows whose business date falls inside the inclusive range."""

    def read_all(self, source: str) -> list[SourceRecord]:
        """Return source rows from the files this reader can already open."""


def path_date(path: str) -> date | None:
    match = _PATH_DATE.search(path.replace("\\", "/"))
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _parse_csv(content: bytes) -> list[dict[str, object]]:
    text = content.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    return [dict(row) for row in reader]


def _parse_parquet(content: bytes) -> list[dict[str, object]]:
    try:
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise DataSourceError("Parquet support requires pyarrow.") from exc
    table = pq.read_table(io.BytesIO(content))
    return table.to_pylist()


def parse_file(content: bytes, file_format: str) -> list[dict[str, object]]:
    if file_format == "parquet":
        return _parse_parquet(content)
    return _parse_csv(content)


def records_from_rows(
    source: str,
    rows: list[dict[str, object]],
    *,
    timezone_name: str,
    day_first: bool,
    superapp_erp_field: str,
    source_file: str,
    start: date | None = None,
    end: date | None = None,
) -> list[SourceRecord]:
    records: list[SourceRecord] = []
    for row in rows:
        record = normalize_row(
            source,
            row,
            timezone_name=timezone_name,
            day_first=day_first,
            superapp_erp_field=superapp_erp_field,
            source_file=source_file,
        )
        if record is None or record.business_date is None:
            continue
        if start is not None and record.business_date < start:
            continue
        if end is not None and record.business_date > end:
            continue
        records.append(record)
    return records


class FixtureLakeReader:
    """In-process lake used for local runs and tests. It never deletes records."""

    def __init__(self, config, clock=None) -> None:
        self.config = config
        self.clock = clock

    def _today(self) -> date:
        if self.clock is not None:
            return self.config.business_today(self.clock())
        return self.config.business_today()

    def read_source(self, source: str, start: date, end: date) -> list[SourceRecord]:
        from services.datalake.fixture_data import build_fixture_rows

        crm_rows, erp_rows = build_fixture_rows(self._today())
        rows = crm_rows if source == "crm" else erp_rows
        return records_from_rows(
            source,
            rows,
            timezone_name=self.config.business_timezone,
            day_first=self.config.date_day_first,
            superapp_erp_field=self.config.superapp_erp_field,
            source_file=f"fixture/{source}.csv",
            start=start,
            end=end,
        )

    def read_all(self, source: str) -> list[SourceRecord]:
        from services.datalake.fixture_data import build_fixture_rows

        crm_rows, erp_rows = build_fixture_rows(self._today())
        rows = crm_rows if source == "crm" else erp_rows
        return records_from_rows(
            source,
            rows,
            timezone_name=self.config.business_timezone,
            day_first=self.config.date_day_first,
            superapp_erp_field=self.config.superapp_erp_field,
            source_file=f"fixture/{source}.csv",
        )

    def read_raw_rows(self, source: str, start: date | None = None, end: date | None = None) -> list[dict[str, object]]:
        """Return unparsed rows, including the ones the normalizer skips. The caller filters by date."""
        from services.datalake.fixture_data import build_fixture_rows

        del start, end
        crm_rows, erp_rows = build_fixture_rows(self._today())
        return list(crm_rows if source == "crm" else erp_rows)

    def available_period(self) -> tuple[date, date] | None:
        days = [row.business_date for source in ("crm", "erp") for row in self.read_all(source) if row.business_date]
        return (min(days), max(days)) if days else None


class AdlsLakeReader:
    """Read CSV or Parquet files from ADLS Gen2. Files are never modified."""

    def __init__(self, config) -> None:
        self.config = config
        self._filesystem = None

    def _client(self):
        if self._filesystem is not None:
            return self._filesystem
        try:
            from azure.storage.filedatalake import DataLakeServiceClient
        except ImportError as exc:
            raise ConfigurationError("azure-storage-file-datalake is not installed.") from exc
        try:
            if self.config.use_managed_identity:
                from azure.identity import DefaultAzureCredential

                service = DataLakeServiceClient(account_url=self.config.data_lake_account_url, credential=DefaultAzureCredential())
            elif self.config.azure_storage_connection_string:
                service = DataLakeServiceClient.from_connection_string(self.config.azure_storage_connection_string)
            else:
                raise ConfigurationError("Set AZURE_STORAGE_CONNECTION_STRING or USE_MANAGED_IDENTITY to read the Data Lake.")
            self._filesystem = service.get_file_system_client(self.config.data_lake_container)
        except ConfigurationError:
            raise
        except Exception as exc:
            raise DataSourceError(f"Could not connect to container '{self.config.data_lake_container}'.") from exc
        return self._filesystem

    def read_source(self, source: str, start: date, end: date) -> list[SourceRecord]:
        padding = max(self.config.cross_date_past_days, self.config.cross_date_future_days) + 1
        return self._read_files(
            source,
            start=start,
            end=end,
            window_start=start - timedelta(days=padding),
            window_end=end + timedelta(days=padding),
        )

    def read_all(self, source: str) -> list[SourceRecord]:
        return self._read_files(source)

    def _file_names(self, source: str) -> list[str]:
        prefix = self.config.path_for_source(source)
        extension = ".parquet" if self.config.lake_file_format == "parquet" else ".csv"
        try:
            paths = self._client().get_paths(path=prefix or None, recursive=True)
            names = [str(item.name) for item in paths if not getattr(item, "is_directory", False)]
        except DataSourceError:
            raise
        except Exception as exc:
            raise DataSourceError(f"Could not list Data Lake path '{prefix or '/'}'.") from exc
        return [name for name in names if name.lower().endswith(extension)][: self.config.lake_max_files]

    def read_raw_rows(self, source: str, start: date | None = None, end: date | None = None) -> list[dict[str, object]]:
        """Return unparsed rows, including the ones the normalizer skips. The caller filters by date."""
        padding = timedelta(days=max(self.config.cross_date_past_days, self.config.cross_date_future_days) + 1)
        rows: list[dict[str, object]] = []
        for name in self._file_names(source):
            hinted = path_date(name)
            if hinted is not None and (
                (start is not None and hinted < start - padding) or (end is not None and hinted > end + padding)
            ):
                continue
            try:
                content = self._client().get_file_client(name).download_file().readall()
                rows.extend(parse_file(content, self.config.lake_file_format))
            except DataSourceError:
                raise
            except Exception as exc:
                raise DataSourceError(f"Could not read lake file '{name}'.") from exc
        return rows

    def available_period(self) -> tuple[date, date] | None:
        """First and last dated file. File names are enough, so no file is opened."""
        days = [day for source in ("crm", "erp") for day in map(path_date, self._file_names(source)) if day is not None]
        return (min(days), max(days)) if days else None

    def _read_files(
        self,
        source: str,
        *,
        start: date | None = None,
        end: date | None = None,
        window_start: date | None = None,
        window_end: date | None = None,
    ) -> list[SourceRecord]:
        prefix = self.config.path_for_source(source)
        extension = ".parquet" if self.config.lake_file_format == "parquet" else ".csv"
        try:
            paths = self._client().get_paths(path=prefix or None, recursive=True)
        except Exception as exc:
            raise DataSourceError(f"Could not list Data Lake path '{prefix or '/'}'.") from exc

        records: list[SourceRecord] = []
        seen = 0
        for item in paths:
            if getattr(item, "is_directory", False):
                continue
            name = str(item.name)
            if not name.lower().endswith(extension):
                continue
            seen += 1
            if seen > self.config.lake_max_files:
                logger.warning("Stopped after %s %s files. Narrow CRM_LAKE_PATH / ERP_LAKE_PATH or raise LAKE_MAX_FILES.", self.config.lake_max_files, source)
                break
            hinted = path_date(name)
            if (
                hinted is not None
                and window_start is not None
                and window_end is not None
                and (hinted < window_start or hinted > window_end)
            ):
                continue
            try:
                download = self._client().get_file_client(name).download_file()
                content = download.readall()
                rows = parse_file(content, self.config.lake_file_format)
            except DataSourceError:
                raise
            except Exception:
                logger.exception("Failed to read lake file %s", name)
                continue
            records.extend(
                records_from_rows(
                    source,
                    rows,
                    timezone_name=self.config.business_timezone,
                    day_first=self.config.date_day_first,
                    superapp_erp_field=self.config.superapp_erp_field,
                    source_file=name,
                    start=start,
                    end=end,
                )
            )
        logger.info("Read %s %s records from ADLS prefix '%s'", len(records), source.upper(), prefix)
        return records


class SynapseLakeReader:
    """Query the lake through Synapse serverless SQL. The lake itself is not modified."""

    def __init__(self, config) -> None:
        self.config = config

    def read_all(self, source: str) -> list[SourceRecord]:
        return self._read_rows(source)

    def read_source(self, source: str, start: date, end: date) -> list[SourceRecord]:
        return self._read_rows(source, start=start, end=end)

    def _read_rows(self, source: str, start: date | None = None, end: date | None = None) -> list[SourceRecord]:
        if not self.config.synapse_server or not self.config.synapse_user:
            raise ConfigurationError("SYNAPSE_SERVER and SYNAPSE_USER are required for synapse mode.")
        try:
            import pyodbc
        except ImportError as exc:
            raise ConfigurationError("Synapse mode requires pyodbc and ODBC Driver 18 for SQL Server.") from exc

        prefix = self.config.path_for_source(source)
        account = self.config.data_lake_account_url or "https://saaldatalakestorage.dfs.core.windows.net"
        bulk = f"{account}/{self.config.data_lake_container}/{prefix}/**"
        if self.config.lake_file_format == "parquet":
            openrowset = f"OPENROWSET(BULK '{bulk}', FORMAT = 'PARQUET') AS r"
        else:
            openrowset = (
                "OPENROWSET(BULK '{bulk}', FORMAT = 'CSV', PARSER_VERSION = '2.0', HEADER_ROW = TRUE) AS r".replace("{bulk}", bulk)
            )
        query = f"SELECT * FROM {openrowset}"
        connection_string = (
            "DRIVER={ODBC Driver 18 for SQL Server};"
            f"SERVER={self.config.synapse_server};"
            f"DATABASE={self.config.synapse_database};"
            f"UID={self.config.synapse_user};"
            f"PWD={self.config.synapse_password};"
            "Encrypt=yes;TrustServerCertificate=no;Connection Timeout=30;"
        )
        try:
            connection = pyodbc.connect(connection_string)
        except Exception as exc:
            raise DataSourceError("Could not connect to the Synapse SQL endpoint.") from exc
        try:
            cursor = connection.cursor()
            cursor.execute(query)
            columns = [column[0] for column in cursor.description]
            rows = [dict(zip(columns, row, strict=False)) for row in cursor.fetchall()]
        except Exception as exc:
            raise DataSourceError(f"Synapse query failed for {source.upper()} path '{prefix}'.") from exc
        finally:
            connection.close()
        return records_from_rows(
            source,
            rows,
            timezone_name=self.config.business_timezone,
            day_first=self.config.date_day_first,
            superapp_erp_field=self.config.superapp_erp_field,
            source_file=f"synapse/{prefix}",
            start=start,
            end=end,
        )


def build_lake_reader(config, clock=None) -> LakeReader:
    backend = config.resolved_backend
    if backend == "fixture":
        return FixtureLakeReader(config, clock=clock)
    if backend == "synapse":
        return SynapseLakeReader(config)
    if backend == "adls":
        return AdlsLakeReader(config)
    raise ConfigurationError(f"Unsupported DATA_BACKEND '{config.data_backend}'.")


def file_modified(item: object) -> datetime | None:
    raw = getattr(item, "last_modified", None)
    return raw if isinstance(raw, datetime) else None

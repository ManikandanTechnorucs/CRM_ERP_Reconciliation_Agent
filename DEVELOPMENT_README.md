# Developer guide

## Folder structure

```text
api.py                         FastAPI routes and the built chat UI
main.py                        Terminal chat and one-off jobs
config.py                      Environment configuration
services/calendar_utils.py     Business timezone and retention dates
services/bootstrap.py          Composition root
services/jobs.py               APScheduler and python -m services.jobs
services/datalake/             ADLS, Synapse, and fixture readers
services/cosmos/store.py       Cosmos DB and the in-memory cache
services/sync/                 Hourly sync and 7-day retention
services/reconciliation/      Normalization, comparison, and matching
services/reports/              Summary math and the Excel workbook
services/storage/              Latest file, history copies, downloads
services/reporting/            Date range loading and custom filters
services/ai/                   Scope, prompts, intent, orchestration
frontend/                      React chat
tests/                         Unit tests with no live Azure calls
scripts/list_lake.py           Read-only container listing
```

## Module responsibilities

- `config.py` loads a frozen `Config` from the environment. Secrets stay in `.env`.
- Data Lake readers only download files. There is no delete or upload method on a reader.
- `normalize_row` maps headers by a case-insensitive alias table and returns `None` when the invoice number is blank.
- `reconcile_date` is the only place that decides same-day, cross-date, mismatch, missing, and duplicate.
- `render_report` loads records, calls the engine, and stores the workbook. The language model is not on this path.
- `IntentService` may call Azure OpenAI. The welcome prompts and a deterministic parser still work when the model is not configured.
- Report storage writes history on every date report. Only the scheduler sets `scheduled=True`, which also replaces the latest file.

## Coding standards

- Python 3.12 style with `from __future__ import annotations` and explicit types.
- Frozen configuration, dataclasses for records, and Pydantic for the HTTP contract.
- Structured logging through `logging.getLogger(__name__)`. Exception text must not include connection strings or keys.
- Azure clients are constructed inside the classes that need them so unit tests can run without those services.
- Sync and retention take leases. A second acquire fails until the lease expires or is released.
- Snapshot sync replaces a day's cache from the extract. Incremental sync only upserts. Identical content hashes are not rewritten.

## Local setup

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
cd frontend
npm install
npm run build
```

`DATA_BACKEND` accepts `fixture`, `adls`, `synapse`, or `auto`. `auto` uses Synapse when `LAKE_ACCESS_MODE=synapse` and a server is set, otherwise ADLS when storage credentials exist, otherwise the fixture reader.

`COSMOS_ENDPOINT` is optional for local runs. Without it, the 7-day cache stays in the API process. `USE_MANAGED_IDENTITY=true` switches Data Lake, Blob, and Cosmos to `DefaultAzureCredential`.

## Data Lake contract

Files live under `CRM_LAKE_PATH` and `ERP_LAKE_PATH` in `DATA_LAKE_CONTAINER`. `LAKE_FILE_FORMAT` selects `.csv` or `.parquet`. CSV files use a header row. Column names may differ in case, spaces, and hyphens; see `services/reconciliation/fields.py`.

`LAKE_FILE_LAYOUT=daily_snapshot` treats each successful read as the full picture for the dates in that window. `incremental` only upserts. `LAKE_MAX_FILES` caps a single read.

`scripts/list_lake.py` prints paths and extensions. It does not download file bodies and does not change the lake. The initial listing of `synapsecontainer` returned no paths.

Synapse mode runs `OPENROWSET` against the same prefix. The SQL login needs permission to read the lake. The password is not written to logs.

## API integration

`POST /api/chat` returns `response_type`, `answer`, `preview`, `source`, and `download_url`. `source` is `cosmos`, `datalake`, or `blob`. Preview totals are formatted strings produced by the reconciliation engine.

`GET /api/reports/{report_id}/download` streams the workbook. The id is the encoded blob path and must start with `reports/`.

## Testing

```powershell
pytest -q
```

Tests force `DATA_BACKEND=fixture` and do not call Azure. They cover normalization, invoice matching, amount tolerance, cross-date windows, duplicates, retention across the Dubai midnight, summary variances, source selection, welcome prompts, and the Excel sheets.

## Debugging

- `GET /api/health` shows the backend, whether Cosmos and the model are configured, and the reconcile clock.
- Sync and retention log counts, failures, and elapsed time.
- Set `LOG_LEVEL=DEBUG` only on a workstation. Do not log raw credentials.
- `ENABLE_SCHEDULER=false` keeps the API from firing jobs while you debug a single request.

# CRM-ERP Reconciliation Agent

The agent reconciles CRM and ERP transactions for finance users. It reads both sources from Azure Data Lake, keeps a rolling 7-day cache in Azure Cosmos DB, and writes Excel workbooks to Azure Blob Storage. Natural-language questions are interpreted by Azure OpenAI when that is configured. Every count, match, and amount is calculated in Python from the records that were actually read.

CRM and ERP applications are never called. The Data Lake remains the source of truth and is never modified.

## Technology

- Python 3.12, FastAPI, and APScheduler
- Azure Data Lake Storage Gen2 (CSV or Parquet)
- Optional Azure Synapse serverless SQL over the same paths
- Azure Cosmos DB for the 7-day transaction cache, job leases, and match audit
- Azure Blob Storage for Excel reports
- Azure OpenAI for intent extraction
- React, Vite, and Tailwind for the finance chat

## Architecture

```text
Data Lake  ---> hourly sync ---> Cosmos DB (7 calendar days)
                    |                    |
                    |                    v
                    +--------> reconciliation engine ---> Excel ---> Blob Storage
                                         ^
                                         |
                              chat UI --> intent extraction
```

Inside the latest 7 calendar days, questions are answered from Cosmos DB. Older dates are read from the Data Lake and run through the same matching rules. Business dates use `BUSINESS_TIMEZONE` (default `Asia/Dubai`).

## Reconciliation schedule

| Job | When | What it does |
|---|---|---|
| Sync | Every hour at minute 10 | Reads the retention window plus the future-date padding |
| Reconciliation | 00:00 and 07:00 | Syncs the match window, then writes yesterday's workbook |
| Retention | 00:30 | Deletes cached rows older than the 7-day window |

Both daily runs keep a history file. The 07:00 run replaces `reports/latest/reconciliation-summary.xlsx`.

## Installation

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Fill `.env` with the Data Lake, Cosmos DB, Blob, and Azure OpenAI settings. Do not commit `.env`.

Synapse SQL mode also needs `pyodbc` and ODBC Driver 18 for SQL Server. The default reader is ADLS, so that driver is not required for a normal run.

At the time of setup, container `synapsecontainer` existed and contained no files. Place CRM extracts under `CRM_LAKE_PATH` and ERP extracts under `ERP_LAKE_PATH`. Set `LAKE_FILE_FORMAT` to `csv` or `parquet`.

For a local walkthrough before files are loaded, set `DATA_BACKEND=fixture`. That mode uses built-in sample rows and does not call Azure.

## Run

```powershell
cd frontend
npm install
npm run build
cd ..
uvicorn api:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`.

Other entry points:

```powershell
python main.py
python -m services.jobs sync
python -m services.jobs retain
python -m services.jobs reconcile
pytest -q
```

On Azure App Service, use `startup.sh` and one worker so the scheduler cannot run twice in the same instance. A Cosmos lease also stops overlapping runs.

## API

- `GET /api/health`
- `GET /api/suggestions`
- `POST /api/chat` with `{ "message": "...", "session_id": "..." }`
- `GET /api/reports/yesterday?lang=en` returns `download_url`, or a `message` when there is no data
- `GET /api/reports/{report_id}/download` names the file `CRM-ERP-Reconciliation-<report dates>-<download date and time>.xlsx`, for example `CRM-ERP-Reconciliation-26 Dec 2026-29 Dec 2026 11.39 PM.xlsx`. The time is in `BUSINESS_TIMEZONE`.

## Welcome cards

- **Previous day summary** asks for yesterday's report in the chat.
- **Download previous day summary** downloads the full workbook and leaves the welcome screen open.

Both use the latest stored report for yesterday when one exists, and otherwise build it.

## Documentation

- [DEVELOPMENT_README.md](DEVELOPMENT_README.md) — modules, standards, and tests
- [BUSINESS_FLOW_README.md](BUSINESS_FLOW_README.md) — matching, tolerance, retention, and the workbook
- [AI_TRAINING_AND_PROMPTING_README.md](AI_TRAINING_AND_PROMPTING_README.md) — intent, scope, and sample questions

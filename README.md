# Finance ETL Pipeline

A modular financial data pipeline that extracts, transforms, and loads personal finance data from the Plaid API into a structured analytical store. The pipeline is designed to mirror an enterprise Azure Data Lake Storage Gen2 architecture, making it a realistic reference for cloud-based financial data engineering.

## Project Scope

This pipeline covers three layers of a classic ETL architecture:

**Extraction** pulls raw data from the Plaid API on an incremental basis, landing timestamped JSON files partitioned by date. It is the foundation of the pipeline and the first layer to be completed.

**Transformation** reads the raw JSON files, flattens nested Plaid structures into clean tabular rows, and maintains master CSV files through an upsert pattern. It runs automatically after every successful extraction. This layer is complete.

**Loading** moves the transformed CSVs into a SQLite database with real types, primary keys, and foreign keys, where the data becomes queryable with SQL. It runs automatically after every transformation. This layer is complete.

**Dashboard** is a Streamlit app reading from the database, showing balances, spending by category, cash flow over time, and top merchants.

---

## What Has Been Built

### Extraction Layer

The extraction layer is complete and tested against live Plaid Sandbox. It covers three Plaid endpoints:

1. `/transactions/sync` — incremental cursor-based sync that returns only new, modified, and removed transactions since the last run, rather than pulling full history every time
2. `/accounts/get` — account metadata for the linked institution
3. `/accounts/balance/get` — real-time balance snapshot for each account

**Landing zone layout** mirrors an ADLS Gen2 folder hierarchy with date-first partitioning:

```
data/raw/
    2026-06-12/
        transactions/
            transactions_20260612T143205Z.json
        accounts/
            accounts_20260612T143205Z.json
        balances/
            balances_20260612T143205Z.json
        manifest_20260612T143205Z.json
```

Every landed file is wrapped in a metadata envelope containing the run ID, endpoint name, extraction timestamp, and record count, so each file is self-describing without relying on its path alone.

**The cursor** is the most important piece of state in this layer. Plaid's `/transactions/sync` endpoint works like a bookmark: after every run it returns a cursor string representing the exact point in time you are caught up to. On the next run, you send that cursor back and Plaid returns only the delta. The cursor is always saved to disk strictly after the data file has been written, never before. This ordering guarantee means a failed write can never silently lose transactions — Plaid will resend the same delta on the next run.

**Run manifests** are written after every run (including failed runs) and record the run ID, start and end time, status, cursor before and after, per-endpoint file paths and record counts, and any error message. They serve as the audit trail for the pipeline.

**Failure handling** uses exponential backoff with three retries for transient errors (rate limits, server errors, network failures). Any run that still fails after retries aborts immediately, leaves the cursor untouched, and writes a failure manifest.

### Package Structure

```
extraction/
    config.py         loads credentials from .env, defines paths and retry constants
    state.py          persists the Plaid access token and sync cursor between runs
    plaid_client.py   builds the API client and bootstraps a sandbox bank connection
    extractors.py     one fetch function per endpoint with shared retry logic
    landing.py        writes raw JSON files and the run manifest to disk
    runner.py         run_extraction() orchestrator tying all modules together
    __main__.py       CLI entry point (python -m extraction or --dry-run)
```

### Test Suite

`test_extraction.py` runs against real Plaid Sandbox and asserts three success criteria:

1. Files land in the correct date and endpoint partitions for all three endpoints
2. Landed JSON passes a structural schema check (required keys present per record type)
3. A second extraction run resumes from the saved cursor and returns a small delta rather than re-pulling full history, proving incremental behavior works end to end

---

### Transformation Layer

The transformation layer is complete and tested. It runs automatically at the end of every successful extraction run, and can also be replayed standalone against any past run's manifest.

It maintains three master CSV files in `data/transformed/`:

1. `transactions.csv` holds one row per transaction and is upserted each run keyed on `transaction_id`. New transactions are inserted, modified ones are replaced in place, and removed ones are deleted. Nested structures (`personal_finance_category`, `location`, the first `counterparties` entry) are flattened into prefixed columns such as `category_primary` and `location_city`.
2. `accounts.csv` holds one row per account, upserted on `account_id`. The `balances` sub object is flattened into `balance_available`, `balance_current`, `balance_limit`, and `balance_iso_currency_code` columns.
3. `balances.csv` shares the account schema but is a point in time snapshot, overwritten in full every run rather than upserted.

Every row carries two provenance columns, `etl_run_id` and `etl_extracted_at_utc`, so any value can be traced back to the exact raw file and extraction run that produced it.

Columns that are always null in Sandbox and carry no analytical value (legacy `category` fields, `payment_meta`, logo URLs, and similar) are dropped. The column allowlists in `transformation/config.py` are the single source of truth for the output schema.

**Amount sign convention.** Plaid's convention is preserved: a positive amount is money flowing out of the account (an expense) and a negative amount is money flowing in (income or a refund). This is the opposite of the usual accounting convention, so downstream consumers must account for it.

```
transformation/
    config.py         output paths and column allowlists
    readers.py        reads raw JSON envelopes using the run manifest
    flatteners.py     pure flatten functions, one per entity
    upsert.py         CSV read, merge, and write logic
    runner.py         run_transformation() orchestrator
    __main__.py       standalone CLI for replaying a past run
```

`test_transformation.py` runs against real Plaid Sandbox and asserts that output files match the configured schema exactly, flattened values match the raw source, the upsert handles add, modify, remove, and conflict cases correctly, balances are replaced rather than accumulated, and a zero delta run leaves the master file untouched.

### Load Layer

The load layer is complete and tested. It reads the three master CSVs and loads them into a single file SQLite database at `data/finance.db`, where the data gains what CSVs cannot provide: real types, query ability, and enforced relationships.

Three tables:

1. `accounts` holds one row per account, upserted on `account_id` each run.
2. `transactions` holds one row per transaction, upserted on `transaction_id`. The `account_id` column is a foreign key to `accounts`, so the database rejects any transaction referencing an account that does not exist. Amounts are stored as REAL, dates as DATE, pending as BOOLEAN.
3. `balance_snapshots` is the table the CSVs cannot replicate. Because `balances.csv` is overwritten every run, history is lost at the file level. The load layer appends one timestamped row per account every run, building the balance history that powers trend charts. A UNIQUE constraint on `(run_id, account_id)` means replaying a run can never double insert.

Every load operation is idempotent: loading the same data twice produces identical tables. This is verified by a dedicated test, since silent double counting is the failure mode that would quietly corrupt every dashboard metric.

```
load/
    config.py     database path and table DDL in one reviewable place
    schema.py     connection handling and CREATE TABLE IF NOT EXISTS
    loaders.py    CSV reading, type casting, and upsert SQL
    runner.py     run_load() orchestrator
    __main__.py   standalone CLI for reloading without the API
```

`test_load.py` asserts that table row counts match the master CSVs exactly, a double load changes nothing, SQL returns real types rather than strings, the foreign key rejects orphan transactions, and balance snapshots accumulate one set per pipeline run.

### Dashboard

`dashboard.py` is a Streamlit app that reads directly from the SQLite database. Launch it with:

```bash
.venv/bin/streamlit run dashboard.py
```

Four sections, all responding to a date range filter in the sidebar:

1. Balances: KPI cards for assets, amounts owed, and net position, plus a balance over time line chart fed by the snapshots table and a current balances table.
2. Spending by category: donut chart and detail table of expenses grouped by Plaid's personal finance categories.
3. Cash flow: monthly income versus expense bars with a net line and summary totals.
4. Merchants and transactions: top merchants ranked by total spend and the largest individual transactions.

The dashboard flips Plaid's sign convention at display time only, so charts read naturally (income up, expenses down) while the stored data stays faithful to the source. Note that Sandbox generates a limited transaction history, so time series charts will be sparse until the pipeline has run over a longer period.

---

## Setup

```bash
git clone <repo-url>
cd finance_etl
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
# Fill in PLAID_CLIENT_ID and PLAID_SECRET from dashboard.plaid.com
```

**Run a dry run** (hits the API, prints results, saves nothing):
```bash
.venv/bin/python -m extraction --dry-run
```

**Run the full pipeline** (extract, transform, and load in one command):
```bash
.venv/bin/python -m extraction
```

**Launch the dashboard**:
```bash
.venv/bin/streamlit run dashboard.py
```

**Reload the database** from the current master CSVs without calling the Plaid API:
```bash
.venv/bin/python -m load
```

**Replay a transformation** against a past run without calling the Plaid API:
```bash
.venv/bin/python -m transformation data/raw/2026-06-12/manifest_20260612T155255Z.json
```

**Run the test suites**:
```bash
.venv/bin/python -m pytest test_extraction.py test_transformation.py test_load.py -v
```

To start completely fresh (new sandbox item, full history re-pull), delete `state/plaid_state.json`.

---

## Important Notes

The `state/` and `data/` directories are gitignored. The state file holds your Plaid access token; the data directory holds raw financial data. Neither should ever be committed.

The pipeline currently enforces Sandbox-only mode at the config level. A guard in `config.py` will raise an error if `PLAID_ENV` is set to anything other than `sandbox`, preventing accidental runs against a live bank connection.

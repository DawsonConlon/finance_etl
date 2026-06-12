# Finance ETL Pipeline

A modular financial data pipeline that extracts, transforms, and loads personal finance data from the Plaid API into a structured analytical store. The pipeline is designed to mirror an enterprise Azure Data Lake Storage Gen2 architecture, making it a realistic reference for cloud-based financial data engineering.

## Project Scope

This pipeline covers three layers of a classic ETL architecture:

**Extraction** pulls raw data from the Plaid API on an incremental basis, landing timestamped JSON files partitioned by date. It is the foundation of the pipeline and the first layer to be completed.

**Transformation** will clean, normalize, and enrich the raw JSON payloads into structured tabular data ready for analysis. This layer has not yet been built.

**Loading** will move the transformed data into a target analytical store (schema TBD during planning). This layer has not yet been built.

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

## What Is Coming Next

### Transformation Layer (planned)

The transformation layer will read the raw JSON files from the landing zone and produce clean, structured output. Planned work includes:

1. Parsing and flattening nested Plaid response structures into flat tabular records
2. Standardizing data types (amounts as Decimal, dates as date objects, enums normalized)
3. Deduplication and handling of modified and removed transaction records across runs
4. Enrichment — likely category normalization and merchant name cleaning
5. Schema validation before output is passed to the load layer
6. Writing transformed output to a separate partition (format TBD: Parquet or CSV)

### Load Layer (planned)

The load layer will move transformed data into the target analytical store. The target schema and database technology will be decided during transformation planning.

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

**Run a full extraction** (lands files, advances cursor):
```bash
.venv/bin/python -m extraction
```

**Run the test suite**:
```bash
.venv/bin/python -m pytest test_extraction.py -v
```

To start completely fresh (new sandbox item, full history re-pull), delete `state/plaid_state.json`.

---

## Important Notes

The `state/` and `data/` directories are gitignored. The state file holds your Plaid access token; the data directory holds raw financial data. Neither should ever be committed.

The pipeline currently enforces Sandbox-only mode at the config level. A guard in `config.py` will raise an error if `PLAID_ENV` is set to anything other than `sandbox`, preventing accidental runs against a live bank connection.

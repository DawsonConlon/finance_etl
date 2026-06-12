"""Load layer of the financial data ETL pipeline.

This layer moves the transformed master CSVs into a SQLite database
(data/finance.db) where the data becomes queryable with real SQL, real
types, and enforced keys. Three tables:

    accounts           — one row per account, upserted each run
    transactions       — one row per transaction, upserted each run,
                         foreign key to accounts
    balance_snapshots  — one row per account APPENDED every run with the
                         run timestamp. This is the table the CSVs cannot
                         replicate: because balances.csv is overwritten
                         each run, only the database keeps balance history,
                         which is what makes balance-over-time charts
                         possible in the dashboard.

All loads are idempotent: re-loading the same data produces identical
tables (upserts by primary key; snapshots are keyed on run_id + account
so a replayed run never double-inserts).

Modules
-------
config   : Database path and table DDL.
schema   : Creates tables (types, primary keys, foreign keys) if missing.
loaders  : Reads master CSVs, casts text back to real types, upserts.
runner   : run_load() orchestrator.
"""

from load.runner import run_load

__all__ = ["run_load"]

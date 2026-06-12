"""Integration tests for the load layer.

Agreed success criteria for a green run:

1. Row counts match the source CSVs — after a load, the transactions
   and accounts tables hold exactly as many rows as the master CSVs.
2. Idempotency — loading the same data a second time leaves every
   table's row count unchanged. This is the load layer's equivalent of
   the extraction cursor test: it guards the silent double-counting
   failure mode that would corrupt every dashboard metric.

Bonus structural assertions: real types come back from SQL (amount as
float), the foreign key on transactions.account_id actually rejects
orphan rows, and balance snapshots accumulate across distinct runs.

The fixture runs the full pipeline once (extract -> transform -> load)
against real Plaid Sandbox.

Run with:  pytest test_load.py -v
"""

import csv
import logging
import sqlite3

import pytest

from extraction.runner import run_extraction
from load.runner import run_load
from load.schema import get_connection
from transformation.config import ACCOUNTS_CSV, TRANSACTIONS_CSV

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)


@pytest.fixture(scope="module")
def pipeline_run():
    """Run the full pipeline once (extraction auto-chains transform + load)."""
    return run_extraction()


def csv_row_count(csv_path):
    """Count data rows in a master CSV (excluding the header)."""
    with open(csv_path, "r", encoding="utf-8", newline="") as f:
        return sum(1 for _ in csv.DictReader(f))


def table_count(conn, table):
    """Row count of one database table."""
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


# ---------------------------------------------------------------------------
# Criterion 1: database row counts match the source CSVs
# ---------------------------------------------------------------------------

def test_row_counts_match_csvs(pipeline_run):
    """transactions and accounts tables mirror the master CSVs exactly."""
    conn = get_connection()
    try:
        assert table_count(conn, "transactions") == csv_row_count(TRANSACTIONS_CSV)
        assert table_count(conn, "accounts") == csv_row_count(ACCOUNTS_CSV)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Criterion 2: idempotency — double load changes nothing
# ---------------------------------------------------------------------------

def test_double_load_is_idempotent(pipeline_run):
    """Re-loading identical data must not change any table's row count."""
    conn = get_connection()
    try:
        before = {t: table_count(conn, t)
                  for t in ["transactions", "accounts", "balance_snapshots"]}
    finally:
        conn.close()

    run_load()  # second load of the exact same CSVs

    conn = get_connection()
    try:
        after = {t: table_count(conn, t)
                 for t in ["transactions", "accounts", "balance_snapshots"]}
    finally:
        conn.close()
    assert after == before, f"double load changed row counts: {before} -> {after}"


# ---------------------------------------------------------------------------
# Structural assertions: types, foreign keys, snapshot history
# ---------------------------------------------------------------------------

def test_types_come_back_real(pipeline_run):
    """SQL returns real types, not the CSV's strings."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT amount, pending, date FROM transactions LIMIT 1"
        ).fetchone()
        assert isinstance(row["amount"], float)
        assert row["pending"] in (0, 1)
        # date is stored as ISO text in SQLite but must parse as a date
        assert len(row["date"]) == 10 and row["date"][4] == "-"

        balance = conn.execute(
            "SELECT balance_current FROM accounts "
            "WHERE balance_current IS NOT NULL LIMIT 1"
        ).fetchone()
        assert isinstance(balance["balance_current"], float)
    finally:
        conn.close()


def test_foreign_key_rejects_orphan_transaction(pipeline_run):
    """Inserting a transaction for a nonexistent account must fail."""
    conn = get_connection()
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO transactions (transaction_id, account_id, amount, date) "
                "VALUES ('txn_orphan_test', 'account_that_does_not_exist', 1.0, "
                "'2026-06-12')"
            )
    finally:
        conn.close()


def test_balance_snapshots_accumulate_across_runs(pipeline_run):
    """A second pipeline run appends a new snapshot per account."""
    conn = get_connection()
    try:
        runs_before = conn.execute(
            "SELECT COUNT(DISTINCT run_id) FROM balance_snapshots"
        ).fetchone()[0]
        accounts = table_count(conn, "accounts")
    finally:
        conn.close()

    run_extraction()  # full second pipeline run (new run_id, new snapshots)

    conn = get_connection()
    try:
        runs_after = conn.execute(
            "SELECT COUNT(DISTINCT run_id) FROM balance_snapshots"
        ).fetchone()[0]
        total = table_count(conn, "balance_snapshots")
        per_run = conn.execute(
            "SELECT run_id, COUNT(*) AS n FROM balance_snapshots GROUP BY run_id"
        ).fetchall()
    finally:
        conn.close()

    assert runs_after == runs_before + 1, "second run must add one snapshot run"
    assert all(r["n"] == accounts for r in per_run), \
        "every run must snapshot every account exactly once"
    assert total == runs_after * accounts

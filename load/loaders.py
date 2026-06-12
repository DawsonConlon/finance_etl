"""Reading the master CSVs and loading them into SQLite.

CSV files store every value as text, so each loader's first job is to
cast values back to their real types (floats, booleans, NULLs) before
inserting. The casting rules live in one place per entity so the CSV
and database schemas cannot drift apart silently.

Idempotency guarantees:
  * accounts / transactions use INSERT OR REPLACE keyed on their primary
    key — loading the same CSV twice yields identical tables.
  * balance snapshots use INSERT OR IGNORE with a UNIQUE(run_id,
    account_id) constraint — replaying a run cannot double-insert.
"""

import csv
import logging

from transformation.config import (
    ACCOUNT_COLUMNS,
    ACCOUNTS_CSV,
    BALANCES_CSV,
    TRANSACTION_COLUMNS,
    TRANSACTIONS_CSV,
)

logger = logging.getLogger(__name__)

# Columns that must be cast from CSV text back to a real type.
_TRANSACTION_FLOATS = {"amount", "location_lat", "location_lon"}
_ACCOUNT_FLOATS = {"balance_available", "balance_current", "balance_limit"}
_TRANSACTION_BOOLS = {"pending"}


def _cast(value, column, float_columns, bool_columns):
    """Cast one CSV cell back to its real type for the database.

    Args:
        value (str): the raw cell text from the CSV.
        column (str): column name, used to pick the cast rule.
        float_columns (set): columns to cast to float.
        bool_columns (set): columns to cast to 0/1 integers.

    Returns:
        The typed value: None for empty cells, float / int(bool) for
        typed columns, the original string otherwise.
    """
    if value == "" or value is None:
        return None
    if column in float_columns:
        return float(value)
    if column in bool_columns:
        # The CSV holds Python's str(bool) output: "True" / "False".
        return 1 if value == "True" else 0
    return value


def _read_csv_rows(csv_path):
    """Read a master CSV and return its rows as dicts (all values text)."""
    with open(csv_path, "r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def load_accounts(conn):
    """Upsert all rows from accounts.csv into the accounts table.

    Loaded before transactions so the foreign key on
    transactions.account_id always has its targets in place.

    Args:
        conn (sqlite3.Connection): open database connection.

    Returns:
        int: number of rows upserted.
    """
    rows = _read_csv_rows(ACCOUNTS_CSV)
    placeholders = ", ".join("?" for _ in ACCOUNT_COLUMNS)
    sql = (f"INSERT OR REPLACE INTO accounts ({', '.join(ACCOUNT_COLUMNS)}) "
           f"VALUES ({placeholders})")
    for row in rows:
        conn.execute(sql, [
            _cast(row[col], col, _ACCOUNT_FLOATS, set()) for col in ACCOUNT_COLUMNS
        ])
    conn.commit()
    logger.info("accounts: %d rows upserted", len(rows))
    return len(rows)


def load_transactions(conn):
    """Upsert all rows from transactions.csv into the transactions table.

    Args:
        conn (sqlite3.Connection): open database connection.

    Returns:
        int: number of rows upserted.
    """
    rows = _read_csv_rows(TRANSACTIONS_CSV)
    placeholders = ", ".join("?" for _ in TRANSACTION_COLUMNS)
    sql = (f"INSERT OR REPLACE INTO transactions ({', '.join(TRANSACTION_COLUMNS)}) "
           f"VALUES ({placeholders})")
    for row in rows:
        conn.execute(sql, [
            _cast(row[col], col, _TRANSACTION_FLOATS, _TRANSACTION_BOOLS)
            for col in TRANSACTION_COLUMNS
        ])
    conn.commit()
    logger.info("transactions: %d rows upserted", len(rows))
    return len(rows)


def append_balance_snapshots(conn):
    """Append this run's balance readings to the balance_snapshots table.

    balances.csv is overwritten by every transformation run, so this
    append is the only place balance history survives. The run_id and
    extraction timestamp already stamped on each CSV row identify the
    snapshot moment. INSERT OR IGNORE plus the UNIQUE(run_id, account_id)
    constraint makes replays of the same run harmless.

    Args:
        conn (sqlite3.Connection): open database connection.

    Returns:
        int: number of snapshot rows actually inserted (0 on a replay).
    """
    rows = _read_csv_rows(BALANCES_CSV)
    sql = ("INSERT OR IGNORE INTO balance_snapshots "
           "(run_id, account_id, snapshot_at_utc, balance_available, "
           "balance_current, balance_limit, balance_iso_currency_code) "
           "VALUES (?, ?, ?, ?, ?, ?, ?)")
    inserted = 0
    for row in rows:
        cursor = conn.execute(sql, [
            row["etl_run_id"],
            row["account_id"],
            row["etl_extracted_at_utc"],
            _cast(row["balance_available"], "balance_available", _ACCOUNT_FLOATS, set()),
            _cast(row["balance_current"], "balance_current", _ACCOUNT_FLOATS, set()),
            _cast(row["balance_limit"], "balance_limit", _ACCOUNT_FLOATS, set()),
            row["balance_iso_currency_code"] or None,
        ])
        inserted += cursor.rowcount
    conn.commit()
    logger.info("balance_snapshots: %d new rows appended (%d in CSV)",
                inserted, len(rows))
    return inserted

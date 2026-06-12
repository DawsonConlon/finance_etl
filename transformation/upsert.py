"""CSV read / merge / write logic for the master output files.

The upsert pattern: read the whole master CSV into memory as a dict
keyed on the primary key, apply this run's changes, then rewrite the
file in full. Simple and correct at sandbox volumes; the package
docstring notes that production volumes will need a database instead.

None values are written as empty cells (csv module default). Reading a
CSV back returns every field as a string — callers comparing values
against the raw payload must account for that (the test suite does).
"""

import csv
import logging

from transformation.config import (
    ACCOUNT_COLUMNS,
    ACCOUNTS_CSV,
    BALANCE_COLUMNS,
    BALANCES_CSV,
    TRANSACTION_COLUMNS,
    TRANSACTIONS_CSV,
    TRANSFORMED_DATA_DIR,
)

logger = logging.getLogger(__name__)


def _read_master(csv_path, key_column):
    """Load an existing master CSV into a dict keyed on its primary key.

    Args:
        csv_path (Path): the master CSV file.
        key_column (str): column to use as the dict key
            ("transaction_id" or "account_id").

    Returns:
        dict: ``{key_value: row_dict}``. Empty on first run (file does
        not exist yet).
    """
    if not csv_path.exists():
        return {}
    with open(csv_path, "r", encoding="utf-8", newline="") as f:
        return {row[key_column]: row for row in csv.DictReader(f)}


def _write_master(csv_path, columns, table):
    """Rewrite a master CSV in full from the in-memory table.

    Args:
        csv_path (Path): destination file.
        columns (list[str]): ordered column header (from config.py).
        table (dict): ``{key_value: row_dict}`` to write out.
    """
    TRANSFORMED_DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(table.values())


def upsert_transactions(added_rows, modified_rows, ids_to_remove):
    """Merge one run's transaction delta into transactions.csv.

    Merge order is fixed and matters:
      1. removed  — delete by transaction_id (silent no-op if absent,
                    which legitimately happens when re-running a
                    transformation against the same raw files).
      2. modified — insert-or-replace by transaction_id.
      3. added    — insert-or-replace by transaction_id. If the same id
                    somehow appears in both modified and added, the
                    added record wins because it is applied last; both
                    represent current state, so nothing is lost.

    Args:
        added_rows (list[dict]): flattened rows from the run's ``added`` list.
        modified_rows (list[dict]): flattened rows from ``modified``.
        ids_to_remove (list[str]): transaction_ids from ``removed``.

    Returns:
        int: total row count of transactions.csv after the merge.
    """
    table = _read_master(TRANSACTIONS_CSV, "transaction_id")

    for txn_id in ids_to_remove:
        table.pop(txn_id, None)
    for row in modified_rows:
        table[row["transaction_id"]] = row
    for row in added_rows:
        table[row["transaction_id"]] = row

    _write_master(TRANSACTIONS_CSV, TRANSACTION_COLUMNS, table)
    logger.info("transactions.csv: +%d added, ~%d modified, -%d removed -> %d total rows",
                len(added_rows), len(modified_rows), len(ids_to_remove), len(table))
    return len(table)


def upsert_accounts(rows):
    """Merge one run's account snapshot into accounts.csv.

    The accounts endpoint returns the full current snapshot every run
    (no added/modified/removed split), so every record is simply an
    insert-or-replace keyed on account_id. Accounts are never deleted
    automatically — a closed account just stops being updated.

    Args:
        rows (list[dict]): flattened account rows.

    Returns:
        int: total row count of accounts.csv after the merge.
    """
    table = _read_master(ACCOUNTS_CSV, "account_id")
    for row in rows:
        table[row["account_id"]] = row
    _write_master(ACCOUNTS_CSV, ACCOUNT_COLUMNS, table)
    logger.info("accounts.csv: %d upserted -> %d total rows", len(rows), len(table))
    return len(table)


def overwrite_balances(rows):
    """Replace balances.csv in full with this run's snapshot.

    Balances are a point-in-time reading, not a changelog, so the file
    always reflects only the most recent extraction run.

    Args:
        rows (list[dict]): flattened balance rows.

    Returns:
        int: row count of the new balances.csv.
    """
    table = {row["account_id"]: row for row in rows}
    _write_master(BALANCES_CSV, BALANCE_COLUMNS, table)
    logger.info("balances.csv: overwritten with %d rows", len(table))
    return len(table)

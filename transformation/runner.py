"""The run_transformation() orchestrator — entry point of the layer.

Given the manifest of a successful extraction run, this:

1. Reads the three raw JSON files the manifest points at.
2. Flattens every record into CSV-ready rows.
3. Upserts the transaction delta into transactions.csv (removed first,
   then modified, then added — see upsert.py for why order matters).
4. Upserts the account snapshot into accounts.csv.
5. Overwrites balances.csv with the fresh point-in-time snapshot.

Failure policy: exceptions propagate to the caller. There is no
transactional guarantee across the three output files — if the run
crashes after writing transactions.csv but before accounts.csv, the
outputs are momentarily inconsistent. Recovery is simply to re-run the
transformation against the same manifest:

    python -m transformation data/raw/<date>/manifest_<run_id>.json

which is safe because every operation here is idempotent (re-applying
the same delta yields the same result).
"""

import logging

from transformation.flatteners import (
    flatten_account,
    flatten_balance,
    flatten_transaction,
)
from transformation.readers import read_raw_file
from transformation.upsert import (
    overwrite_balances,
    upsert_accounts,
    upsert_transactions,
)
from load.runner import run_load

logger = logging.getLogger(__name__)


def run_transformation(manifest):
    """Transform one extraction run's raw files into the master CSVs.

    Args:
        manifest (dict): the run manifest returned by run_extraction()
            (or loaded from a manifest_<run_id>.json file). Only its
            ``endpoints`` file paths and ``run_id`` are used.

    Returns:
        dict: summary with keys ``run_id``, ``transactions_total``,
        ``accounts_total`` and ``balances_total`` — the total row counts
        of each master CSV after the run.
    """
    run_id = manifest["run_id"]
    logger.info("=== Transformation for run %s starting ===", run_id)

    # --- Read the raw files this run landed ---
    txn_data, txn_meta = read_raw_file("transactions", manifest)
    acct_data, acct_meta = read_raw_file("accounts", manifest)
    bal_data, bal_meta = read_raw_file("balances", manifest)

    # --- Flatten ---
    added_rows = [flatten_transaction(t, txn_meta) for t in txn_data["added"]]
    modified_rows = [flatten_transaction(t, txn_meta) for t in txn_data["modified"]]
    # Removed records only carry an id — no flattening needed.
    removed_ids = [t.get("transaction_id") for t in txn_data["removed"]]

    account_rows = [flatten_account(a, acct_meta) for a in acct_data["accounts"]]
    balance_rows = [flatten_balance(a, bal_meta) for a in bal_data["accounts"]]

    # --- Merge into the master CSVs ---
    transactions_total = upsert_transactions(added_rows, modified_rows, removed_ids)
    accounts_total = upsert_accounts(account_rows)
    balances_total = overwrite_balances(balance_rows)

    summary = {
        "run_id": run_id,
        "transactions_total": transactions_total,
        "accounts_total": accounts_total,
        "balances_total": balances_total,
    }
    logger.info("=== Transformation for run %s finished: %s ===", run_id, summary)

    # Master CSVs are up to date — load them into the SQLite database.
    # Idempotent, so replays of this run converge to the same DB state.
    run_load()
    return summary

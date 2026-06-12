"""The run_load() orchestrator — entry point of the load layer.

Loads the transformed master CSVs into the SQLite database:

1. Ensure the schema exists (idempotent CREATE TABLE IF NOT EXISTS).
2. Upsert accounts first — transactions reference them via foreign key.
3. Upsert transactions.
4. Append this run's balance snapshots (history accumulates here).

Every step is idempotent, so re-running the load (or replaying the whole
pipeline against the same data) always converges to the same database
state. Exceptions propagate to the caller.
"""

import logging

from load.loaders import append_balance_snapshots, load_accounts, load_transactions
from load.schema import ensure_schema, get_connection

logger = logging.getLogger(__name__)


def run_load():
    """Load the master CSVs into SQLite.

    No manifest argument is needed: the load layer always reads the
    current master CSVs in full, which already reflect every run that
    has been transformed.

    Returns:
        dict: summary with keys ``accounts_loaded``,
        ``transactions_loaded``, ``snapshots_appended`` and
        ``snapshot_total`` (lifetime row count of balance_snapshots).
    """
    logger.info("=== Load starting ===")
    conn = get_connection()
    try:
        ensure_schema(conn)
        accounts_loaded = load_accounts(conn)
        transactions_loaded = load_transactions(conn)
        snapshots_appended = append_balance_snapshots(conn)
        snapshot_total = conn.execute(
            "SELECT COUNT(*) FROM balance_snapshots"
        ).fetchone()[0]
    finally:
        conn.close()

    summary = {
        "accounts_loaded": accounts_loaded,
        "transactions_loaded": transactions_loaded,
        "snapshots_appended": snapshots_appended,
        "snapshot_total": snapshot_total,
    }
    logger.info("=== Load finished: %s ===", summary)
    return summary

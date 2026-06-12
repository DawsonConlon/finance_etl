"""Standalone CLI entry point: ``python -m load``.

Re-loads the current master CSVs into the SQLite database without
running extraction or transformation. Safe to run any number of times —
every load operation is idempotent.
"""

import logging
import sys

from load.runner import run_load


def main():
    """Run a load pass and print a summary."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    try:
        summary = run_load()
    except Exception:
        sys.exit(1)
    print(f"\nLoad succeeded: {summary['accounts_loaded']} accounts, "
          f"{summary['transactions_loaded']} transactions upserted, "
          f"{summary['snapshots_appended']} new balance snapshots "
          f"({summary['snapshot_total']} total in history)")


if __name__ == "__main__":
    main()

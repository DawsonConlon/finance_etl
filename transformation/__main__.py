"""Standalone CLI entry point: ``python -m transformation <manifest.json>``.

Re-runs the transformation against an already-extracted run without
touching the Plaid API. Useful for debugging the transform logic and
for recovery if a transformation failed partway through (the operations
are idempotent, so re-running is always safe).

The manifest path is the one written by the extraction run, e.g.:

    python -m transformation data/raw/2026-06-12/manifest_20260612T155258Z.json
"""

import json
import logging
import sys

from transformation.runner import run_transformation


def main():
    """Load a manifest from disk, run the transformation, print a summary."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    if len(sys.argv) != 2:
        print("Usage: python -m transformation <path/to/manifest_<run_id>.json>")
        sys.exit(2)

    with open(sys.argv[1], "r", encoding="utf-8") as f:
        manifest = json.load(f)

    try:
        summary = run_transformation(manifest)
    except Exception:
        sys.exit(1)
    print(f"\nTransformation for run {summary['run_id']} succeeded. "
          f"Master CSV row counts: transactions={summary['transactions_total']}, "
          f"accounts={summary['accounts_total']}, balances={summary['balances_total']}")


if __name__ == "__main__":
    main()

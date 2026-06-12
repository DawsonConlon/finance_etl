"""The run_extraction() orchestrator — the entry point of the layer.

A run does the following, in order:

1. Build the Plaid client and get our sandbox access token (bootstrapping
   a new sandbox item on the very first run).
2. Extract from all three endpoints: /transactions/sync (incremental via
   the saved cursor), /accounts/get, /accounts/balance/get.
3. Land each payload as a timestamped JSON file in the date partition.
4. Only after the transactions file is safely on disk, persist the new
   cursor (the order matters — see extraction.state docstring).
5. Write a run manifest summarizing everything.

Failure policy (fail-fast, as agreed): if any endpoint still fails after
retries, the run aborts, the cursor is left untouched, and a manifest
recording the failure is still written so there is an audit trail.
"""

import logging

from extraction.extractors import (
    fetch_accounts,
    fetch_balances,
    fetch_transactions_sync,
)
from extraction.landing import make_run_id, utc_now, write_landing_file, write_manifest
from extraction.plaid_client import build_client, get_access_token
from extraction.state import get_cursor, save_cursor
from transformation.runner import run_transformation

logger = logging.getLogger(__name__)


def run_extraction():
    """Run one full extraction pass against Plaid Sandbox.

    Returns:
        dict: the run manifest, with keys:
            ``run_id``, ``run_date``, ``started_at_utc``,
            ``finished_at_utc``, ``status`` ("success" or "failed"),
            ``cursor_before``, ``cursor_after``, ``endpoints`` (per-
            endpoint file path + record count), and ``error`` (None on
            success).

    Raises:
        Exception: re-raises whatever caused a failed run, after the
            failure manifest has been written.
    """
    started_at = utc_now()
    run_id = make_run_id(started_at)
    run_date = started_at.strftime("%Y-%m-%d")
    cursor_before = get_cursor()

    manifest = {
        "run_id": run_id,
        "run_date": run_date,
        "started_at_utc": started_at.isoformat(),
        "finished_at_utc": None,
        "status": "failed",  # flipped to "success" only at the very end
        "cursor_before": cursor_before,
        "cursor_after": cursor_before,  # only moves if the run succeeds
        "endpoints": {},
        "error": None,
    }

    logger.info("=== Extraction run %s starting (cursor: %s) ===",
                run_id, "saved" if cursor_before else "none — full history sync")
    try:
        client = build_client()
        access_token = get_access_token(client)

        # --- Extract ---
        transactions = fetch_transactions_sync(client, access_token, cursor_before)
        accounts = fetch_accounts(client, access_token)
        balances = fetch_balances(client, access_token)

        # --- Land (data first, cursor strictly afterwards) ---
        for endpoint, payload in [
            ("transactions", transactions),
            ("accounts", accounts),
            ("balances", balances),
        ]:
            file_path, record_count = write_landing_file(
                endpoint, payload, run_date, run_id
            )
            manifest["endpoints"][endpoint] = {
                "file": str(file_path),
                "record_count": record_count,
            }

        # Transactions are on disk — now it is safe to advance the bookmark.
        save_cursor(transactions["next_cursor"])
        manifest["cursor_after"] = transactions["next_cursor"]
        manifest["status"] = "success"

        # Extraction is complete and the cursor is persisted — hand the
        # manifest to the transformation layer. If it raises, extraction
        # still counts as succeeded (cursor already saved); recovery is
        # to re-run: python -m transformation <manifest file>.
        run_transformation(manifest)
        return manifest

    except Exception as exc:
        manifest["error"] = f"{type(exc).__name__}: {exc}"
        logger.error("Run %s FAILED: %s", run_id, manifest["error"])
        raise

    finally:
        manifest["finished_at_utc"] = utc_now().isoformat()
        write_manifest(manifest, run_date, run_id)
        logger.info("=== Extraction run %s finished: %s ===",
                    run_id, manifest["status"].upper())

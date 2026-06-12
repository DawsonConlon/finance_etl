"""Writing raw JSON files and the per-run manifest to the landing zone.

Folder layout (mirrors an ADLS Gen2 container, date-first partitioning):

    data/raw/
        2026-06-12/                      <- run date partition (UTC)
            transactions/
                transactions_20260612T143205Z.json
            accounts/
                accounts_20260612T143205Z.json
            balances/
                balances_20260612T143205Z.json
            manifest_20260612T143205Z.json   <- audit trail for the run

Every landed file wraps the payload in a small envelope with extraction
metadata (run id, endpoint, extraction time) so each file is
self-describing — the Load layer never has to infer where a file came
from based on its path alone.
"""

import json
import logging
from datetime import datetime, timezone

from extraction.config import RAW_DATA_DIR

logger = logging.getLogger(__name__)


def utc_now():
    """Return the current time as a timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def make_run_id(now):
    """Build the run id used in every filename for this run.

    Args:
        now (datetime): the run's start time (UTC).

    Returns:
        str: compact UTC timestamp, e.g. ``20260612T143205Z``.
    """
    return now.strftime("%Y%m%dT%H%M%SZ")


def write_landing_file(endpoint, payload, run_date, run_id):
    """Write one endpoint's raw payload to its partition in the landing zone.

    Args:
        endpoint (str): logical endpoint name, used for both the folder
            and the filename prefix ("transactions", "accounts",
            "balances").
        payload (dict): raw data to land, as returned by the extractor.
        run_date (str): partition folder name, ``YYYY-MM-DD`` (UTC).
        run_id (str): the run's timestamp id (shared by all files in the run).

    Returns:
        tuple[Path, int]: the written file's path and the number of
        records it contains (for the manifest).
    """
    partition_dir = RAW_DATA_DIR / run_date / endpoint
    partition_dir.mkdir(parents=True, exist_ok=True)
    file_path = partition_dir / f"{endpoint}_{run_id}.json"

    record_count = count_records(endpoint, payload)
    envelope = {
        "_extraction_metadata": {
            "run_id": run_id,
            "endpoint": endpoint,
            "extracted_at_utc": utc_now().isoformat(),
            "record_count": record_count,
        },
        "data": payload,
    }
    with open(file_path, "w", encoding="utf-8") as f:
        # default=str: Plaid payloads contain date/datetime objects that
        # json can't serialize natively — render them as ISO-ish strings.
        json.dump(envelope, f, indent=2, default=str)

    logger.info("Landed %d %s record(s) -> %s", record_count, endpoint, file_path)
    return file_path, record_count


def count_records(endpoint, payload):
    """Count the records in an endpoint payload, for the manifest.

    Args:
        endpoint (str): which endpoint the payload came from.
        payload (dict): the raw payload.

    Returns:
        int: transactions = added + modified + removed; accounts and
        balances = number of accounts.
    """
    if endpoint == "transactions":
        return (len(payload.get("added", []))
                + len(payload.get("modified", []))
                + len(payload.get("removed", [])))
    return len(payload.get("accounts", []))


def write_manifest(manifest, run_date, run_id):
    """Write the run manifest into the run-date partition.

    The manifest is the audit record of the run: what was extracted,
    where it landed, how the cursor moved, and whether anything failed.

    Args:
        manifest (dict): the assembled manifest (built by the runner).
        run_date (str): partition folder name, ``YYYY-MM-DD``.
        run_id (str): the run's timestamp id.

    Returns:
        Path: path of the written manifest file.
    """
    partition_dir = RAW_DATA_DIR / run_date
    partition_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = partition_dir / f"manifest_{run_id}.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, default=str)
    logger.info("Manifest written -> %s", manifest_path)
    return manifest_path

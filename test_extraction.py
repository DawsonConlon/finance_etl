"""Integration tests for the extraction layer, run against real Plaid Sandbox.

Agreed success criteria for a green run:

1. Files land in the correct partition — one JSON file per endpoint under
   ``data/raw/YYYY-MM-DD/<endpoint>/``.
2. Schema validation — landed JSON carries the required keys (a
   lightweight structural check, not a full JSON Schema).
3. Cursor persistence & incremental behaviour — run 1 saves a non-empty
   cursor after landing data; run 2 starts from that exact cursor and
   returns a delta instead of re-pulling full history.

The first extraction run is executed once per test session (module-scoped
fixture) and shared by the file/schema tests; the cursor test then
triggers a second run itself.

Run with:  pytest test_extraction.py -v
"""

import json
import logging
from pathlib import Path

import pytest

from extraction.runner import run_extraction
from extraction.state import get_cursor

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)

ENDPOINTS = ["transactions", "accounts", "balances"]

# Required keys per record type — the structural schema check.
TRANSACTION_REQUIRED_KEYS = {"transaction_id", "account_id", "amount", "date"}
ACCOUNT_REQUIRED_KEYS = {"account_id", "name", "type", "balances"}
BALANCE_REQUIRED_KEYS = {"available", "current"}


@pytest.fixture(scope="module")
def first_run_manifest():
    """Execute extraction run #1 once and share its manifest with all tests."""
    return run_extraction()


def load_landed_file(manifest, endpoint):
    """Read back the JSON file that a run landed for the given endpoint.

    Args:
        manifest (dict): the run manifest.
        endpoint (str): "transactions", "accounts" or "balances".

    Returns:
        dict: the parsed file envelope ({"_extraction_metadata": ..., "data": ...}).
    """
    file_path = Path(manifest["endpoints"][endpoint]["file"])
    with open(file_path, "r", encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# Criterion 1: files land in the correct partition
# ---------------------------------------------------------------------------

def test_run_succeeds(first_run_manifest):
    """The run completes with status 'success' and no recorded error."""
    assert first_run_manifest["status"] == "success"
    assert first_run_manifest["error"] is None


def test_files_land_in_correct_partitions(first_run_manifest):
    """Each endpoint lands exactly where the layout promises:
    data/raw/<run_date>/<endpoint>/<endpoint>_<run_id>.json
    """
    run_date = first_run_manifest["run_date"]
    run_id = first_run_manifest["run_id"]
    for endpoint in ENDPOINTS:
        file_path = Path(first_run_manifest["endpoints"][endpoint]["file"])
        assert file_path.exists(), f"{endpoint} file missing: {file_path}"
        assert file_path.parent.name == endpoint
        assert file_path.parent.parent.name == run_date
        assert file_path.name == f"{endpoint}_{run_id}.json"


def test_manifest_written(first_run_manifest):
    """A manifest file exists in the run-date partition and matches the run."""
    manifest_path = (Path("data/raw") / first_run_manifest["run_date"]
                     / f"manifest_{first_run_manifest['run_id']}.json")
    assert manifest_path.exists(), f"manifest missing: {manifest_path}"
    with open(manifest_path, "r", encoding="utf-8") as f:
        on_disk = json.load(f)
    assert on_disk["run_id"] == first_run_manifest["run_id"]
    assert on_disk["status"] == "success"


# ---------------------------------------------------------------------------
# Criterion 2: schema validation of landed JSON
# ---------------------------------------------------------------------------

def test_transactions_schema(first_run_manifest):
    """Every landed transaction has the required identifying keys.

    Only an initial sync (no saved cursor) is guaranteed to return
    transactions — an incremental run against an already-caught-up
    cursor legitimately lands an empty delta, so the non-zero assertion
    applies only to the full-history case.
    """
    envelope = load_landed_file(first_run_manifest, "transactions")
    added = envelope["data"]["added"]
    was_initial_sync = not first_run_manifest["cursor_before"]
    if was_initial_sync:
        assert len(added) > 0, "initial sync should return full history (> 0)"
    for txn in added:
        missing = TRANSACTION_REQUIRED_KEYS - set(txn)
        assert not missing, f"transaction {txn.get('transaction_id')} missing {missing}"


def test_accounts_schema(first_run_manifest):
    """Every landed account has the required keys."""
    envelope = load_landed_file(first_run_manifest, "accounts")
    accounts = envelope["data"]["accounts"]
    assert len(accounts) > 0, "sandbox item should expose at least one account"
    for account in accounts:
        missing = ACCOUNT_REQUIRED_KEYS - set(account)
        assert not missing, f"account {account.get('account_id')} missing {missing}"


def test_balances_schema(first_run_manifest):
    """Every landed balance record carries the balance fields."""
    envelope = load_landed_file(first_run_manifest, "balances")
    accounts = envelope["data"]["accounts"]
    assert len(accounts) > 0
    for account in accounts:
        assert "balances" in account, f"account {account.get('account_id')} has no balances"
        missing = BALANCE_REQUIRED_KEYS - set(account["balances"])
        assert not missing, f"balances for {account.get('account_id')} missing {missing}"


def test_files_carry_extraction_metadata(first_run_manifest):
    """Each landed file is self-describing via its metadata envelope."""
    for endpoint in ENDPOINTS:
        envelope = load_landed_file(first_run_manifest, endpoint)
        meta = envelope["_extraction_metadata"]
        assert meta["run_id"] == first_run_manifest["run_id"]
        assert meta["endpoint"] == endpoint
        assert meta["record_count"] == \
            first_run_manifest["endpoints"][endpoint]["record_count"]


# ---------------------------------------------------------------------------
# Criterion 3: cursor persistence and incremental behaviour
# ---------------------------------------------------------------------------

def test_cursor_persisted_and_incremental(first_run_manifest):
    """Run 1 saved a cursor; run 2 resumes from it and gets a delta.

    This guards the silent-data-loss failure mode: the cursor must
    actually advance, persist to disk, and make the next run incremental
    (small/zero delta) rather than a second full-history pull.
    """
    # Run 1 persisted a non-empty cursor.
    saved_cursor = get_cursor()
    assert saved_cursor, "no cursor was persisted after the first run"
    assert saved_cursor == first_run_manifest["cursor_after"]

    # Run 2 must resume from exactly that cursor...
    second_manifest = run_extraction()
    assert second_manifest["status"] == "success"
    assert second_manifest["cursor_before"] == saved_cursor

    # ...and return a delta, not the full history again. The strict
    # "smaller than run 1" check only applies when run 1 was a true
    # full-history sync; if the cursor was already caught up before the
    # test session, both runs legitimately return zero records.
    first_count = first_run_manifest["endpoints"]["transactions"]["record_count"]
    second_count = second_manifest["endpoints"]["transactions"]["record_count"]
    if not first_run_manifest["cursor_before"]:
        assert second_count < first_count, (
            f"second run returned {second_count} records vs {first_count} on "
            "the first run — the sync does not look incremental"
        )
    else:
        assert second_count <= first_count + 10, (
            "incremental run returned an implausibly large delta"
        )

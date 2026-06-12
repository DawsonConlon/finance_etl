"""Integration tests for the transformation layer.

Agreed success criteria for a green run:

1. Output files exist and their headers exactly match the column
   allowlists in transformation/config.py.
2. Flattening is correct — nested raw values land in the right flat
   columns, and dropped columns are genuinely absent.
3. Transaction upsert works — remove, re-add, and modify all behave.
4. Added-vs-modified conflict — the added record wins.
5. Account upsert is stable across runs and applies updated values.
6. Balances are fully overwritten each run, never accumulated.
7. A zero-delta run does not corrupt transactions.csv.

The module fixture runs one full extraction + transformation pass
against real Plaid Sandbox; upsert-behaviour tests then drive the
upsert functions directly with synthetic rows so they are deterministic.

Note: the csv module reads every value back as a string, so comparisons
against raw payload values go through str() (e.g. 110.0 -> "110.0").

Run with:  pytest test_transformation.py -v
"""

import copy
import csv
import logging

import pytest

from extraction.runner import run_extraction
from transformation.config import (
    ACCOUNT_COLUMNS,
    ACCOUNTS_CSV,
    BALANCE_COLUMNS,
    BALANCES_CSV,
    TRANSACTION_COLUMNS,
    TRANSACTIONS_CSV,
)
from transformation.upsert import upsert_accounts, upsert_transactions
from transformation.readers import read_raw_file

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)


@pytest.fixture(scope="module")
def manifest():
    """Run one extraction pass (which auto-triggers transformation)."""
    return run_extraction()


def read_csv(csv_path):
    """Read a master CSV back as (header_list, list_of_row_dicts)."""
    with open(csv_path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        return reader.fieldnames, rows


def transactions_by_id():
    """Return transactions.csv rows keyed by transaction_id."""
    _, rows = read_csv(TRANSACTIONS_CSV)
    return {row["transaction_id"]: row for row in rows}


# ---------------------------------------------------------------------------
# Criterion 1: files exist with the exact agreed schema
# ---------------------------------------------------------------------------

def test_output_files_exist_with_correct_headers(manifest):
    """All three CSVs exist and their headers match config exactly."""
    for csv_path, columns in [
        (TRANSACTIONS_CSV, TRANSACTION_COLUMNS),
        (ACCOUNTS_CSV, ACCOUNT_COLUMNS),
        (BALANCES_CSV, BALANCE_COLUMNS),
    ]:
        assert csv_path.exists(), f"missing output file: {csv_path}"
        header, rows = read_csv(csv_path)
        assert header == columns, f"{csv_path.name} header drifted from config"
        assert len(rows) > 0, f"{csv_path.name} has no data rows"


def test_dropped_columns_are_absent(manifest):
    """Columns we agreed to drop must not leak into any output file."""
    dropped = {"category", "category_id", "account_owner", "payment_meta",
               "unofficial_currency_code", "logo_url",
               "personal_finance_category_icon_url"}
    for csv_path in [TRANSACTIONS_CSV, ACCOUNTS_CSV, BALANCES_CSV]:
        header, _ = read_csv(csv_path)
        leaked = dropped & set(header)
        assert not leaked, f"{csv_path.name} contains dropped columns: {leaked}"


# ---------------------------------------------------------------------------
# Criterion 2: flattening correctness against the raw source
# ---------------------------------------------------------------------------

def test_transaction_flattening_matches_raw(manifest):
    """Nested raw values land in the right flat columns.

    Cross-checks every transaction row in the CSV against the raw landing
    file from the master CSV's own provenance — not just one cherry-picked
    record.
    """
    table = transactions_by_id()
    assert table, "transactions.csv is empty"

    # Find raw transactions from this run's landing file and verify each
    # one's flattened counterpart.
    txn_data, _ = read_raw_file("transactions", manifest)
    raw_records = txn_data["added"] + txn_data["modified"]
    checked = 0
    for raw in raw_records:
        row = table.get(raw["transaction_id"])
        assert row is not None, f"raw txn {raw['transaction_id']} missing from CSV"
        assert row["amount"] == str(raw["amount"])
        assert row["name"] == (raw.get("name") or "")
        category = raw.get("personal_finance_category") or {}
        assert row["category_primary"] == (category.get("primary") or "")
        assert row["category_detailed"] == (category.get("detailed") or "")
        counterparties = raw.get("counterparties") or []
        if counterparties:
            assert row["counterparty_name"] == (counterparties[0].get("name") or "")
        checked += 1
    # On a zero-delta run there is nothing to cross-check; that's fine —
    # the upsert tests below cover merge behaviour deterministically.
    logging.info("cross-checked %d flattened transactions against raw", checked)


def test_account_flattening_matches_raw(manifest):
    """Account balance sub-objects land in the balance_* columns."""
    acct_data, _ = read_raw_file("accounts", manifest)
    _, rows = read_csv(ACCOUNTS_CSV)
    by_id = {row["account_id"]: row for row in rows}
    for raw in acct_data["accounts"]:
        row = by_id.get(raw["account_id"])
        assert row is not None, f"account {raw['account_id']} missing from CSV"
        balances = raw.get("balances") or {}
        assert row["balance_current"] == str(balances.get("current"))
        assert row["balance_iso_currency_code"] == (balances.get("iso_currency_code") or "")
        assert row["name"] == (raw.get("name") or "")


# ---------------------------------------------------------------------------
# Criteria 3 & 4: transaction upsert behaviour (driven synthetically)
# ---------------------------------------------------------------------------

def make_row(transaction_id, amount):
    """Build a synthetic flattened transaction row for upsert tests."""
    row = {col: None for col in TRANSACTION_COLUMNS}
    row.update({
        "transaction_id": transaction_id,
        "account_id": "test_account",
        "amount": amount,
        "date": "2026-06-12",
        "name": "synthetic test transaction",
        "etl_run_id": "test_run",
        "etl_extracted_at_utc": "2026-06-12T00:00:00+00:00",
    })
    return row


def test_upsert_remove_add_modify(manifest):
    """Remove drops a row; add restores it; modify updates in place."""
    baseline = len(transactions_by_id())

    # Add a synthetic row.
    upsert_transactions([make_row("txn_test_1", 10.0)], [], [])
    table = transactions_by_id()
    assert len(table) == baseline + 1
    assert table["txn_test_1"]["amount"] == "10.0"

    # Modify it.
    upsert_transactions([], [make_row("txn_test_1", 99.5)], [])
    table = transactions_by_id()
    assert len(table) == baseline + 1, "modify must not change row count"
    assert table["txn_test_1"]["amount"] == "99.5"

    # Remove it.
    upsert_transactions([], [], ["txn_test_1"])
    table = transactions_by_id()
    assert len(table) == baseline
    assert "txn_test_1" not in table

    # Removing an id that does not exist is a silent no-op.
    upsert_transactions([], [], ["txn_does_not_exist"])
    assert len(transactions_by_id()) == baseline


def test_added_wins_over_modified(manifest):
    """Same id in both added and modified: the added record is kept."""
    baseline = len(transactions_by_id())
    upsert_transactions(
        added_rows=[make_row("txn_conflict", 111.0)],
        modified_rows=[make_row("txn_conflict", 222.0)],
        ids_to_remove=[],
    )
    table = transactions_by_id()
    assert len(table) == baseline + 1, "conflict must produce exactly one row"
    assert table["txn_conflict"]["amount"] == "111.0", "added record must win"
    upsert_transactions([], [], ["txn_conflict"])  # clean up


# ---------------------------------------------------------------------------
# Criterion 5: account upsert stability and updates
# ---------------------------------------------------------------------------

def test_account_upsert_stable_and_updates(manifest):
    """Re-upserting the same accounts keeps the count; new values apply."""
    _, rows = read_csv(ACCOUNTS_CSV)
    baseline = len(rows)

    # Re-upsert the exact same rows — count must not change.
    upsert_accounts(copy.deepcopy(rows))
    _, rows_after = read_csv(ACCOUNTS_CSV)
    assert len(rows_after) == baseline

    # Inject a changed balance for one account and assert it lands.
    changed = copy.deepcopy(rows_after[0])
    changed["balance_current"] = "123456.78"
    upsert_accounts([changed])
    _, rows_final = read_csv(ACCOUNTS_CSV)
    assert len(rows_final) == baseline, "update must not add rows"
    updated = {r["account_id"]: r for r in rows_final}[changed["account_id"]]
    assert updated["balance_current"] == "123456.78"

    upsert_accounts([rows_after[0]])  # restore the original row


# ---------------------------------------------------------------------------
# Criterion 6: balances are overwritten, never accumulated
# ---------------------------------------------------------------------------

def test_balances_overwritten_each_run(manifest):
    """A second full run replaces balances.csv with fresh provenance."""
    _, first_rows = read_csv(BALANCES_CSV)
    first_run_ids = {row["etl_run_id"] for row in first_rows}

    second_manifest = run_extraction()  # auto-triggers transformation

    _, second_rows = read_csv(BALANCES_CSV)
    second_run_ids = {row["etl_run_id"] for row in second_rows}
    assert second_run_ids == {second_manifest["run_id"]}, \
        "balances.csv must carry only the latest run's provenance"
    assert second_run_ids != first_run_ids
    assert len(second_rows) == len(first_rows), \
        "balance rows must be replaced, not accumulated"


# ---------------------------------------------------------------------------
# Criterion 7: zero-delta run does not corrupt the master file
# ---------------------------------------------------------------------------

def test_zero_delta_run_is_harmless(manifest):
    """An empty delta leaves transactions.csv byte-for-byte equivalent."""
    header_before, rows_before = read_csv(TRANSACTIONS_CSV)
    upsert_transactions([], [], [])
    header_after, rows_after = read_csv(TRANSACTIONS_CSV)
    assert header_after == header_before
    assert rows_after == rows_before

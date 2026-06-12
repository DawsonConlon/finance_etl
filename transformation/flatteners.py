"""Pure flatten functions: raw Plaid record in, flat CSV-ready row out.

Each function takes one raw record dict plus the file's extraction
metadata, and returns a dict whose keys exactly match the relevant
column allowlist in config.py. No file I/O happens here — these are
pure transformations, which makes them trivial to unit test.

Nested structures handled:
  * personal_finance_category (object, may be None)  -> category_* columns
  * location (object, may be None)                   -> location_* columns
  * counterparties (list, may be empty)              -> counterparty_* columns
                                                        (first entry only)
  * balances (object, on account records)            -> balance_* columns
"""

from transformation.config import (
    ACCOUNT_COLUMNS,
    TRANSACTION_COLUMNS,
)


def flatten_transaction(raw_txn, meta):
    """Flatten one raw Plaid transaction into a flat row dict.

    Args:
        raw_txn (dict): one transaction record from the raw file's
            ``added`` or ``modified`` list.
        meta (dict): the raw file's ``_extraction_metadata`` envelope,
            used to stamp provenance columns onto the row.

    Returns:
        dict: keys exactly matching TRANSACTION_COLUMNS. Fields missing
        from the raw record come out as None (written as empty cells).
    """
    # `or {}` guards: Plaid can return None for a whole sub-object, not
    # just for individual fields inside it.
    category = raw_txn.get("personal_finance_category") or {}
    location = raw_txn.get("location") or {}
    counterparties = raw_txn.get("counterparties") or []
    counterparty = counterparties[0] if counterparties else {}

    row = {
        "transaction_id": raw_txn.get("transaction_id"),
        "account_id": raw_txn.get("account_id"),
        "amount": raw_txn.get("amount"),
        "date": raw_txn.get("date"),
        "authorized_date": raw_txn.get("authorized_date"),
        "name": raw_txn.get("name"),
        "merchant_name": raw_txn.get("merchant_name"),
        "payment_channel": raw_txn.get("payment_channel"),
        "pending": raw_txn.get("pending"),
        "pending_transaction_id": raw_txn.get("pending_transaction_id"),
        "website": raw_txn.get("website"),
        "iso_currency_code": raw_txn.get("iso_currency_code"),
        "transaction_type": raw_txn.get("transaction_type"),
        "category_primary": category.get("primary"),
        "category_detailed": category.get("detailed"),
        "category_confidence": category.get("confidence_level"),
        "location_city": location.get("city"),
        "location_region": location.get("region"),
        "location_country": location.get("country"),
        "location_lat": location.get("lat"),
        "location_lon": location.get("lon"),
        "counterparty_name": counterparty.get("name"),
        "counterparty_type": counterparty.get("type"),
        "counterparty_website": counterparty.get("website"),
        "counterparty_confidence": counterparty.get("confidence_level"),
        "etl_run_id": meta.get("run_id"),
        "etl_extracted_at_utc": meta.get("extracted_at_utc"),
    }
    assert set(row) == set(TRANSACTION_COLUMNS), "flattener out of sync with config"
    return row


def _flatten_account_record(raw_acct, meta):
    """Shared flattening for account-shaped records (accounts and balances).

    Args:
        raw_acct (dict): one account record from the raw file's
            ``accounts`` list.
        meta (dict): the raw file's ``_extraction_metadata`` envelope.

    Returns:
        dict: keys exactly matching ACCOUNT_COLUMNS.
    """
    balances = raw_acct.get("balances") or {}
    row = {
        "account_id": raw_acct.get("account_id"),
        "name": raw_acct.get("name"),
        "official_name": raw_acct.get("official_name"),
        "mask": raw_acct.get("mask"),
        "type": raw_acct.get("type"),
        "subtype": raw_acct.get("subtype"),
        "holder_category": raw_acct.get("holder_category"),
        "balance_available": balances.get("available"),
        "balance_current": balances.get("current"),
        "balance_limit": balances.get("limit"),
        "balance_iso_currency_code": balances.get("iso_currency_code"),
        "etl_run_id": meta.get("run_id"),
        "etl_extracted_at_utc": meta.get("extracted_at_utc"),
    }
    assert set(row) == set(ACCOUNT_COLUMNS), "flattener out of sync with config"
    return row


def flatten_account(raw_acct, meta):
    """Flatten one raw account record (from /accounts/get) into a row.

    See _flatten_account_record for the field mapping.
    """
    return _flatten_account_record(raw_acct, meta)


def flatten_balance(raw_acct, meta):
    """Flatten one raw balance record (from /accounts/balance/get) into a row.

    Identical mapping to flatten_account today — kept as a separate
    public function so callers stay explicit about which entity they are
    processing, and so the two can diverge later without refactoring.
    """
    return _flatten_account_record(raw_acct, meta)

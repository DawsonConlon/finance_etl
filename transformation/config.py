"""Output paths and column allowlists for the transformation layer.

The column lists below are the single source of truth for the structure
of every output CSV. The flatteners produce rows with exactly these keys
and the CSV writers use them as the header, so adding or removing a
column here is the only change needed to alter the output schema.

Columns deliberately dropped from the raw Plaid payloads (always null in
sandbox, no analytical value yet): category and category_id (legacy,
deprecated by Plaid), account_owner, datetime, authorized_datetime,
check_number, all payment_meta sub-fields, logo and icon URL fields,
transaction_code, and unofficial_currency_code. They can be re-added
here later if production data starts populating them.
"""

from pathlib import Path

# finance_etl/ — the project root is one level above this package.
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Master output files. Flat folder (no date partitioning) because these
# are continuously upserted master tables, not per-run artifacts.
TRANSFORMED_DATA_DIR = PROJECT_ROOT / "data" / "transformed"
TRANSACTIONS_CSV = TRANSFORMED_DATA_DIR / "transactions.csv"
ACCOUNTS_CSV = TRANSFORMED_DATA_DIR / "accounts.csv"
BALANCES_CSV = TRANSFORMED_DATA_DIR / "balances.csv"

# ---------------------------------------------------------------------------
# Column allowlists (ordered — this is the CSV column order)
# ---------------------------------------------------------------------------

TRANSACTION_COLUMNS = [
    "transaction_id",          # primary key, used for upserts
    "account_id",
    "amount",                  # Plaid convention: positive = money out
    "date",
    "authorized_date",
    "name",                    # raw bank description
    "merchant_name",           # Plaid's cleaned merchant name
    "payment_channel",
    "pending",
    "pending_transaction_id",
    "website",
    "iso_currency_code",
    "transaction_type",
    # flattened from the personal_finance_category object
    "category_primary",
    "category_detailed",
    "category_confidence",
    # flattened from the location object
    "location_city",
    "location_region",
    "location_country",
    "location_lat",
    "location_lon",
    # flattened from counterparties[0] (first counterparty only)
    "counterparty_name",
    "counterparty_type",
    "counterparty_website",
    "counterparty_confidence",
    # ETL provenance — traces any row back to the raw file that produced it
    "etl_run_id",
    "etl_extracted_at_utc",
]

ACCOUNT_COLUMNS = [
    "account_id",              # primary key, used for upserts
    "name",
    "official_name",
    "mask",
    "type",
    "subtype",
    "holder_category",
    # flattened from the balances sub-object
    "balance_available",
    "balance_current",
    "balance_limit",
    "balance_iso_currency_code",
    # ETL provenance
    "etl_run_id",
    "etl_extracted_at_utc",
]

# Balances share the account schema; the file differs only in behaviour
# (full overwrite each run instead of upsert).
BALANCE_COLUMNS = list(ACCOUNT_COLUMNS)

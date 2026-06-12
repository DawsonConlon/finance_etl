"""Database path and table definitions for the load layer.

The DDL lives here (not scattered through the loaders) so the entire
database schema can be reviewed in one place. SQLite enforces the
declared types loosely by default; PRAGMA foreign_keys is switched on
per-connection in schema.py so the foreign keys actually bite.
"""

from pathlib import Path

# finance_etl/ — the project root is one level above this package.
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Single-file SQLite database, alongside the raw and transformed zones.
DATABASE_PATH = PROJECT_ROOT / "data" / "finance.db"

# ---------------------------------------------------------------------------
# Table DDL — executed with CREATE TABLE IF NOT EXISTS on every run
# ---------------------------------------------------------------------------

CREATE_ACCOUNTS = """
CREATE TABLE IF NOT EXISTS accounts (
    account_id                  TEXT PRIMARY KEY,
    name                        TEXT NOT NULL,
    official_name               TEXT,
    mask                        TEXT,
    type                        TEXT,
    subtype                     TEXT,
    holder_category             TEXT,
    balance_available           REAL,
    balance_current             REAL,
    balance_limit               REAL,
    balance_iso_currency_code   TEXT,
    etl_run_id                  TEXT,
    etl_extracted_at_utc        TEXT
)
"""

# Amount keeps Plaid's sign convention: positive = money out (expense),
# negative = money in (income / refund).
CREATE_TRANSACTIONS = """
CREATE TABLE IF NOT EXISTS transactions (
    transaction_id              TEXT PRIMARY KEY,
    account_id                  TEXT NOT NULL REFERENCES accounts(account_id),
    amount                      REAL NOT NULL,
    date                        DATE NOT NULL,
    authorized_date             DATE,
    name                        TEXT,
    merchant_name               TEXT,
    payment_channel             TEXT,
    pending                     BOOLEAN,
    pending_transaction_id      TEXT,
    website                     TEXT,
    iso_currency_code           TEXT,
    transaction_type            TEXT,
    category_primary            TEXT,
    category_detailed           TEXT,
    category_confidence         TEXT,
    location_city               TEXT,
    location_region             TEXT,
    location_country            TEXT,
    location_lat                REAL,
    location_lon                REAL,
    counterparty_name           TEXT,
    counterparty_type           TEXT,
    counterparty_website        TEXT,
    counterparty_confidence     TEXT,
    etl_run_id                  TEXT,
    etl_extracted_at_utc        TEXT
)
"""

# The UNIQUE(run_id, account_id) constraint is what makes snapshot
# appends idempotent: replaying the same run cannot insert a second
# snapshot row for the same account.
CREATE_BALANCE_SNAPSHOTS = """
CREATE TABLE IF NOT EXISTS balance_snapshots (
    snapshot_id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id                      TEXT NOT NULL,
    account_id                  TEXT NOT NULL REFERENCES accounts(account_id),
    snapshot_at_utc             TEXT NOT NULL,
    balance_available           REAL,
    balance_current             REAL,
    balance_limit               REAL,
    balance_iso_currency_code   TEXT,
    UNIQUE (run_id, account_id)
)
"""

ALL_TABLES_DDL = [CREATE_ACCOUNTS, CREATE_TRANSACTIONS, CREATE_BALANCE_SNAPSHOTS]

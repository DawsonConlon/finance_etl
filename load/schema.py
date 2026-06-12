"""Database connection and schema creation.

Every connection produced here has foreign key enforcement switched on
(SQLite ships with it off for historical reasons) so that a transaction
referencing a nonexistent account is rejected instead of silently
accepted.
"""

import sqlite3

from load.config import ALL_TABLES_DDL, DATABASE_PATH


def get_connection():
    """Open a connection to the finance database with FK enforcement on.

    Returns:
        sqlite3.Connection: connection with row access by column name
        (sqlite3.Row) and PRAGMA foreign_keys = ON.
    """
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def ensure_schema(conn):
    """Create all tables if they do not exist yet.

    Safe to call on every run — uses CREATE TABLE IF NOT EXISTS, so an
    existing database is left untouched.

    Args:
        conn (sqlite3.Connection): an open database connection.
    """
    for ddl in ALL_TABLES_DDL:
        conn.execute(ddl)
    conn.commit()

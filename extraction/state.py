"""Persistence of pipeline state between runs.

Two pieces of state live in a single gitignored JSON file
(``state/plaid_state.json``):

1. The Plaid **access token** for our sandbox bank connection ("item").
   Created once on the first run and reused forever after, so the same
   test bank account is synced across runs.

2. The transactions **sync cursor** — Plaid's bookmark telling it where
   we are caught up to. Sending it back on the next run makes Plaid
   return only the delta (added / modified / removed transactions)
   instead of full history.

IMPORTANT ordering rule enforced by the runner: the cursor is only
saved *after* the transaction data has been safely written to disk.
Saving the cursor first would mean a failed write silently loses data —
Plaid would never resend those transactions for that cursor.
"""

import json

from extraction.config import STATE_DIR, STATE_FILE


def load_state():
    """Load the persisted state file.

    Returns:
        dict: the saved state, e.g. ``{"access_token": ..., "item_id": ...,
        "transactions_cursor": ...}``. Returns an empty dict on first run
        (no state file yet).
    """
    if not STATE_FILE.exists():
        return {}
    with open(STATE_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_state(state):
    """Atomically write the state file.

    Writes to a temporary file and then renames it over the real one, so
    a crash mid-write can never leave a corrupted/half-written state file
    (rename is atomic on the same filesystem).

    Args:
        state (dict): the full state dict to persist.
    """
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = STATE_FILE.with_suffix(".json.tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    tmp_path.replace(STATE_FILE)


def get_cursor():
    """Return the saved transactions cursor, or None on first run."""
    return load_state().get("transactions_cursor")


def save_cursor(cursor):
    """Persist a new transactions cursor, preserving all other state.

    Only call this AFTER the transactions for this cursor have been
    written to disk (see module docstring for why the order matters).

    Args:
        cursor (str): the ``next_cursor`` value returned by
            /transactions/sync once pagination finished.
    """
    state = load_state()
    state["transactions_cursor"] = cursor
    save_state(state)

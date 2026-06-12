"""Configuration and credentials for the extraction layer.

All environment-specific values (API keys, environment name, institution)
come from a `.env` file loaded with python-dotenv, so nothing sensitive
is ever hardcoded. All filesystem paths are derived from the location of
this package, so the pipeline works no matter where it is invoked from.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

# finance_etl/ — the project root is one level above this package.
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Raw landing zone. Layout mirrors ADLS Gen2:
#   data/raw/YYYY-MM-DD/<endpoint>/<endpoint>_<UTC timestamp>.json
RAW_DATA_DIR = PROJECT_ROOT / "data" / "raw"

# Local state (sandbox access token + transactions cursor). Gitignored.
STATE_DIR = PROJECT_ROOT / "state"
STATE_FILE = STATE_DIR / "plaid_state.json"

# Load .env from the project root before reading any environment variables.
load_dotenv(PROJECT_ROOT / ".env")

# ---------------------------------------------------------------------------
# Retry tuning
# ---------------------------------------------------------------------------

# Transient errors (rate limits, 5xx, network blips): retry a few times
# with exponential backoff, then give up and fail the run.
MAX_RETRIES = 3
BACKOFF_BASE_SECONDS = 2  # waits 2s, 4s, 8s between attempts

# A freshly created sandbox item needs a little time before Plaid has
# generated its test transactions. PRODUCT_NOT_READY gets its own, more
# patient retry budget because it is expected on first run.
PRODUCT_NOT_READY_MAX_WAIT_SECONDS = 180
PRODUCT_NOT_READY_POLL_SECONDS = 5


class ConfigError(Exception):
    """Raised when required configuration is missing or invalid."""


def get_plaid_credentials():
    """Read Plaid credentials and settings from the environment.

    Returns:
        dict: with keys ``client_id``, ``secret``, ``env`` and
        ``institution_id``.

    Raises:
        ConfigError: if PLAID_CLIENT_ID or PLAID_SECRET is missing, or if
            PLAID_ENV is anything other than "sandbox" (the only
            environment this extraction layer currently supports).
    """
    client_id = os.environ.get("PLAID_CLIENT_ID", "").strip()
    secret = os.environ.get("PLAID_SECRET", "").strip()
    env = os.environ.get("PLAID_ENV", "sandbox").strip().lower()
    institution_id = os.environ.get("PLAID_INSTITUTION_ID", "ins_109508").strip()

    if not client_id or not secret:
        raise ConfigError(
            "PLAID_CLIENT_ID and PLAID_SECRET must be set. "
            "Copy .env.example to .env and fill in your sandbox keys."
        )
    if env != "sandbox":
        raise ConfigError(
            f"PLAID_ENV is '{env}' but only 'sandbox' is supported right now. "
            "This is a safety guard so the pipeline cannot accidentally hit "
            "production with real bank data."
        )

    return {
        "client_id": client_id,
        "secret": secret,
        "env": env,
        "institution_id": institution_id,
    }

"""One fetch function per Plaid endpoint, plus shared retry logic.

Each extractor returns a plain dict (the raw API payload converted from
the SDK's model objects) so the landing module can serialize it straight
to JSON without knowing anything about Plaid.

Retry policy (agreed during design):
  * Transient failures — HTTP 5xx, 429 rate limits, network errors — are
    retried up to MAX_RETRIES times with exponential backoff.
  * PRODUCT_NOT_READY is special: a brand-new sandbox item takes a short
    while before Plaid finishes generating its test transactions, so we
    poll patiently for it instead of failing.
  * Anything else (bad credentials, invalid request, ...) fails
    immediately — retrying cannot fix it.
"""

import json
import logging
import time

from plaid.exceptions import ApiException
from plaid.model.accounts_balance_get_request import AccountsBalanceGetRequest
from plaid.model.accounts_get_request import AccountsGetRequest
from plaid.model.transactions_sync_request import TransactionsSyncRequest

from extraction.config import (
    BACKOFF_BASE_SECONDS,
    MAX_RETRIES,
    PRODUCT_NOT_READY_MAX_WAIT_SECONDS,
    PRODUCT_NOT_READY_POLL_SECONDS,
)

logger = logging.getLogger(__name__)


def _error_code(exc):
    """Extract Plaid's error_code (e.g. 'PRODUCT_NOT_READY') from an ApiException.

    The Plaid SDK puts the structured error details in the JSON response
    body rather than on the exception object itself.

    Args:
        exc (ApiException): the exception raised by the SDK.

    Returns:
        str: the Plaid error code, or "" if it cannot be parsed.
    """
    try:
        return json.loads(exc.body).get("error_code", "")
    except (TypeError, ValueError):
        return ""


def _call_with_retries(description, api_call):
    """Run a Plaid API call with the agreed retry policy.

    Args:
        description (str): human-readable name for log messages,
            e.g. "accounts/get".
        api_call (callable): zero-argument function performing the actual
            SDK call and returning its response.

    Returns:
        The response object from ``api_call``.

    Raises:
        ApiException: if the call still fails after all retries, or fails
            with a non-retryable error.
    """
    not_ready_deadline = time.monotonic() + PRODUCT_NOT_READY_MAX_WAIT_SECONDS
    transient_attempts = 0

    while True:
        try:
            return api_call()
        except ApiException as exc:
            code = _error_code(exc)

            # Expected on first run: sandbox transactions aren't generated
            # yet. Poll until ready (bounded by the deadline) without
            # consuming the transient-error retry budget.
            if code == "PRODUCT_NOT_READY":
                if time.monotonic() >= not_ready_deadline:
                    logger.error("%s: product still not ready after %ss — giving up",
                                 description, PRODUCT_NOT_READY_MAX_WAIT_SECONDS)
                    raise
                logger.info("%s: sandbox data not ready yet, polling again in %ss",
                            description, PRODUCT_NOT_READY_POLL_SECONDS)
                time.sleep(PRODUCT_NOT_READY_POLL_SECONDS)
                continue

            # Transient: server errors and rate limiting.
            is_transient = exc.status >= 500 or exc.status == 429 or \
                code == "RATE_LIMIT_EXCEEDED"
            if is_transient and transient_attempts < MAX_RETRIES:
                transient_attempts += 1
                wait = BACKOFF_BASE_SECONDS ** transient_attempts
                logger.warning("%s: transient error (HTTP %s, %s) — retry %d/%d in %ds",
                               description, exc.status, code,
                               transient_attempts, MAX_RETRIES, wait)
                time.sleep(wait)
                continue

            # Non-retryable, or retries exhausted: let the runner abort.
            logger.error("%s: failed with HTTP %s (%s)", description, exc.status, code)
            raise


def fetch_transactions_sync(client, access_token, cursor=None):
    """Pull all new transaction activity since the saved cursor.

    Calls /transactions/sync, following pagination (``has_more``) until
    the full delta has been collected. On the very first run (no cursor)
    Plaid returns the item's entire transaction history.

    If Plaid mutates the underlying data mid-pagination it returns
    TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION; per Plaid's docs the
    correct response is to restart pagination from the original cursor,
    which this function does automatically.

    Args:
        client (plaid_api.PlaidApi): authenticated Plaid client.
        access_token (str): access token for the item to sync.
        cursor (str | None): cursor saved from the previous run, or None
            for a first full-history sync.

    Returns:
        dict: with keys:
            ``added`` / ``modified`` / ``removed`` (lists of transaction
            dicts), ``next_cursor`` (str — persist this only after the
            data is safely on disk), and ``cursor_used`` (what we started
            from, for the manifest).
    """
    original_cursor = cursor
    not_ready_deadline = time.monotonic() + PRODUCT_NOT_READY_MAX_WAIT_SECONDS

    while True:  # restart loop, only re-entered on mid-pagination mutation
        added, modified, removed = [], [], []
        current_cursor = original_cursor
        try:
            while True:  # pagination loop
                request_kwargs = {"access_token": access_token}
                if current_cursor:  # SDK rejects cursor=None; omit instead
                    request_kwargs["cursor"] = current_cursor
                response = _call_with_retries(
                    "transactions/sync",
                    lambda: client.transactions_sync(
                        TransactionsSyncRequest(**request_kwargs)
                    ),
                )
                # Sandbox quirk: on a brand-new item, the first sync call
                # can return an empty page with an empty next_cursor while
                # Plaid is still preparing the initial transaction pull.
                # Poll until the cursor comes back populated.
                if (not current_cursor and not response.next_cursor
                        and not response.has_more):
                    if time.monotonic() >= not_ready_deadline:
                        raise TimeoutError(
                            "transactions/sync: initial pull still not ready "
                            f"after {PRODUCT_NOT_READY_MAX_WAIT_SECONDS}s"
                        )
                    logger.info("transactions/sync: initial pull not ready yet, "
                                "polling again in %ss", PRODUCT_NOT_READY_POLL_SECONDS)
                    time.sleep(PRODUCT_NOT_READY_POLL_SECONDS)
                    continue

                added.extend(t.to_dict() for t in response.added)
                modified.extend(t.to_dict() for t in response.modified)
                removed.extend(t.to_dict() for t in response.removed)
                current_cursor = response.next_cursor
                if not response.has_more:
                    logger.info(
                        "transactions/sync complete: %d added, %d modified, %d removed",
                        len(added), len(modified), len(removed),
                    )
                    return {
                        "added": added,
                        "modified": modified,
                        "removed": removed,
                        "next_cursor": current_cursor,
                        "cursor_used": original_cursor,
                    }
        except ApiException as exc:
            if _error_code(exc) == "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION":
                logger.warning("Data changed mid-pagination — restarting sync "
                               "from the original cursor")
                continue
            raise


def fetch_accounts(client, access_token):
    """Fetch account metadata via /accounts/get.

    Args:
        client (plaid_api.PlaidApi): authenticated Plaid client.
        access_token (str): access token for the item.

    Returns:
        dict: the raw /accounts/get response (accounts list + item info).
    """
    response = _call_with_retries(
        "accounts/get",
        lambda: client.accounts_get(AccountsGetRequest(access_token=access_token)),
    )
    logger.info("accounts/get complete: %d accounts", len(response.accounts))
    return response.to_dict()


def fetch_balances(client, access_token):
    """Fetch real-time account balances via /accounts/balance/get.

    Unlike /accounts/get (which may serve cached balances), this endpoint
    forces a fresh balance check — which is why it is a separate call.

    Args:
        client (plaid_api.PlaidApi): authenticated Plaid client.
        access_token (str): access token for the item.

    Returns:
        dict: the raw /accounts/balance/get response.
    """
    response = _call_with_retries(
        "accounts/balance/get",
        lambda: client.accounts_balance_get(
            AccountsBalanceGetRequest(access_token=access_token)
        ),
    )
    logger.info("accounts/balance/get complete: %d accounts", len(response.accounts))
    return response.to_dict()

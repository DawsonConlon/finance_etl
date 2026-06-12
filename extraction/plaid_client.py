"""Plaid API client construction and sandbox item bootstrapping.

"Item" is Plaid's word for one bank connection. In production an item is
created when a real user links their bank through Plaid Link; in Sandbox
we can skip the UI entirely and mint a test item for a fake institution
via /sandbox/public_token/create. The resulting access token is saved to
the local state file so every later run (and test) reuses the same item,
which keeps cursor behaviour realistic across runs.
"""

import logging

import plaid
from plaid.api import plaid_api
from plaid.model.item_public_token_exchange_request import (
    ItemPublicTokenExchangeRequest,
)
from plaid.model.products import Products
from plaid.model.sandbox_public_token_create_request import (
    SandboxPublicTokenCreateRequest,
)

from extraction.config import get_plaid_credentials
from extraction.state import load_state, save_state

logger = logging.getLogger(__name__)


def build_client():
    """Build an authenticated Plaid API client for the Sandbox environment.

    Returns:
        plaid_api.PlaidApi: a ready-to-use client. Credentials are sent on
        every request via the configuration's api_key, so no separate
        login step is needed.
    """
    creds = get_plaid_credentials()
    configuration = plaid.Configuration(
        host=plaid.Environment.Sandbox,
        api_key={
            "clientId": creds["client_id"],
            "secret": creds["secret"],
        },
    )
    return plaid_api.PlaidApi(plaid.ApiClient(configuration))


def get_access_token(client):
    """Return the access token for our sandbox item, creating it if needed.

    On the first ever run this performs the sandbox bootstrap flow:

    1. /sandbox/public_token/create — Plaid creates a fake bank
       connection at the configured test institution and hands back a
       short-lived public token.
    2. /item/public_token/exchange — trade the public token for a
       permanent access token (the credential used by all data endpoints).

    The access token is then persisted to the state file; subsequent runs
    skip both calls and just reuse it.

    Args:
        client (plaid_api.PlaidApi): an authenticated Plaid client.

    Returns:
        str: the access token for the sandbox item.
    """
    state = load_state()
    if state.get("access_token"):
        logger.info("Reusing existing sandbox item %s", state.get("item_id"))
        return state["access_token"]

    creds = get_plaid_credentials()
    institution_id = creds["institution_id"]
    logger.info("No saved item found — bootstrapping a new sandbox item at %s",
                institution_id)

    public_token_response = client.sandbox_public_token_create(
        SandboxPublicTokenCreateRequest(
            institution_id=institution_id,
            initial_products=[Products("transactions")],
        )
    )
    exchange_response = client.item_public_token_exchange(
        ItemPublicTokenExchangeRequest(
            public_token=public_token_response.public_token
        )
    )

    state["access_token"] = exchange_response.access_token
    state["item_id"] = exchange_response.item_id
    save_state(state)
    logger.info("Created sandbox item %s and saved its access token",
                exchange_response.item_id)
    return state["access_token"]

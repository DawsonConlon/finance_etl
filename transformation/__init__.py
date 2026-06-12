"""Transformation layer of the financial data ETL pipeline.

This layer reads the raw JSON files landed by the extraction layer,
flattens nested Plaid data structures into clean tabular rows, and
maintains three master CSV files via an upsert pattern:

    data/transformed/transactions.csv  — one row per transaction, upserted
                                         on transaction_id each run
    data/transformed/accounts.csv      — one row per account, upserted
                                         on account_id each run
    data/transformed/balances.csv      — full point-in-time balance snapshot,
                                         overwritten in full each run

Amount sign convention (Plaid's, preserved as-is):
    Positive amount = money out of the account (expense / debit)
    Negative amount = money into the account (income / credit / refund)
This is the opposite of conventional accounting sign convention. Do not
invert — downstream consumers must be aware of this when filtering.

The upsert approach loads the entire master CSV into memory. This is
intentional for sandbox volumes (a few thousand rows at most). Before
scaling to production with years of transaction history, the logic in
upsert.py should be revisited — a database-backed approach would be
more appropriate at that scale.

Modules
-------
config      : Output paths and column allowlists.
readers     : Reads raw JSON envelopes from the landing zone.
flatteners  : Pure dict-in / dict-out flatten functions, one per entity.
upsert      : CSV read / merge / write logic.
runner      : run_transformation() orchestrator.
"""

from transformation.runner import run_transformation

__all__ = ["run_transformation"]

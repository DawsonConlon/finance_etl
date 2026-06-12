"""CLI entry point: ``python -m extraction``.

Normal run:   python -m extraction
Dry run:      python -m extraction --dry-run

--dry-run hits the Plaid API and prints what it found, but writes
nothing to disk and does not advance the cursor. Safe to run as many
times as you like.
"""

import logging
import sys

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)


def dry_run():
    """Hit all three Plaid endpoints and print a summary — no files saved."""
    from extraction.plaid_client import build_client, get_access_token
    from extraction.extractors import fetch_transactions_sync, fetch_accounts, fetch_balances
    from extraction.state import get_cursor

    client = build_client()
    access_token = get_access_token(client)
    cursor = get_cursor()

    print(f"\n{'='*50}")
    print("DRY RUN — nothing will be written to disk")
    print(f"{'='*50}")
    print(f"Cursor: {'saved (incremental)' if cursor else 'none (full history)'}\n")

    transactions = fetch_transactions_sync(client, access_token, cursor)
    print(f"transactions/sync:")
    print(f"  added:    {len(transactions['added'])}")
    print(f"  modified: {len(transactions['modified'])}")
    print(f"  removed:  {len(transactions['removed'])}")
    if transactions['added']:
        t = transactions['added'][0]
        print(f"  sample:   {t.get('date')} | {t.get('name')} | ${t.get('amount')}")

    accounts = fetch_accounts(client, access_token)
    print(f"\naccounts/get:")
    print(f"  accounts: {len(accounts['accounts'])}")
    for a in accounts['accounts'][:3]:
        print(f"  - {a.get('name')} ({a.get('type')})")

    balances = fetch_balances(client, access_token)
    print(f"\naccounts/balance/get:")
    for a in balances['accounts'][:3]:
        b = a.get('balances', {})
        print(f"  - {a.get('name')}: current=${b.get('current')} available=${b.get('available')}")

    print(f"\nDry run complete. Cursor NOT advanced.")


def main():
    """Configure logging, run the extraction, and set the exit code."""
    if "--dry-run" in sys.argv:
        dry_run()
        return

    from extraction.runner import run_extraction
    try:
        manifest = run_extraction()
    except Exception:
        sys.exit(1)
    counts = {ep: info["record_count"] for ep, info in manifest["endpoints"].items()}
    print(f"\nRun {manifest['run_id']} succeeded. Records landed: {counts}")


if __name__ == "__main__":
    main()

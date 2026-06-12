"""Extraction layer of the financial data ETL pipeline.

This package pulls raw data from the Plaid API (Sandbox) and lands it as
timestamped JSON files partitioned by run date, mirroring an ADLS Gen2
folder layout. It deliberately does NOT transform or load anything —
those are separate layers of the pipeline.

Modules
-------
config        : Environment variables, paths, and tunable constants.
state         : Persistence of the Plaid access token and sync cursor.
plaid_client  : Builds the Plaid API client and bootstraps a sandbox item.
extractors    : One fetch function per Plaid endpoint, with retry logic.
landing       : Writes raw JSON files and the per-run manifest to disk.
runner        : The run_extraction() orchestrator tying it all together.
"""

from extraction.runner import run_extraction

__all__ = ["run_extraction"]

"""Reading raw JSON envelopes from the landing zone.

The extraction layer records the absolute path of every file it lands in
the run manifest, so the transformation layer never has to guess or scan
directories — it reads exactly the files the manifest points at.
"""

import json
from pathlib import Path


def read_raw_file(endpoint, manifest):
    """Read one endpoint's raw landed file for the run described by a manifest.

    Args:
        endpoint (str): "transactions", "accounts" or "balances".
        manifest (dict): the run manifest produced by run_extraction(),
            whose ``endpoints`` section holds the landed file paths.

    Returns:
        tuple[dict, dict]: ``(data, metadata)`` where ``data`` is the raw
        Plaid payload and ``metadata`` is the file's
        ``_extraction_metadata`` envelope (run id, extraction time, ...).

    Raises:
        FileNotFoundError: if the file recorded in the manifest no longer
            exists on disk.
        KeyError: if the manifest has no entry for the given endpoint.
    """
    file_path = Path(manifest["endpoints"][endpoint]["file"])
    if not file_path.exists():
        raise FileNotFoundError(
            f"Raw {endpoint} file listed in manifest does not exist: {file_path}. "
            "Was the data folder moved or deleted since extraction ran?"
        )
    with open(file_path, "r", encoding="utf-8") as f:
        envelope = json.load(f)
    return envelope["data"], envelope["_extraction_metadata"]

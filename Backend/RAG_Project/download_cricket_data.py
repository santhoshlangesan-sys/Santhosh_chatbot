"""Download the Hugging Face CricketData dataset to a JSON Lines file.

What this script does:
1. Connects to the ``train`` split of ``Valarmathy/CricketData``.
2. Streams records one at a time, so it does not load the full dataset into RAM.
3. Writes each record as one JSON object on its own line (JSONL), preserving
   the original match and ball fields, such as ``Match ID``, ``Date``,
   ``Batter``, ``Bowler``, and ``Runs From Ball``.
4. Prints progress after every 1,000 records.
5. Saves the completed download to ``data/cricket-data.jsonl`` by default.

Run from the repository root:
    uv run python Backend/RAG_Project/download_cricket_data.py

Choose another output file:
    uv run python Backend/RAG_Project/download_cricket_data.py --output data/sample.jsonl

Replace an existing output file:
    uv run python Backend/RAG_Project/download_cricket_data.py --overwrite

The script writes to a temporary file first and only replaces the final output
after a successful, non-empty download. If downloading fails, the previous
output is left untouched and the temporary file is cleaned up.

This dataset contains ball-by-ball match records. The script downloads and
preserves those rows; it does not aggregate match statistics, create text
documents, split content into RAG chunks, or create embeddings.
"""

import argparse
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from datasets import load_dataset


DATASET_ID = "Valarmathy/CricketData"
DEFAULT_OUTPUT = Path(__file__).parent / "data" / "cricket-data.jsonl"


def download_dataset(output_path: Path, overwrite: bool = False) -> int:
    """Stream every match-data row to JSONL and return the number written."""
    output_path = output_path.expanduser().resolve()
    if output_path.exists() and not overwrite:
        raise FileExistsError(
            f"{output_path} already exists. Choose another path or pass --overwrite."
        )

    # Create the destination directory when it does not exist yet.
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    rows_written = 0

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=output_path.parent,
            prefix=f".{output_path.name}.",
            suffix=".partial",
            delete=False,
        ) as output_file:
            temporary_path = Path(output_file.name)
            # Streaming fetches records incrementally instead of materializing
            # all ~425k records in memory.
            dataset = load_dataset(DATASET_ID, split="train", streaming=True)
            for row in dataset:
                # JSONL keeps each complete dataset record on a separate line.
                output_file.write(
                    json.dumps(dict(row), ensure_ascii=False, default=_json_default)
                    + "\n"
                )
                rows_written += 1
                if rows_written % 1000 == 0:
                    print(f"Downloaded {rows_written:,} rows...")

        if rows_written == 0:
            raise RuntimeError(f"No rows were returned from {DATASET_ID}.")

        # Replace the destination only after the entire download succeeds.
        os.replace(temporary_path, output_path)
        temporary_path = None
        return rows_written
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _json_default(value: Any) -> str:
    """Convert dataset scalar types not handled by the standard JSON encoder."""
    if hasattr(value, "item"):
        return value.item()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Stream the full CricketData training split into a JSONL file."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Output JSONL path (default: {DEFAULT_OUTPUT}).",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace the output file if it already exists.",
    )
    args = parser.parse_args()

    rows_written = download_dataset(args.output, overwrite=args.overwrite)
    print(f"Saved {rows_written:,} rows to {args.output.expanduser().resolve()}")


if __name__ == "__main__":
    main()

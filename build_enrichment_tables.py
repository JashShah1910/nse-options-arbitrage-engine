from __future__ import annotations

from pathlib import Path
import argparse

import pandas as pd

from src.trading.enrichments import build_enrichment_tables


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--rates-file")
    parser.add_argument("--corporate-actions-file")
    parser.add_argument("--storage-format", required=False, default="csv", choices=["csv", "parquet", "both"])
    args = parser.parse_args()

    rates_frame = pd.read_csv(args.rates_file) if args.rates_file else None
    actions_frame = pd.read_csv(args.corporate_actions_file) if args.corporate_actions_file else None
    result = build_enrichment_tables(
        output_root=Path(args.output_dir),
        rates_frame=rates_frame,
        corporate_actions_frame=actions_frame,
        storage_format=args.storage_format,
    )
    print(
        f"saved rates_rows={result.rates_rows} corporate_action_rows={result.corporate_action_rows} "
        f"under {Path(args.output_dir) / 'analytics' / 'enrichments'}"
    )


if __name__ == "__main__":
    main()

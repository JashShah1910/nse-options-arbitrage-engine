from __future__ import annotations

from datetime import datetime
from pathlib import Path
import argparse

import pandas as pd

from src.trading.nse_historical_api import NSEHistoricalFOClient
from src.trading.nse_history_pipeline import (
    download_futures_history,
    download_option_history_from_manifest,
)
from src.trading.option_manifest import (
    build_manifest_from_report_dir,
    build_manifest_from_snapshot_dir,
    canonicalize_manifest_expiries,
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--instrument-master", required=True)
    parser.add_argument("--from", dest="from_date", required=True)
    parser.add_argument("--to", dest="to_date", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--storage-format", required=False, default="csv", choices=["csv", "parquet", "both"])
    parser.add_argument("--symbol-limit", type=int, default=0)
    parser.add_argument("--option-manifest", required=False)
    parser.add_argument("--manifest-source-dir", required=False)
    parser.add_argument("--manifest-report-dir", required=False)
    args = parser.parse_args()

    start_date = datetime.strptime(args.from_date, "%Y-%m-%d").date()
    end_date = datetime.strptime(args.to_date, "%Y-%m-%d").date()
    output_dir = Path(args.output_dir)
    raw_futures_dir = output_dir / "raw" / "futures"
    raw_options_dir = output_dir / "raw" / "options"
    normalized_options_dir = output_dir / "normalized" / "options"
    manifests_dir = output_dir / "manifests"
    manifests_dir.mkdir(parents=True, exist_ok=True)

    instrument_master = pd.read_csv(args.instrument_master)
    client = NSEHistoricalFOClient()

    futures_files = download_futures_history(
        client=client,
        instrument_master=instrument_master,
        start_date=start_date,
        end_date=end_date,
        raw_output_dir=raw_futures_dir,
        storage_format=args.storage_format,
        symbol_limit=args.symbol_limit,
    )
    print(f"saved futures files={futures_files} in {raw_futures_dir}")

    manifest = None
    if args.option_manifest:
        manifest = pd.read_csv(args.option_manifest)
    elif args.manifest_source_dir:
        temp_manifest = manifests_dir / f"option_manifest_{args.from_date}_{args.to_date}.csv"
        build_manifest_from_snapshot_dir(
            source_dir=Path(args.manifest_source_dir),
            output_path=temp_manifest,
            start_date=args.from_date,
            end_date=args.to_date,
            instrument_master=instrument_master,
        )
        manifest = pd.read_csv(temp_manifest)
        print(f"built option manifest from snapshots {temp_manifest}")
    elif args.manifest_report_dir:
        temp_manifest = manifests_dir / f"option_manifest_{args.from_date}_{args.to_date}.csv"
        build_manifest_from_report_dir(
            report_dir=Path(args.manifest_report_dir),
            output_path=temp_manifest,
            start_date=args.from_date,
            end_date=args.to_date,
            instrument_master=instrument_master,
        )
        manifest = pd.read_csv(temp_manifest)
        print(f"built option manifest from reports {temp_manifest}")

    if manifest is not None and not manifest.empty:
        manifest = canonicalize_manifest_expiries(manifest, client)
        result = download_option_history_from_manifest(
            client=client,
            manifest=manifest,
            start_date=start_date,
            end_date=end_date,
            raw_output_dir=raw_options_dir,
            normalized_output_dir=normalized_options_dir,
            storage_format=args.storage_format,
        )
        print(f"saved option raw files={result.raw_files} in {raw_options_dir}")
        print(f"saved normalized option snapshots={result.normalized_files} in {normalized_options_dir}")


if __name__ == "__main__":
    main()

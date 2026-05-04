from __future__ import annotations

from pathlib import Path
import argparse

import pandas as pd

from src.trading.option_manifest import (
    build_manifest_from_report_dir,
    build_manifest_from_snapshot_dir,
    build_manifest_from_snapshot_file,
    canonicalize_manifest_expiries,
)
from src.trading.nse_historical_api import NSEHistoricalFOClient


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=False, help="Normalized option snapshot CSV")
    parser.add_argument("--source-dir", required=False, help="Directory of normalized historical option snapshots")
    parser.add_argument("--report-dir", required=False, help="Directory of exchange-style daily report CSV files")
    parser.add_argument("--output", required=True)
    parser.add_argument("--instrument-master", required=False)
    parser.add_argument("--symbols", required=False, default="")
    parser.add_argument("--from", dest="from_date", required=False)
    parser.add_argument("--to", dest="to_date", required=False)
    parser.add_argument("--canonicalize-expiries", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    symbols_filter = {item.strip().upper() for item in args.symbols.split(",") if item.strip()}
    instrument_master = pd.read_csv(args.instrument_master) if args.instrument_master else None

    source_modes = [bool(args.source), bool(args.source_dir), bool(args.report_dir)]
    if sum(source_modes) != 1:
        raise ValueError("Provide exactly one of --source, --source-dir, or --report-dir.")

    output_path = Path(args.output)
    result = None
    if args.source:
        result = build_manifest_from_snapshot_file(
            source=Path(args.source),
            output_path=output_path,
            symbols=symbols_filter,
            limit=args.limit,
            instrument_master=instrument_master,
        )
    elif args.source_dir:
        result = build_manifest_from_snapshot_dir(
            source_dir=Path(args.source_dir),
            output_path=output_path,
            symbols=symbols_filter,
            start_date=args.from_date,
            end_date=args.to_date,
            limit=args.limit,
            instrument_master=instrument_master,
        )
    else:
        result = build_manifest_from_report_dir(
            report_dir=Path(args.report_dir),
            output_path=output_path,
            symbols=symbols_filter,
            start_date=args.from_date,
            end_date=args.to_date,
            limit=args.limit,
            instrument_master=instrument_master,
        )

    if args.canonicalize_expiries:
        client = NSEHistoricalFOClient()
        manifest = pd.read_csv(output_path)
        manifest = canonicalize_manifest_expiries(manifest, client)
        manifest.to_csv(output_path, index=False)
        result = type(result)(rows=len(manifest), source_files=result.source_files)

    print(f"saved {args.output} rows={result.rows} source_files={result.source_files}")


if __name__ == "__main__":
    main()

from __future__ import annotations

from pathlib import Path
import argparse

from src.trading.intraday_snapshots import build_daily_intraday_snapshots


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--imported-root", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--snapshot-time", default="09:20")
    parser.add_argument("--storage-format", default="csv", choices=["csv", "parquet", "both"])
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()

    result = build_daily_intraday_snapshots(
        imported_root=Path(args.imported_root),
        output_root=Path(args.output_dir),
        snapshot_time=args.snapshot_time,
        storage_format=args.storage_format,
        workers=args.workers,
    )
    print(f"saved days={result.days_written} rows={result.rows_written} snapshot_time={args.snapshot_time}")


if __name__ == "__main__":
    main()

from __future__ import annotations

from pathlib import Path
import argparse

from src.trading.universe import build_universe_snapshots


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--storage-format", required=False, default="csv", choices=["csv", "parquet", "both"])
    args = parser.parse_args()

    result = build_universe_snapshots(
        source_dir=Path(args.source_dir),
        output_root=Path(args.output_dir),
        storage_format=args.storage_format,
    )
    print(
        f"saved universe snapshots={result.snapshots_written} "
        f"symbols={result.symbols_written} "
        f"under {Path(args.output_dir) / 'analytics' / 'universe'}"
    )


if __name__ == "__main__":
    main()

from __future__ import annotations

from pathlib import Path
import argparse

from src.trading.options_arbotrage_importer import OptionsArbotrageImporter


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--year-from", type=int, required=True)
    parser.add_argument("--year-to", type=int, required=True)
    parser.add_argument("--storage-format", required=False, default="csv", choices=["csv", "parquet", "both"])
    parser.add_argument("--symbols", required=False, default="NIFTY,BANKNIFTY")
    parser.add_argument("--lot-size-dir", required=False)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()

    importer = OptionsArbotrageImporter(Path(args.root_dir), workers=args.workers)
    symbols = {item.strip().upper() for item in args.symbols.split(",") if item.strip()}
    for year in range(args.year_from, args.year_to + 1):
        result = importer.import_dataset(
            output_dir=Path(args.output_dir),
            storage_format=args.storage_format,
            symbols=symbols,
            start_date=f"{year}-01-01",
            end_date=f"{year}-12-31",
            lot_size_dir=Path(args.lot_size_dir) if args.lot_size_dir else None,
        )
        print(
            f"year={year} days={result.days_written} option_rows={result.option_rows} "
            f"futures_rows={result.futures_rows} spot_rows={result.spot_rows}"
        )


if __name__ == "__main__":
    main()

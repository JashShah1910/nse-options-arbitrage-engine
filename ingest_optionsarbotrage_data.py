from __future__ import annotations

from pathlib import Path
import argparse

from src.trading.options_arbotrage_importer import OptionsArbotrageImporter


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--storage-format", required=False, default="csv", choices=["csv", "parquet", "both"])
    parser.add_argument("--symbols", required=False, default="NIFTY,BANKNIFTY")
    parser.add_argument("--from", dest="from_date", required=False)
    parser.add_argument("--to", dest="to_date", required=False)
    parser.add_argument("--lot-size-dir", required=False)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()

    symbols = {item.strip().upper() for item in args.symbols.split(",") if item.strip()}
    importer = OptionsArbotrageImporter(Path(args.root_dir), workers=args.workers)
    result = importer.import_dataset(
        output_dir=Path(args.output_dir),
        storage_format=args.storage_format,
        symbols=symbols,
        start_date=args.from_date,
        end_date=args.to_date,
        lot_size_dir=Path(args.lot_size_dir) if args.lot_size_dir else None,
    )
    print(
        f"saved days={result.days_written} option_rows={result.option_rows} "
        f"futures_rows={result.futures_rows} spot_rows={result.spot_rows}"
    )



if __name__ == "__main__":
    main()

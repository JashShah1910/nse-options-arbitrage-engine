from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import argparse
import calendar

from src.trading.options_arbotrage_importer import OptionsArbotrageImporter


def _run_month(
    root_dir: Path,
    output_root: Path,
    year: int,
    month: int,
    storage_format: str,
    symbols: set[str],
    lot_size_dir: Path | None,
    workers: int,
) -> str:
    importer = OptionsArbotrageImporter(root_dir, workers=workers)
    last_day = calendar.monthrange(year, month)[1]
    month_output = output_root / f"year={year}" / f"month={month:02d}"
    result = importer.import_dataset(
        output_dir=month_output,
        storage_format=storage_format,
        symbols=symbols,
        start_date=f"{year}-{month:02d}-01",
        end_date=f"{year}-{month:02d}-{last_day:02d}",
        lot_size_dir=lot_size_dir,
    )
    return (
        f"year={year} month={month:02d} days={result.days_written} option_rows={result.option_rows} "
        f"futures_rows={result.futures_rows} spot_rows={result.spot_rows} output={month_output}"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root-dir", required=True)
    parser.add_argument("--output-root", required=True)
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--month-from", type=int, required=True)
    parser.add_argument("--month-to", type=int, required=True)
    parser.add_argument("--storage-format", default="csv", choices=["csv", "parquet", "both"])
    parser.add_argument("--symbols", default="NIFTY,BANKNIFTY")
    parser.add_argument("--lot-size-dir", required=False)
    parser.add_argument("--month-workers", type=int, default=2)
    parser.add_argument("--file-workers", type=int, default=2)
    args = parser.parse_args()

    root_dir = Path(args.root_dir)
    output_root = Path(args.output_root)
    symbols = {item.strip().upper() for item in args.symbols.split(",") if item.strip()}
    lot_size_dir = Path(args.lot_size_dir) if args.lot_size_dir else None
    months = list(range(args.month_from, args.month_to + 1))

    with ThreadPoolExecutor(max_workers=max(int(args.month_workers), 1)) as executor:
        futures = [
            executor.submit(
                _run_month,
                root_dir,
                output_root,
                args.year,
                month,
                args.storage_format,
                symbols,
                lot_size_dir,
                args.file_workers,
            )
            for month in months
        ]
        for future in as_completed(futures):
            print(future.result())


if __name__ == "__main__":
    main()

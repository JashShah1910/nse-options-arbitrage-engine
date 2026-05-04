from __future__ import annotations

from datetime import datetime
from pathlib import Path
import argparse

from src.trading.lot_size_history import build_lot_size_history


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--from", dest="from_date", required=True)
    parser.add_argument("--to", dest="to_date", required=True)
    parser.add_argument("--symbols", required=False, default="NIFTY,BANKNIFTY")
    args = parser.parse_args()

    result = build_lot_size_history(
        output_root=Path(args.output_dir),
        start_date=datetime.strptime(args.from_date, "%Y-%m-%d").date(),
        end_date=datetime.strptime(args.to_date, "%Y-%m-%d").date(),
        symbols={item.strip().upper() for item in args.symbols.split(",") if item.strip()},
    )
    print(
        f"saved lot-size files={result.files_saved} rows={result.rows_saved} failures={result.failures}"
    )


if __name__ == "__main__":
    main()

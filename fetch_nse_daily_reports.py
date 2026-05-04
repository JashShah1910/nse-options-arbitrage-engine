from __future__ import annotations

from datetime import datetime
from pathlib import Path
import argparse

from src.trading.nse_reference import NSEReferenceDataClient


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True, help="Trading date in YYYY-MM-DD")
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()

    trading_day = datetime.strptime(args.date, "%Y-%m-%d").date()
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    client = NSEReferenceDataClient()

    bhavcopy = client.fetch_daily_derivatives_bhavcopy(trading_day)
    bhav_path = output_dir / f"fo_bhavcopy_{trading_day.isoformat()}.csv"
    bhavcopy.to_csv(bhav_path, index=False)
    print(f"saved {bhav_path}")

    try:
        oi = client.fetch_daily_open_interest(trading_day)
        oi_path = output_dir / f"fo_open_interest_{trading_day.isoformat()}.csv"
        oi.to_csv(oi_path, index=False)
        print(f"saved {oi_path}")
    except Exception as exc:
        print(f"open_interest_unavailable {exc}")


if __name__ == "__main__":
    main()

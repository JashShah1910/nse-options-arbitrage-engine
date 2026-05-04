from pathlib import Path
import argparse

from src.trading.backtest import Backtester
from src.trading.config import load_settings


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--entry-time", default="15:20")
    parser.add_argument("--exit-time", default="09:20")
    parser.add_argument("--hold-days", type=int, default=1)
    args = parser.parse_args()

    settings = load_settings(Path(args.config))
    result = Backtester(settings).run_overnight_directory(
        Path(args.data_dir),
        entry_time=args.entry_time,
        exit_time=args.exit_time,
        hold_days=args.hold_days,
    )
    print(result)


if __name__ == "__main__":
    main()

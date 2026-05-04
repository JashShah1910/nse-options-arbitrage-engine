from pathlib import Path
import argparse

from src.trading.backtest import Backtester
from src.trading.config import load_settings


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--entry-time", default="auto")
    parser.add_argument("--exit-time", default="auto")
    args = parser.parse_args()

    settings = load_settings(Path(args.config))
    result = Backtester(settings).run_intraday_directory(
        Path(args.data_dir),
        entry_time=args.entry_time,
        exit_time=args.exit_time or None,
    )
    print(result)


if __name__ == "__main__":
    main()

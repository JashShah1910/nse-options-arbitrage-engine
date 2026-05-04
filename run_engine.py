from pathlib import Path
import argparse

from src.trading.config import load_settings
from src.trading.engine import TradingEngine


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--data", required=False)
    args = parser.parse_args()

    settings = load_settings(Path(args.config))
    engine = TradingEngine(settings=settings)
    engine.run_once(Path(args.data) if args.data else None)


if __name__ == "__main__":
    main()

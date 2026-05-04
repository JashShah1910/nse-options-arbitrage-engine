from __future__ import annotations

from pathlib import Path
import argparse

from src.trading.config import load_settings
from src.trading.engine import TradingEngine
from src.trading.intraday import intraday_square_off


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--segment", default="NSE_FO")
    parser.add_argument("--tag", required=False)
    args = parser.parse_args()

    settings = load_settings(Path(args.config))
    engine = TradingEngine(settings=settings)
    result = intraday_square_off(settings, engine.broker, segment=args.segment, tag=args.tag)
    print(result)


if __name__ == "__main__":
    main()

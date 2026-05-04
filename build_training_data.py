from __future__ import annotations

from pathlib import Path
import argparse

import pandas as pd

from src.trading.config import load_settings
from src.trading.ml_dataset import build_ml_dataset


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--horizon", type=int, default=5)
    parser.add_argument("--decay-threshold", type=float, default=0.3)
    parser.add_argument("--label-mode", default="edge_decay", choices=["edge_decay", "intraday_realized"])
    parser.add_argument("--entry-time", default="09:20")
    parser.add_argument("--exit-time", default="15:20")
    args = parser.parse_args()

    settings = load_settings(Path(args.config))
    dataset = build_ml_dataset(
        settings=settings,
        data_dir=Path(args.data_dir),
        horizon=args.horizon,
        decay_threshold=args.decay_threshold,
        label_mode=args.label_mode,
        entry_time=args.entry_time,
        exit_time=args.exit_time,
    )
    dataset.to_csv(Path(args.output), index=False)
    print(f"saved {args.output} rows={len(dataset)}")


if __name__ == "__main__":
    main()

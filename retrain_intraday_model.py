from pathlib import Path
import argparse

import joblib
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline

from src.trading.config import load_settings
from src.trading.ml_dataset import build_ml_dataset


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--entry-time", default="09:20")
    parser.add_argument("--exit-time", default="15:20")
    args = parser.parse_args()

    settings = load_settings(Path(args.config))
    dataset = build_ml_dataset(
        settings=settings,
        data_dir=Path(args.data_dir),
        label_mode="intraday_realized",
        entry_time=args.entry_time,
        exit_time=args.exit_time,
    )
    if dataset.empty or "target" not in dataset.columns:
        raise ValueError("No usable ML dataset rows were generated.")

    feature_columns = [
        col
        for col in dataset.columns
        if col not in {
            "trading_date",
            "entry_time",
            "exit_time",
            "target",
            "strategy",
            "symbol",
            "expiry",
            "side",
            "reason",
            "future_edge",
            "realized_pnl",
            "realized_charges",
        }
    ]
    X = dataset[feature_columns].apply(pd.to_numeric, errors="coerce")
    y = dataset["target"].astype(int)

    pipeline = Pipeline(
        steps=[
            ("impute", SimpleImputer(strategy="median")),
            ("model", RandomForestClassifier(n_estimators=300, max_depth=6, min_samples_leaf=10, random_state=42)),
        ]
    )
    pipeline.fit(X, y)
    joblib.dump(pipeline, Path(args.output))
    print(f"saved model={args.output} rows={len(dataset)} positives={int(y.sum())} negatives={int((1-y).sum())}")


if __name__ == "__main__":
    main()

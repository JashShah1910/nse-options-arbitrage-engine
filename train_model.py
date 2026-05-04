from pathlib import Path
import argparse

import joblib
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    df = pd.read_csv(args.data)
    if "target" not in df.columns:
        raise ValueError("Training data must include a 'target' column.")

    excluded = {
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
    feature_columns = [col for col in df.columns if col not in excluded]
    if not feature_columns:
        raise ValueError("Training data must include numeric feature columns besides 'target'.")

    X = df[feature_columns].apply(pd.to_numeric, errors="coerce")
    y = df["target"].astype(int)

    pipeline = Pipeline(
        steps=[
            ("impute", SimpleImputer(strategy="median")),
            ("scale", StandardScaler()),
            ("model", LogisticRegression(max_iter=200)),
        ]
    )

    pipeline.fit(X, y)
    joblib.dump(pipeline, Path(args.output))
    print(f"Saved model to {args.output}")


if __name__ == "__main__":
    main()

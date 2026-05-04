from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import argparse

import joblib
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline

from src.trading.backtest import Backtester
from src.trading.config import load_settings
from src.trading.ml_dataset import build_ml_dataset


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--data-root", required=True)
    parser.add_argument("--artifacts-dir", default="walkforward_artifacts")
    parser.add_argument("--min-train-months", type=int, default=1)
    parser.add_argument("--entry-time", default="auto")
    parser.add_argument("--exit-time", default="auto")
    parser.add_argument("--output", default="walkforward_intraday_summary.csv")
    args = parser.parse_args()

    base_settings = load_settings(Path(args.config))
    month_dirs = discover_month_dirs(Path(args.data_root))
    if len(month_dirs) <= args.min_train_months:
        raise ValueError("Not enough month directories for walk-forward evaluation.")

    artifacts_dir = Path(args.artifacts_dir)
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    rows: list[dict] = []
    for idx in range(args.min_train_months, len(month_dirs)):
        train_dirs = month_dirs[:idx]
        test_label, test_dir = month_dirs[idx]
        train_dataset = build_combined_training_dataset(
            settings=base_settings,
            month_dirs=train_dirs,
            entry_time=args.entry_time,
            exit_time=args.exit_time,
        )
        if train_dataset.empty:
            continue
        model_path = artifacts_dir / f"model_{test_label.replace('=', '_').replace('/', '_')}.joblib"
        train_model(train_dataset, model_path)

        settings = deepcopy(base_settings)
        settings.model.enabled = True
        settings.model.path = str(model_path)
        result = Backtester(settings).run_intraday_directory(
            test_dir,
            entry_time=args.entry_time,
            exit_time=args.exit_time,
        )
        rows.append(
            {
                "test_month": test_label,
                "train_months": idx,
                "train_rows": len(train_dataset),
                "trades": result.trades,
                "total_pnl": result.total_pnl,
                "total_charges": result.total_charges,
                "total_return": result.total_return,
                "monthly_return_estimate": result.monthly_return_estimate,
                "max_drawdown": result.max_drawdown,
                "win_rate": result.win_rate,
                "avg_edge": result.avg_edge,
                "model_path": str(model_path),
            }
        )
        print(f"tested {test_label} trades={result.trades} pnl={result.total_pnl:.2f} charges={result.total_charges:.2f}")

    summary = pd.DataFrame(rows)
    summary.to_csv(Path(args.output), index=False)
    print(f"saved {args.output} rows={len(summary)}")


def discover_month_dirs(data_root: Path) -> list[tuple[str, Path]]:
    months: list[tuple[str, Path]] = []
    for year_dir in sorted(data_root.glob("year=*")):
        for month_dir in sorted(year_dir.glob("month=*")):
            if (month_dir / "normalized" / "snapshots").exists():
                label = f"{year_dir.name}/{month_dir.name}"
                months.append((label, month_dir))
    return months


def build_combined_training_dataset(settings, month_dirs: list[tuple[str, Path]], entry_time: str, exit_time: str) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    for _, month_dir in month_dirs:
        dataset = build_ml_dataset(
            settings=settings,
            data_dir=month_dir,
            label_mode="intraday_realized",
            entry_time=entry_time,
            exit_time=exit_time,
        )
        if not dataset.empty:
            frames.append(dataset)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def train_model(dataset: pd.DataFrame, output_path: Path) -> None:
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
    feature_columns = [col for col in dataset.columns if col not in excluded]
    X = dataset[feature_columns].apply(pd.to_numeric, errors="coerce")
    y = dataset["target"].astype(int)
    pipeline = Pipeline(
        steps=[
            ("impute", SimpleImputer(strategy="median")),
            ("model", RandomForestClassifier(n_estimators=300, max_depth=6, min_samples_leaf=10, random_state=42)),
        ]
    )
    pipeline.fit(X, y)
    joblib.dump(pipeline, output_path)


if __name__ == "__main__":
    main()
